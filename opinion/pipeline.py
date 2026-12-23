"""端到端：库里已有的帖子 → 去噪 → 去重 → 认模型 → 打标 → 聚合 → data/opinion.json

  .venv/bin/python -m analysis.pipeline --limit 300          # 只跑前 300 条（试验）
  .venv/bin/python -m analysis.pipeline --all                # 全量
报告会打印：过滤了多少、打标多少条、花了多少次调用、Top 模型口碑。
"""
import argparse
import json
import os
import sqlite3
import sys
import time

from . import db
from . import aggregate, entities, label, text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 只统计「还在台上」的模型：超过 400 天的不发榜（R1 这类古早型号的口碑没有参考价值）
MAX_AGE_DAYS = 400
from .entities import GENERIC as GENERIC_ALIAS  # noqa: E402
OUT = os.path.join(ROOT, "data", "opinion.json")


def load_posts(limit=None, platforms=None, days=0):
    c = db.conn()
    q = "SELECT platform,pid,sub,author,title,body,url,created_at,metrics FROM posts"
    args = []
    where = []
    if platforms:
        where.append("platform IN (%s)" % ",".join("?" * len(platforms)))
        args += platforms
    if days:
        where.append("fetched_at >= strftime('%%s','now','-%d day')" % int(days))
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY fetched_at DESC"
    if limit:
        q += f" LIMIT {int(limit)}"
    return [dict(r) for r in c.execute(q, args).fetchall()]


