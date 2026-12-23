"""模型词典：从 model-radar 的榜单数据生成别名表，用于在自由文本里认出模型。

关键点：真实社区里没人写全名。要同时匹配
  GPT-6.2 Astra / gpt6.2 / GPT 6.2 / astra / 6.2 astra
所以每个模型生成一批别名，并给别名加词边界，避免 "4" 这种碎片误匹配。
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MR = os.environ.get("MODEL_RADAR_LIST", os.path.join(ROOT, "data", "list.json"))


def _norm(s):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s.lower())


GENERIC = {"flash", "pro", "mini", "max", "turbo", "lite", "plus", "base", "air", "chat",
           "instruct", "thinking", "preview", "beta", "small", "medium", "large", "exp"}


def load_models():
    if not os.path.exists(MR):
        return []
    d = json.load(open(MR))
    out = []
    for m in d.get("models", []):
        name = m.get("name") or ""
        mid = m.get("id") or name
        alias = {_norm(name)}
        # 版本号两种写法：gpt-6.2 / gpt62
        alias.add(_norm(name.replace(".", "")))
        # 社区里几乎不写完整版本号："Kimi K3" 指 Kimi K3.1 Pro、"DeepSeek V4 Flash" 指 V4 Flash 1017。
        # 所以给「品牌 + 版本前缀」也生成别名，否则这些话会被归到家族名（用户明确不接受家族）。
        _p = [x for x in re.split(r"[\s\-]+", name) if x]
        if len(_p) >= 2:
            brand = _p[0]
            ver = next((x for x in _p[1:] if any(ch.isdigit() for ch in x)), None)
            if ver:
                vv = {ver}
                if "." in ver:
                    vv.add(ver.rsplit(".", 1)[0])          # k3.1 → k3 / v4.1 → v4
                for v in vv:
                    alias.add(_norm(brand + v))
                tails = [x for x in _p if x not in (brand, ver) and _norm(x) not in GENERIC
                         and not all(ch.isdigit() for ch in x)]
                for v in vv:
                    for t in tails:
                        alias.add(_norm(brand + v + t))    # deepseekv4flash / claudefable52
                for t in tails:
                    alias.add(_norm(brand + ver + t))
        parts = [p for p in re.split(r"[\s\-]+", name) if p]
        if len(parts) >= 2:
            alias.add(_norm(parts[0] + parts[-1]))
            if len(parts) >= 3:
                # "Claude Fable 5.2" 在社区常被写成 "Fable 5.2" / "fable52"
                alias.add(_norm(parts[1] + parts[-1]))
                midtok = _norm(parts[1])          # 注意：不能叫 mid，会覆盖模型 id
                if len(midtok) >= 5 and midtok not in GENERIC:
                    alias.add(midtok)
            tail = _norm(parts[-1])
            if tail not in GENERIC and not tail.isdigit():   # astra/opus/fable 这类才留
                alias.add(tail)
        alias = {a for a in alias if len(a) >= 4}
        out.append({"id": mid, "name": name, "vendor": m.get("vendor"),
                    "aliases": sorted(alias)})
    return out


# 用户只说家族名的情况（"claude 好用" / "deepseek 便宜"）——归到家族分，不要散成 raw:*
FAMILIES = {
    "fam:claude":   ["claude", "anthropic", "cc", "克劳德"],
    "fam:gpt":      ["gpt", "chatgpt", "openai", "codex", "o3", "o4"],
    "fam:gemini":   ["gemini", "谷歌", "bard", "google"],
    "fam:deepseek": ["deepseek", "深度求索", "ds", "深度求索ai"],
    "fam:qwen":     ["qwen", "通义", "千问", "千问qwen"],
    "fam:kimi":     ["kimi", "月之暗面", "moonshot"],
    "fam:glm":      ["glm", "智谱", "chatglm", "zhipu"],
    "fam:grok":     ["grok", "xai"],
    "fam:llama":    ["llama", "meta ai", "llama3"],
    "fam:doubao":   ["豆包", "doubao", "字节"],
    "fam:mistral":  ["mistral", "mixtral"],
}


# 家族只用于「判断这段话提到的是哪个厂商」，不再作为可发布的统计单元。
# 理由（用户口径 2026-12）：把 Kimi K3 的评论挂到「KIMI（家族）」下没有意义，
# 家族聚合还会把 R1 这种古早模型和 V4 混在一行，直接失真。
FAMILY_VENDOR = {
    "fam:claude": "Anthropic", "fam:gpt": "OpenAI", "fam:gemini": "Google",
    "fam:deepseek": "DeepSeek", "fam:qwen": "Alibaba", "fam:kimi": "Moonshot",
    "fam:glm": "Zhipu", "fam:grok": "xAI", "fam:llama": "Meta",
    "fam:doubao": "ByteDance", "fam:mistral": "Mistral",
}


def resolve_bare(name, models, max_age_days=400):
    """把「只说品牌」的提及落到具体模型：该厂商在役型号唯一时才认，否则返回 None（丢弃该提及）。

    宁可少一条样本，也不要造一行「某某家族」——家族行既没法用也没法解释。
    """
    import time as _t
    fid = family_of(name)
    if not fid:
        return None
    vendor = FAMILY_VENDOR.get(fid)
    if not vendor:
        return None
    now = _t.time()
    cands = []
    for m in models:
        if (m.get("vendor") or "").lower() != vendor.lower():
            continue
        rel = m.get("released")
        if rel:
            try:
                age = (now - _t.mktime(_t.strptime(str(rel)[:10], "%Y-%m-%d"))) / 86400
                if age > max_age_days:
                    continue
            except Exception:
                pass
        if (m.get("tier") or "D").upper() in ("S", "A"):
            cands.append(m["id"])
    return cands[0] if len(cands) == 1 else None


def family_of(name):
    """把裸模型名映射到家族 id；认不出返回 None。"""
    n = _norm(name)
    if not n:
        return None
    for fid, words in FAMILIES.items():
        for w in words:
            if n == _norm(w) or (_norm(w) in n and len(n) <= len(_norm(w)) + 6):
                return fid
    return None


def build_index(models=None):
    models = models or load_models()
    alias2id = {}
    for m in models:
        for a in m["aliases"]:
            alias2id.setdefault(a, []).append(m["id"])
    return models, alias2id


def find_models(text, models, alias2id, max_hits=4):
    """返回命中的 model id 列表（按最长别名优先，避免子串抢匹配）。"""
    t = _norm(text or "")
    hits, used_span = [], []
    for a in sorted(alias2id, key=len, reverse=True):
        if a not in t:
            continue
        for s in [mm.start() for mm in re.finditer(re.escape(a), t)]:
            if any(not (s + len(a) <= u0 or s >= u1) for u0, u1 in used_span):
                continue
            used_span.append((s, s + len(a)))
            for mid in alias2id[a]:
                if mid not in hits:
                    hits.append(mid)
    # 家族歧义：同一别名命中多个模型时只留最长的名字那个
    return hits[:max_hits]
