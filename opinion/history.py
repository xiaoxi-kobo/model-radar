#!/usr/bin/env python3
"""历史榜单：把已打标的帖子按「时段」重算口碑榜 + 热度榜（最受欢迎）。

不重新打标、不重新抓数 —— 只读 state/social.db 的元数据 + state/labels.json 的缓存，
所以跑一次只要几秒。

  .venv/bin/python -m analysis.history                # 月榜 + 周榜，全量重建
  .venv/bin/python -m analysis.history --kind month   # 只做月榜
  .venv/bin/python -m analysis.history --min-records 30

输出 data/opinion-history/
  index.json           所有时段清单（前端做下拉框用）
  m-YYYY-MM.json       月榜（口碑 + 热度）
  w-YYYY-Www.json      周榜
  trend.json           每个模型在各时期的分数序列（看涨跌）

口径：
- 时效衰减的基准时间 = 该时段结束时刻（不是 now），所以同一时段的口径不会随时间漂移。
- 榜内只放「具体型号」，家族/raw/退出舞台的老型号一律不进。
- 热度 = 该时段内被提及的条数（提及量）与互动量两个字段分开给，不合成一个数。
"""
import argparse
import json
import os
import re
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from . import aggregate, entities, normalize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "state", "social.db")
LABELS = os.path.join(ROOT, "state", "labels.json")
OUTDIR = os.path.join(ROOT, "data", "opinion-history")
CST = timezone(timedelta(hours=8))
MAX_AGE_DAYS = 400
MIN_RECORDS = 20  # 一个时段至少要有这么多条有效记录才出榜


def parse_ts(s):
    """平台时间格式很杂：ISO / ISO+Z / RFC822（B站 RSS）/ 时间戳。统一成带时区的 datetime（CST）。"""
    if not s:
        return None
    s = str(s).strip()
    if re.fullmatch(r"\d{10}|\d{13}", s):
        v = int(s)
        if v > 10**11:
            v //= 1000
        return datetime.fromtimestamp(v, CST)
    t = s.replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(t)
        return (d.astimezone(CST) if d.tzinfo else d.replace(tzinfo=CST))
    except Exception:
        pass
    try:
        d = parsedate_to_datetime(s)
        if d:
            return d.astimezone(CST) if d.tzinfo else d.replace(tzinfo=CST)
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19], fmt).replace(tzinfo=CST)
        except Exception:
            continue
    return None


def load_meta():
    """(platform, pid) → {created_at, metrics, author, url}；评论的 pid 与 pipeline 一致：post_pid:cid"""
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    meta = {}
    for r in c.execute("SELECT platform,pid,author,url,created_at,metrics FROM posts"):
        meta[(r["platform"], r["pid"])] = {
            "created_at": r["created_at"], "metrics": r["metrics"],
            "author": r["author"], "url": r["url"]}
    for r in c.execute("SELECT platform,post_pid,cid,author,created_at,metrics FROM comments"):
        key = (r["platform"], f'{r["post_pid"]}:{r["cid"]}')
        # 评论没有独立 URL：按帖子的 url + #comment 兜底（帖子 url 后面补）
        meta.setdefault(key, {"created_at": r["created_at"], "metrics": r["metrics"], "author": r["author"]})
    c.close()
    return meta


