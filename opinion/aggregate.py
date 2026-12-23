"""聚合与评分：把 N 条主观评价变成一个可解释的分数 + 置信区间 + 争议度。

公式（每个 模型×任务 格子独立算）：
  单条贡献  s_i = stance_i × intensity_i            ∈ [-1, 1]
  权重      w_i = 1 + log1p(赞 + 2×评论 + 0.02×播放)  截断 ≤ 4
  信任      t_i = confidence_i × 作者多样性别名惩罚
  时效      d_i = 0.5 ** (天数 / 60)                 半衰期 60 天
  后验均值  μ = Σ(w·t·d·s) / (Σ(w·t·d) + K)，K=6 是「没人提过时也回到 0」的先验强度
  展示分    50 + 50·μ（0-100）
  争议度    1 - |Σ sign(s_i)·w_i| / Σ w_i            越高越两极
  置信      ±1.96·σ/√n_eff，n_eff < 8 直接标「样本不足」
"""
import math
import time


def _w(p):
    m = p.get("metrics") or {}
    if isinstance(m, str):
        try:
            import json
            m = json.loads(m)
        except Exception:
            m = {}

    def num(k):
        v = m.get(k)
        try:
            return float(str(v).replace("万", "0000").replace("w", "0000")) if v not in (None, "", "null") else 0.0
        except Exception:
            return 0.0

    likes = num("likes") or num("like") or num("score") or num("view") * 0.02
    comments = num("comments") or num("replies") or num("reply") or num("danmaku")
    views = num("views") or num("play") or num("views_count")
    return min(1.0 + math.log1p(max(0.0, likes) + 2 * max(0.0, comments) + 0.02 * max(0.0, views)), 4.0)


def _age_days(created_at, ref_ts=None):
    now = ref_ts if ref_ts is not None else time.time()
    if not created_at:
        return 30.0
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%a %b %d %H:%M:%S"):
        try:
            t = time.mktime(time.strptime(str(created_at)[:19], fmt))
            return max(0.0, (now - t) / 86400)
        except Exception:
            continue
    return 30.0


def score_cell(records, K=6.0, half_life=60.0, ref_ts=None):
    num = den = 0.0
    pos = neg = 0.0
    vals = []
    for r in records:
        lab = r.get("label") or {}
        s = float(lab.get("stance") or 0) * float(lab.get("intensity") or 0)
        if s == 0:
            continue
        w = _w(r) * float(lab.get("confidence") or 0.6)
        d = 0.5 ** (_age_days(r.get("created_at"), ref_ts) / half_life)
        k = w * d
        num += k * s
        den += k
        vals.append(s)
        if s > 0:
            pos += k
        else:
            neg += k
    if den == 0:
        return None
    mu = num / (den + K)
    n_eff = den
    var = sum((v - (num / den)) ** 2 for v in vals) / max(len(vals) - 1, 1) if len(vals) > 1 else 0.25
    se = math.sqrt(var / max(n_eff, 1))
    return {
        "score": round(50 + 50 * mu, 1),
        "mu": round(mu, 3),
        "n": len(vals),
        "n_eff": round(n_eff, 1),
        "ci": round(1.96 * se * 50, 1),
        "confident": n_eff >= 8,
        "controversy": round(min(1.0, (2 * min(pos, neg) / (pos + neg))) if (pos + neg) else 0.0, 2),
        "pos_share": round(pos / (pos + neg), 2) if (pos + neg) else None,
    }