def load_comments(limit=None, platforms=None, days=0):
    """评论也是独立观点：一条 500 赞的帖子只有一个态度，它下面 80 条评论是 80 个态度。"""
    c = db.conn()
    q = ("SELECT platform, post_pid || ':' || cid AS pid, NULL AS sub, author, '' AS title, body,"
         " '' AS url, created_at, metrics FROM comments")
    args = []
    where = []
    if platforms:
        where.append("platform IN (%s)" % ",".join("?" * len(platforms)))
        args += platforms
    if days:
        where.append("fetched_at >= strftime('%%s','now','-%d day')" % int(days))
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY fetched_at DESC"
    if limit:
        q += f" LIMIT {int(limit)}"
    return [dict(r) for r in c.execute(q, args).fetchall()]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=400)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--platforms", default="")
    ap.add_argument("--min-hits", type=int, default=1, help="至少提到几个模型才送打标")
    ap.add_argument("--no-comments", action="store_true", help="只用帖子，不并入评论")
    ap.add_argument("--days", type=int, default=180, help="只看最近 N 天的数据（0=全量，注意内存）")
    ap.add_argument("--deadline-min", type=int, default=40, help="打标阶段的时间预算（分钟），到点先出榜")
    a = ap.parse_args(argv)

    plats = [p for p in a.platforms.split(",") if p] or None
    posts = load_posts(None if a.all else a.limit, plats, a.days)
    n_posts = len(posts)
    if not a.no_comments:
        cmts = load_comments(None if a.all else a.limit, plats, a.days)
        posts = posts + cmts
        print(f"读取 {n_posts} 条帖子 + {len(cmts)} 条评论", flush=True)
    else:
        print(f"读取 {n_posts} 条帖子", flush=True)

    # 1) 噪声过滤
    clean = [p for p in posts if not text.is_noise(p.get("title"), p.get("body"))]
    print(f"去噪后 {len(clean)} 条（丢弃 {len(posts) - len(clean)}）", flush=True)

    # 2) 去重（跨平台同内容只留一条）
    deduped, dropped = text.dedupe(clean)
    print(f"去重后 {len(deduped)} 条（丢弃 {dropped}）", flush=True)

    # 3) 认模型：只有提到已知模型的才值得花钱打标
    models, alias2id = entities.build_index()
    names = {m["id"]: m["name"] for m in models}
    hits = []
    for p in deduped:
        ids = entities.find_models((p.get("title") or "") + " " + (p.get("body") or ""), models, alias2id)
        if len(ids) >= a.min_hits:
            p["hit_models"] = ids
            hits.append(p)
    print(f"命中模型词典 {len(hits)} 条（词典 {len(models)} 个模型）", flush=True)

    if not hits:
        print("没有可打标的帖子，先跑采集")
        return 1

    # 4) 打标（带缓存，重复跑不花钱）
    deadline = time.time() + a.deadline_min * 60 if a.deadline_min else None
    labelled = label.label_all(hits, deadline=deadline)
    print(f"打标完成 {len(labelled)} 条", flush=True)

    # 4.5) 把 LLM 抽出的模型名归一到榜单 id；认不出的保留原名（工具类单列）
    import re as _re

    def norm_name(x):
        return _re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (x or "").lower())

    name2id = {}
    for m in models:
        name2id[norm_name(m["name"])] = m["id"]
    def merge_fragments(names):
        """把被切碎的模型名拼回去：["Gemini 4","Argon"] → ["Gemini 4 Argon"]。

        不合并的后果（实测）：逐段解析时 "Gemini 4" 有 4 个候选，会被静默判给其中某一个，
        于是 Argon 的帖子同时出现在 Neon 的证据里。
        """
        names = [x for x in names if (x or "").strip()][:3]
        changed = True
        while changed and len(names) > 1:
            changed = False
            for i in range(len(names)):
                for j in range(len(names)):
                    if i == j:
                        continue
                    for combo in (f"{names[i]} {names[j]}", f"{names[j]} {names[i]}"):
                        hits = entities.find_models(combo, models, alias2id)
                        if len(hits) == 1:
                            keep = [names[k] for k in range(len(names)) if k not in (i, j)]
                            names = [combo] + keep
                            changed = True
                            break
                    if changed:
                        break
                if changed:
                    break
        return names

    for r in labelled:
        lab = r.get("label") or {}
        fixed = []
        for nm in merge_fragments(lab.get("models") or []):
            n = norm_name(nm)
            if not n:
                continue
            mid = name2id.get(n)
            if not mid:
                cand = entities.find_models(nm, models, alias2id)
                if len(cand) > 1:
                    # 多候选时优先「多余的那个词在原文里也出现了」：说 vision 就归 Vision 版
                    tnorm = entities._norm(nm)
                    cand = sorted(cand, key=lambda cid: -sum(
                        1 for tok in _re.split(r"[\s\-]+", dict((x["id"], x["name"]) for x in models).get(cid, ""))
                        if len(tok) > 3 and entities._norm(tok) not in GENERIC_ALIAS and entities._norm(tok) in tnorm))
                if len(cand) == 1:
                    mid = cand[0]
                else:
                    # 只说了品牌（"claude 好用"）：厂商在役型号唯一才落，否则整条丢弃。
                    # 不再产出「某某（家族）」这种行 —— 家族行会把不同代模型混在一起，没有可用性。
                    mid = entities.resolve_bare(nm, models) or None
            if not mid:
                continue
            if mid not in fixed:
                fixed.append(mid)
        lab["models"] = fixed
    # 同一个库 id 的不同写法合并
    for m in models:
        names.setdefault(m["id"], m["name"])
    # 家族不再作为可发布单元（用户口径：只写具体模型）。历史上生成的 fam:* 行在下面被过滤掉。

    # 5) 聚合
    def _match(mid, text, _m=models, _a=alias2id):
        return mid in entities.find_models(text or "", _m, _a)
    rows = aggregate.aggregate(labelled, names, match_fn=_match)
    # 只发布「榜内、在役」的具体模型：家族行、raw、以及 R1 那种退出舞台的老型号一律不出现。
    roster, _issued = {}, None
    now_ts = time.time()
    for m in models:
        rel = m.get("released")
        if rel:
            try:
                if (now_ts - time.mktime(time.strptime(str(rel)[:10], "%Y-%m-%d"))) / 86400 > MAX_AGE_DAYS:
                    continue
            except Exception:
                pass
        roster[m["id"]] = m.get("name")
    dropped = [r for r in rows if r["model_id"] not in roster]
    rows = [r for r in rows if r["model_id"] in roster]
    if dropped:
        print(f"过滤掉 {len(dropped)} 个非在役/非具体模型行：" +
              ", ".join(f'{d["name"]}({d["model_id"]})' for d in dropped[:8]))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload = {"generated_at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S"),
               "posts_used": len(labelled), "models": rows,
               "vocab": {"tasks": label.TASKS}}
    json.dump(payload, open(OUT, "w"), ensure_ascii=False, indent=1)

    # 任务维度榜：回答「做 X 该用谁」
    print("\n=== 任务维度（n≥3）===")
    task_rows = {}
    for r in rows:
        for t, c in r["tasks"].items():
            if c["n"] >= 3:
                task_rows.setdefault(t, []).append((c["score"], r["name"], c["n"], c["controversy"]))
    for t, lst in task_rows.items():
        lst.sort(reverse=True)
        top = ", ".join(f'{n}({sc},{c["n"] if False else nn})' for sc, n, nn, c in lst[:3])
        print(f"  {t:<9} {top}")

    print(f"\n=== 口碑 Top 10（写入 {OUT}）===")
    for r in rows[:10]:
        flag = "" if r["n"] >= 8 else "  ⚠样本少"
        print(f'{r["score"]:>5}  {r["name"]:<28} n={r["n"]:<3} 争议={r["controversy"]}{flag}')
    return 0


if __name__ == "__main__":
    sys.exit(main())
