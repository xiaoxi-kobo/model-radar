"""把 LLM 抽出的模型名归一成榜单 id（pipeline 与历史榜单共用一份实现，避免两套口径漂移）。

规则（踩过的坑都在这）：
1. 碎片拼回：「Gemini 4」+「Argon」→「Gemini 4 Argon」。不拼的后果：逐段解析时「Gemini 4」有多个候选，
   会被静默判给其中一个，于是 Argon 的帖子同时出现在 Neon 的证据里（实测发生过）。
2. 名字按去除标点小写后精确匹配 id 表。
3. 多候选时，用原文里出现的额外词（vision/mini/…）投票。
4. 只说了品牌（「claude 好用」）：厂商在役型号唯一才落，否则丢弃 —— 绝不产出「某某（家族）」行。
"""
import re

from . import entities
from .entities import GENERIC as GENERIC_ALIAS


def norm_name(x):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (x or "").lower())


def name2id_map(models):
    m = {}
    for x in models:
        m[norm_name(x["name"])] = x["id"]
    return m


def merge_fragments(names, models, alias2id):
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


def fix_labels(labelled, models, alias2id=None):
    """就地改写每条 label['models'] 为榜单 id 列表；返回 (labelled, names)"""
    if alias2id is None:
        _models, alias2id = entities.build_index()
    name2id = name2id_map(models)
    names = {m["id"]: m["name"] for m in models}
    id2name = {m["id"]: m["name"] for m in models}
    for r in labelled:
        lab = r.get("label") or {}
        fixed = []
        for nm in merge_fragments(lab.get("models") or [], models, alias2id):
            n = norm_name(nm)
            if not n:
                continue
            mid = name2id.get(n)
            if not mid:
                cand = entities.find_models(nm, models, alias2id)
                if len(cand) > 1:
                    tnorm = entities._norm(nm)
                    cand = sorted(cand, key=lambda cid: -sum(
                        1 for tok in re.split(r"[\s\-]+", id2name.get(cid, ""))
                        if len(tok) > 3 and entities._norm(tok) not in GENERIC_ALIAS and entities._norm(tok) in tnorm))
                if len(cand) == 1:
                    mid = cand[0]
                else:
                    mid = entities.resolve_bare(nm, models) or None
            if mid and mid not in fixed:
                fixed.append(mid)
        lab["models"] = fixed
    return labelled, names