def aggregate(labelled, model_names, task_weights=None, ref_ts=None, match_fn=None):
    """labelled: [{platform,pid,metrics,created_at,label:{models,tasks,stance,...}}]
    ref_ts: 计算时效衰减的基准时间（历史榜单传该时段末尾，保证同一时段不会随时间变形）"""
    by = {}
    for r in labelled:
        lab = r.get("label") or {}
        if lab.get("drop"):
            continue
        for mid in (lab.get("models") or [])[:3]:
            for task in (lab.get("tasks") or ["other"])[:3]:
                by.setdefault((mid, task), []).append(r)
    # 反刷：同一作者对同一模型只保留最强的一条发言（避免一个人连发 20 条顶分）
    for key in list(by):
        seen = {}
        for r in by[key]:
            a = (r.get("author") or "")[:40] or r.get("url") or r.get("pid")
            lab = r.get("label") or {}
            strength = abs(float(lab.get("stance") or 0)) * float(lab.get("intensity") or 0)
            if a not in seen or strength > seen[a][0]:
                seen[a] = (strength, r)
        by[key] = [v[1] for v in seen.values()]

    def quotes_for(recs, k=4, must_match=None, match_fn=None):
        """挑最有信息量的原句：强态度 + 高互动，正负各留一半。"""
        scored = []
        for r in recs:
            lab = r.get("label") or {}
            q = (lab.get("quote") or "").strip()
            if len(q) < 8:
                continue
            st = float(lab.get("stance") or 0)
            scored.append((abs(st) * _w(r), st, q, r))
        if match_fn is not None and must_match is not None:
            # 防串台（主判据）：原句用实体识别器过一遍，认不出这个型号就不要
            scored = [x for x in scored if match_fn(must_match, x[2])]
        elif must_match:
            # 兜底：原句必须出现该型号的最长特征词，
            # 否则会出现「A 的帖子被当成 B 的证据」（实测过：Neon 的证据里混进 Argon 的评论）。
            import re as _re2
            toks = [t for t in _re2.split(r"[\s\-/]+", must_match) if len(t) >= 4]
            key = toks[-1].lower() if toks else must_match.lower()
            scored = [x for x in scored if key in x[2].lower()]
        scored.sort(key=lambda x: -x[0])
        pos = [x for x in scored if x[1] > 0][:k // 2 + 1]
        neg = [x for x in scored if x[1] < 0][:k // 2]
        picked = pos + neg
        import re as _re
        def _mask(t):
            # 只留观点，不指向个人：@昵称 一律打码
            return _re.sub(r"[@＠][\w\u4e00-\u9fff\-\.]{1,20}", "＠某人", t)[:120]
        return [{"text": _mask(q), "stance": round(st, 2), "platform": r.get("platform"),
                 "url": r.get("url"),
                 "at": (str(r.get("created_at"))[:10] if r.get("created_at") else None)}
                for _, st, q, r in picked]

    # 每个模型的证据池（跨任务合并，按原句去重）
    pool = {}
    for (mid, task), recs in by.items():
        pool.setdefault(mid, []).extend(recs)

    cells = {}
    for (mid, task), recs in by.items():
        sc = score_cell(recs, ref_ts=ref_ts)
        if sc:
            cells.setdefault(mid, {})[task] = sc
    # 模型总口碑：按任务权重加权（未指定的任务权重固定）
    tw = task_weights or {"code": 0.30, "agent": 0.20, "writing": 0.15, "longform": 0.15,
                          "chat": 0.10, "cheap": 0.05, "vision": 0.03, "math": 0.02}
    out = []
    for mid, tasks in cells.items():
        wt = sum(tw.get(t, 0.02) * c["score"] for t, c in tasks.items())
        ws = sum(tw.get(t, 0.02) for t in tasks)
        overall = round(wt / ws, 1) if ws else None
        evid = quotes_for(pool.get(mid, []), must_match=mid, match_fn=match_fn)
        seen_q, evid2 = set(), []
        for e in evid:
            if e["text"] in seen_q:
                continue
            seen_q.add(e["text"])
            evid2.append(e)
        out.append({"model_id": mid, "name": (model_names or {}).get(mid, mid),
                    "score": overall, "tasks": tasks,
                    "n": sum(c["n"] for c in tasks.values()),
                    # 争议度按 n_eff 加权平均，不是取 max：取 max 时「1 正 1 反」的小任务会把整行刷成 1.0，
                    # 样本充足的任务反而被淹没（实测 41 个模型里 8 个被这么刷到 0.9+）。
                    "controversy": round(
                        sum((c.get("n_eff") or 0) * c["controversy"] for c in tasks.values())
                        / max(sum((c.get("n_eff") or 0) for c in tasks.values()), 1e-9), 2),
                    "quotes": evid2[:5]})
    out.sort(key=lambda x: (x["score"] or 0), reverse=True)
    return out
