#!/usr/bin/env python3
"""追溯库：把所有打标结果、时段榜单、证据行落进一个 SQLite（只增不改），

用来回答「这个分数是怎么来的」和「某个模型在某个时段被谁怎么说」。

  .venv/bin/python -m analysis.trace --all        # 全量同步（幂等，重复跑只更新不重复插）
  .venv/bin/python -m analysis.trace --stats      # 只看库里的账

表：
  sources      原始内容（帖子/评论）的元数据
  labels       每条内容的打标结果（模型/态度/强度/方面/原句）
  periods      时段（月/周）
  rankings     时段 × 模型的口碑分（含 n / 争议 / 是否已退役）
  hot          时段 × 模型的热度（提及条数 / 互动量）
  evidence     时段 × 模型的原句证据（带平台与链接，可回原点）
  builds       每次同步的流水（时间、条数）
"""
import argparse
import glob
import json
import os
import sqlite3

from . import normalize, entities, history

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "state", "trace.db")
HIST = os.path.join(ROOT, "data", "opinion-history")
OPINION = os.path.join(ROOT, "data", "opinion.json")
LABELS = os.path.join(ROOT, "state", "labels.json")
SOCIAL = os.path.join(ROOT, "state", "social.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  skey TEXT PRIMARY KEY, platform TEXT, pid TEXT, kind TEXT,
  created_at TEXT, day TEXT, author TEXT, url TEXT, fetched_at INTEGER
);
CREATE TABLE IF NOT EXISTS labels (
  skey TEXT PRIMARY KEY, platform TEXT, pid TEXT, day TEXT,
  models TEXT, tasks TEXT, stance REAL, intensity REAL,
  aspect TEXT, quote TEXT, confidence REAL, labelled_at INTEGER, models_raw TEXT
);
CREATE TABLE IF NOT EXISTS periods (
  pid TEXT PRIMARY KEY, kind TEXT, period TEXT, start TEXT, "end" TEXT,
  records INTEGER, models INTEGER, generated_at TEXT
);
CREATE TABLE IF NOT EXISTS rankings (
  pid TEXT, model_id TEXT, name TEXT, rank INTEGER, score REAL,
  n INTEGER, n_eff REAL, ci REAL, controversy REAL, retired INTEGER, tasks TEXT,
  PRIMARY KEY (pid, model_id)
);
CREATE TABLE IF NOT EXISTS hot (
  pid TEXT, model_id TEXT, name TEXT, rank INTEGER,
  mentions INTEGER, engagement REAL, avg_stance REAL,
  PRIMARY KEY (pid, model_id)
);
CREATE TABLE IF NOT EXISTS evidence (
  pid TEXT, model_id TEXT, platform TEXT, url TEXT, at TEXT, stance REAL, quote TEXT,
  PRIMARY KEY (pid, model_id, quote)
);
CREATE TABLE IF NOT EXISTS builds (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, at TEXT, n INTEGER, note TEXT
);
CREATE INDEX IF NOT EXISTS ix_labels_day ON labels(day);
CREATE INDEX IF NOT EXISTS ix_labels_models ON labels(models);
CREATE INDEX IF NOT EXISTS ix_rank_pid ON rankings(pid, rank);
CREATE INDEX IF NOT EXISTS ix_hot_pid ON hot(pid, rank);
CREATE INDEX IF NOT EXISTS ix_ev_pid ON evidence(pid, model_id);
"""


def conn():
    c = sqlite3.connect(DB, timeout=30)
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    return c


def import_sources(c):
    """从采集库把帖子/评论元数据搬过来（只补新行）。"""
    s = sqlite3.connect(f"file:{SOCIAL}?mode=ro", uri=True)
    n = 0
    for r in s.execute("SELECT platform,pid,NULL,author,created_at,url,fetched_at FROM posts"):
        skey = f"{r[0]}:{r[1]}"
        dt = history.parse_ts(r[4])
        c.execute("INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?,?,?,?,?)",
                  (skey, r[0], r[1], "post", r[4], dt.strftime("%Y-%m-%d") if dt else None, r[3], r[5], r[6]))
        n += 1
    for r in s.execute("SELECT platform,post_pid,cid,author,created_at,fetched_at FROM comments"):
        pid = f"{r[1]}:{r[2]}"
        dt = history.parse_ts(r[4])
        c.execute("INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?,?,?,?,?)",
                  (f"{r[0]}:{pid}", r[0], pid, "comment", r[4], dt.strftime("%Y-%m-%d") if dt else None, r[3], None, r[5]))
        n += 1
    s.close()
    return n


def import_labels(c):
    """标签缓存 → labels 表（模型名归一成 id，口径与榜单一致）。"""
    labels = json.load(open(LABELS))
    models, alias2id = entities.build_index()
    rows = []
    for key, lab in labels.items():
        if not isinstance(lab, dict) or lab.get("drop"):
            continue
        parts = key.split(":")
        if len(parts) < 3:
            continue
        platform, pid = parts[0], ":".join(parts[1:-1])
        src = c.execute("SELECT day FROM sources WHERE skey=?", (f"{platform}:{pid}",)).fetchone()
        rows.append({"platform": platform, "pid": pid, "label": lab, "day": src[0] if src else None})
    raw = {id(r["label"]): json.dumps(r["label"].get("models") or [], ensure_ascii=False) for r in rows}
    normalize.fix_labels(rows, models, alias2id)
    n = 0
    for r in rows:
        lab = r["label"]
        c.execute("""INSERT INTO labels (skey,platform,pid,day,models,tasks,stance,intensity,aspect,quote,confidence,models_raw)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(skey) DO UPDATE SET models=excluded.models, tasks=excluded.tasks,
                       stance=excluded.stance, intensity=excluded.intensity, aspect=excluded.aspect,
                       quote=excluded.quote, confidence=excluded.confidence, day=excluded.day,
                       models_raw=excluded.models_raw""",
                  (f'{r["platform"]}:{r["pid"]}', r["platform"], r["pid"], r["day"],
                   json.dumps(lab.get("models"), ensure_ascii=False),
                   json.dumps(lab.get("tasks"), ensure_ascii=False),
                   float(lab.get("stance") or 0), float(lab.get("intensity") or 0),
                   json.dumps(lab.get("aspect") or [], ensure_ascii=False),
                   (lab.get("quote") or "")[:500], float(lab.get("confidence") or 0.6), raw.get(id(lab))))
        n += 1
    return n


def import_history(c):
    """data/opinion-history/*.json → periods / rankings / hot / evidence"""
    files = sorted(glob.glob(os.path.join(HIST, "*.json")))
    n_p = n_r = 0
    latest = None
    seen_pids = set()
    for f in files:
        base = os.path.basename(f)
        if base in ("index.json", "trend.json"):
            continue
        d = json.load(open(f))
        pid = base[:-5]
        seen_pids.add(pid)
        c.execute("""INSERT INTO periods (pid,kind,period,start,"end",records,models,generated_at)
                     VALUES (?,?,?,?,?,?,?,?)
                     ON CONFLICT(pid) DO UPDATE SET records=excluded.records, models=excluded.models,
                       generated_at=excluded.generated_at""",
                  (pid, d["kind"], d["period"], d["start"], d["end"], d.get("records"), len(d.get("models") or []),
                   d.get("generated_at")))
        n_p += 1
        for i, r in enumerate(d.get("models") or []):
            c.execute("""INSERT INTO rankings (pid,model_id,name,rank,score,n,n_eff,ci,controversy,retired,tasks)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?)
                         ON CONFLICT(pid,model_id) DO UPDATE SET rank=excluded.rank, score=excluded.score,
                           n=excluded.n, n_eff=excluded.n_eff, ci=excluded.ci,
                           controversy=excluded.controversy, retired=excluded.retired, tasks=excluded.tasks""",
                      (pid, r["model_id"], r["name"], i + 1, r.get("score"), r.get("n"),
                       r.get("n_eff"), None, r.get("controversy"), 1 if r.get("retired") else 0,
                       json.dumps(r.get("tasks"), ensure_ascii=False)))
            n_r += 1
            for q in r.get("quotes") or []:
                c.execute("INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?,?)",
                          (pid, r["model_id"], q.get("platform"), q.get("url"), q.get("at"),
                           q.get("stance"), (q.get("text") or "")[:300]))
        for i, h in enumerate(d.get("hot") or []):
            c.execute("""INSERT INTO hot (pid,model_id,name,rank,mentions,engagement,avg_stance)
                         VALUES (?,?,?,?,?,?,?)
                         ON CONFLICT(pid,model_id) DO UPDATE SET rank=excluded.rank, mentions=excluded.mentions,
                           engagement=excluded.engagement, avg_stance=excluded.avg_stance""",
                      (pid, h["model_id"], h["name"], i + 1, h.get("mentions"), h.get("engagement"), h.get("avg_stance")))
        latest = latest or pid
    # 清掉历史遗留：data/opinion-history 里已经不存在的时段（旧口径/旧文件）从库里删掉
    stale = [r[0] for r in c.execute("SELECT pid FROM periods WHERE pid!='cumulative'") if r[0] not in seen_pids]
    for pid in stale:
        for t in ("periods", "rankings", "hot", "evidence"):
            c.execute(f"DELETE FROM {t} WHERE pid=?", (pid,))
    if stale:
        print(f"清理过期时段 {len(stale)} 个")

    # 最新全量榜也存一份（pid=cumulative），方便「当前 vs 历史」对比
    if os.path.exists(OPINION):
        d = json.load(open(OPINION))
        c.execute("""INSERT INTO periods (pid,kind,period,start,"end",records,models,generated_at)
                     VALUES ('cumulative','all','all-time','','',?,?,?)
                     ON CONFLICT(pid) DO UPDATE SET records=excluded.records, models=excluded.models,
                       generated_at=excluded.generated_at""",
                  (d.get("posts_used"), len(d.get("models") or []), d.get("generated_at")))
        c.execute("DELETE FROM rankings WHERE pid='cumulative'")
        for i, r in enumerate(d.get("models") or []):
            c.execute("""INSERT INTO rankings (pid,model_id,name,rank,score,n,n_eff,ci,controversy,retired,tasks)
                         VALUES ('cumulative',?,?,?,?,?,?,?,?,0,?)""",
                      (r["model_id"], r["name"], i + 1, r.get("score"), r.get("n"), None, None,
                       r.get("controversy"), json.dumps(r.get("tasks"), ensure_ascii=False)))
            for q in r.get("quotes") or []:
                c.execute("INSERT OR IGNORE INTO evidence VALUES ('cumulative',?,?,?,?,?,?)",
                          (r["model_id"], q.get("platform"), q.get("url"), q.get("at"),
                           q.get("stance"), (q.get("text") or "")[:300]))
        n_p += 1
    return n_p, n_r


def stats(c):
    q = lambda s: c.execute(s).fetchone()[0]
    print("sources", q("SELECT COUNT(*) FROM sources"),
          "| labels", q("SELECT COUNT(*) FROM labels"),
          "| periods", q("SELECT COUNT(*) FROM periods"),
          "| rankings", q("SELECT COUNT(*) FROM rankings"),
          "| hot", q("SELECT COUNT(*) FROM hot"),
          "| evidence", q("SELECT COUNT(*) FROM evidence"))
    print("时间跨度：", c.execute("SELECT MIN(day), MAX(day) FROM labels").fetchone())
    print("近 6 个时段：")
    for r in c.execute('SELECT pid, period, records, models FROM periods WHERE kind!="all" ORDER BY start DESC LIMIT 6'):
        print("  ", r)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args(argv)
    c = conn()
    if a.stats and not a.all:
        stats(c)
        return 0
    ns = import_sources(c)
    nl = import_labels(c)
    np_, nr = import_history(c)
    c.execute("INSERT INTO builds (kind,at,n,note) VALUES ('full',datetime('now','+8 hours'),?,?)",
              (nl + nr, f"sources+{ns} labels+{nl} rankings+{nr}"))
    c.commit()
    print(f"同步完成：sources +{ns} / labels {nl} / 榜单时段 {np_} / 名次 {nr}")
    stats(c)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