def period_of(dt, kind):
    """返回 (period_id, start_dt, end_dt)"""
    if kind == "month":
        start = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        y, m = start.year, start.month
        end = start.replace(year=y + 1, month=1) if m == 12 else start.replace(month=m + 1)
        return f"{y:04d}-{m:02d}", start, end
    y, w, _ = dt.isocalendar()
    start = (dt - timedelta(days=dt.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return f"{y:04d}-W{w:02d}", start, start + timedelta(days=7)


def build_records():
    labels = json.load(open(LABELS))
    meta = load_meta()
    recs, skipped_nodate = [], 0
    for key, lab in labels.items():
        if not isinstance(lab, dict) or lab.get("drop"):
            continue
        parts = key.split(":")
        if len(parts) < 3:
            continue
        platform, pid = parts[0], ":".join(parts[1:-1])
        m = meta.get((platform, pid))
        if not m:
            skipped_nodate += 1
            continue
        dt = parse_ts(m.get("created_at"))
        if not dt:
            skipped_nodate += 1
            continue
        r = dict(m)
        r.update({"platform": platform, "pid": pid, "label": lab})
        recs.append((dt, r))
    return recs, skipped_nodate


def roster_at(ref_ts, models=None, alias2id=None):
    """历史榜不做 400 天闸门：当时被讨论的型号就是当时的事实；只排除家族/raw。
    返回 (id→name, retired_ids)；retired = 以现在为基准已超 400 天。"""
    if models is None:
        models, alias2id = entities.build_index()
    now = time.time()
    ok, retired = {}, set()
    for m in models:
        mid = m["id"]
        if str(mid).startswith("raw:") or str(mid).startswith("fam:"):
            continue
        ok[mid] = m.get("name")
        rel = m.get("released")
        if rel:
            try:
                if (now - time.mktime(time.strptime(str(rel)[:10], "%Y-%m-%d"))) / 86400 > MAX_AGE_DAYS:
                    retired.add(mid)
            except Exception:
                pass
    return ok, retired


def hot_list(recs, names):
    """热度榜：按提及条数排，同时给互动量与平均态度。条数与互动分开列，不合成一个分。"""
    cnt = defaultdict(int)
    eng = defaultdict(float)
    st = defaultdict(list)
    for r in recs:
        lab = r.get("label") or {}
        s = float(lab.get("stance") or 0) * float(lab.get("intensity") or 0)
        for mid in (lab.get("models") or [])[:3]:
            cnt[mid] += 1
            eng[mid] += aggregate._w(r) - 1.0
            st[mid].append(s)
    out = []
    for mid, n in cnt.items():
        vals = st[mid]
        out.append({"model_id": mid, "name": names.get(mid, mid), "mentions": n,
                    "engagement": round(eng[mid], 1),
                    "avg_stance": round(sum(vals) / len(vals), 2) if vals else 0})
    out.sort(key=lambda x: (-x["mentions"], -x["engagement"]))
    return out


def build(kinds=("month", "week"), min_records=MIN_RECORDS):
    recs, skipped = build_records()
    models, alias2id = entities.build_index()
    labelled = [r for _dt, r in recs]
    normalize.fix_labels(labelled, models, alias2id)
    # 归一后没有任何模型 id 的记录不再参与
    before = len(recs)
    recs = [(dt, r) for dt, r in recs if (r.get("label") or {}).get("models")]
    print(f"可用记录 {len(recs)} 条（无日期/无元数据跳过 {skipped}，归一后无模型 {before-len(recs)}）", flush=True)
    os.makedirs(OUTDIR, exist_ok=True)
    index, trend = [], defaultdict(dict)

    for kind in kinds:
        buckets = defaultdict(list)
        for dt, r in recs:
            pid, start, end = period_of(dt, kind)
            buckets[(pid, start, end)].append(r)
        for (pid, start, end), items in sorted(buckets.items(), key=lambda kv: kv[0][1]):
            if len(items) < min_records:
                continue
            ref_ts = end.timestamp()
            names, retired = roster_at(ref_ts, models, alias2id)
            def _match(mid, text, _m=models, _a=alias2id):
                return mid in entities.find_models(text or "", _m, _a)
            rows = aggregate.aggregate(items, names, ref_ts=ref_ts, match_fn=_match)
            rows = [r for r in rows if r["model_id"] in names]
            for r in rows:
                r["retired"] = r["model_id"] in retired
                # 有效样本（各任务 n_eff 之和）与「样本充足」标记：不足 8 的只留档、不入榜
                ne = sum((c.get("n_eff") or 0) for c in (r.get("tasks") or {}).values())
                r["n_eff"] = round(ne, 1)
                r["mature"] = ne >= 8 and (r.get("n") or 0) >= 8
            rows.sort(key=lambda x: (x["mature"], x.get("score") or 0), reverse=True)
            hot = [h for h in hot_list(items, names) if h["model_id"] in names]
            fid = f"{'m' if kind == 'month' else 'w'}-{pid}"
            payload = {"period": pid, "kind": kind,
                       "start": start.strftime("%Y-%m-%d"), "end": (end - timedelta(seconds=1)).strftime("%Y-%m-%d"),
                       "generated_at": datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S"),
                       "records": len(items), "models": rows, "hot": hot,
                       "vocab": {"tasks": __import__("analysis.label", fromlist=["TASKS"]).TASKS}}
            json.dump(payload, open(os.path.join(OUTDIR, fid + ".json"), "w"), ensure_ascii=False, indent=1)
            index.append({"id": fid, "period": pid, "kind": kind, "start": payload["start"],
                          "end": payload["end"], "records": len(items), "models": len(rows),
                          "top": rows[0]["name"] if rows else None})
            for r in rows[:25]:
                trend[r["name"]][fid] = r["score"]
    index.sort(key=lambda x: (x["kind"], x["start"]), reverse=True)
    json.dump({"generated_at": datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S"),
               "periods": index}, open(os.path.join(OUTDIR, "index.json"), "w"),
              ensure_ascii=False, indent=1)
    json.dump({"generated_at": datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S"),
               "periods": [x["id"] for x in index], "models": trend},
              open(os.path.join(OUTDIR, "trend.json"), "w"), ensure_ascii=False)
    print(f"写出 {len(index)} 个时段 → {OUTDIR}")
    for x in index[:12]:
        print(f'  {x["id"]:<10} {x["start"]}~{x["end"]}  记录 {x["records"]:<5} 模型 {x["models"]:<4} 第一 {x["top"]}')
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", default="month,week")
    ap.add_argument("--min-records", type=int, default=MIN_RECORDS)
    a = ap.parse_args()
    raise SystemExit(build(tuple(a.kind.split(",")), a.min_records))
