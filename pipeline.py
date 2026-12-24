#!/usr/bin/env python3
"""
MODEL RADAR — 数据采集与聚合管线
纯 stdlib。输出:
  data/raw/aa.json / opencode.json / openrouter.json / hn.json
  data/models.json  (统一模型数据 + 评分 + 分级)
  data/meta.json    (生成时间、源状态、口径说明)

用法: python3 pipeline.py [--skip-hn] [--hn-limit N]
"""
import json, os, re, sys, time, gzip, shutil
import urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))
REG_PATH_DEFAULT = None
RAW = os.path.join(ROOT, "data", "raw")
CST = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
OPENCODE_UA = "opencode/0.9.4 (linux x64)"
ENV_FILE = os.environ.get("OPENCODE_ENV_FILE", "")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def fetch(url, headers=None, timeout=40, retries=2):
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    data = gzip.decompress(data)
                return data.decode("utf-8", "ignore")
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"fetch failed {url}: {last}")


def jdump(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def jload(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


# ---------------------------------------------------------------- Artificial Analysis
AA_URL = "https://artificialanalysis.ai/leaderboards/models"


def collect_aa():
    html = fetch(AA_URL)
    t = html.replace('\\"', '"').replace('\\\\', '\\').replace('\\n', '\n')
    i = t.find('"initialModels":[')
    if i < 0:
        raise RuntimeError("AA payload not found (page layout changed?)")
    start = t.index('[', i)
    arr, _ = json.JSONDecoder().raw_decode(t[start:])
    out = []
    for m in arr:
        rel = m.get("release") or {}
        out.append({
            "name": m.get("name"),
            "short": m.get("shortName"),
            "slug": rel.get("slug") or m.get("name", "").lower().replace(" ", "-"),
            "vendor": m.get("modelCreatorName"),
            "suffix": m.get("suffix"),
            "deprecated": m.get("deprecated"),
            "reasoning": m.get("isReasoning"),
            "open_weights": m.get("isOpenWeights"),
            "param_class": m.get("paramClass"),
            "price_class": m.get("priceClass"),
            "ctx": m.get("contextWindowTokens"),
            "ii": m.get("intelligenceIndex"),
            "omniscience": m.get("omniscience"),
            "scores": m.get("scores") or {},
            "price_in": m.get("price1mInputTokens"),
            "price_out": m.get("price1mOutputTokens"),
            "cache_hit": m.get("cacheHitPrice"),
            "tps": m.get("outputSpeed"),
            "ttft": m.get("timeToFirstToken"),
        })
    jdump(os.path.join(RAW, "aa.json"), {"fetched_at": now_iso(), "count": len(out), "models": out})
    log(f"AA: {len(out)} models, {sum(1 for x in out if x['ii'] is not None)} with intelligenceIndex")
    return out


# ---------------------------------------------------------------- OpenCode catalogs
def opencode_key():
    """OpenCode Go key：优先 OPENCODE_API_KEY 环境变量，其次 OPENCODE_ENV_FILE 指向的 dotenv 文件。"""
    for name in ("OPENCODE_API_KEY", "PROXY_UPSTREAM_API_KEY"):
        v = (os.environ.get(name) or "").strip()
        if v:
            return v
    if ENV_FILE:
        try:
            for line in open(ENV_FILE, encoding="utf-8"):
                if line.startswith("PROXY_UPSTREAM_API_KEY="):
                    return line.split("=", 1)[1].strip()
        except Exception:
            pass
    return ""


def _norm_cost(cost):
    text = (cost or {}).get("text") or {}
    inp = (text.get("input") or {})
    return {
        "price_in": inp.get("price"),
        "price_out": (text.get("output") or {}).get("price"),
        "cache_read": (inp.get("cache") or {}).get("read"),
    }


def collect_opencode():
    key = opencode_key()
    res = {"go": [], "zen": []}
    if key:
        d = json.loads(fetch("https://opencode.ai/inference/go/v1/models",
                             headers={"Authorization": f"Bearer {key}", "User-Agent": OPENCODE_UA}))
        items = d if isinstance(d, list) else (d.get("data") or d.get("models") or [])
        for m in items:
            g = m.get("go") or {}
            res["go"].append({
                "id": m.get("id"), "name": m.get("name"), "type": m.get("type"),
                **_norm_cost(m.get("cost")),
                "ctx": ((m.get("limit") or {}).get("context")),
                "quota": g.get("monthly_usage"), "training": g.get("training"),
                "zdr": g.get("zdr"), "limited_regions": g.get("limited_regions"),
                "featured": g.get("featured"),
                # 高峰时段单价翻倍（cost.multipliers 非空 = 有加价规则，实测北京 09-12 / 14-18 各 ×2）
                "peak": bool((m.get("cost") or {}).get("multipliers")),
            })
    else:
        log("WARN: no OpenCode key, go catalog skipped")
    d = json.loads(fetch("https://opencode.ai/zen/v1/models", headers={"User-Agent": OPENCODE_UA}))
    items = d if isinstance(d, list) else (d.get("data") or d.get("models") or [])
    for m in items:
        res["zen"].append({
            "id": m.get("id"), "name": m.get("name"), "type": m.get("type"),
            **_norm_cost(m.get("cost")),
            "ctx": ((m.get("limit") or {}).get("context")),
            "canonical": m.get("canonical_id"),
        })
    jdump(os.path.join(RAW, "opencode.json"), {"fetched_at": now_iso(), **{k: len(v) for k, v in res.items()}, "go": res["go"], "zen": res["zen"]})
    log(f"OpenCode: go={len(res['go'])} zen={len(res['zen'])}")
    return res


# ---------------------------------------------------------------- OpenRouter (params / ctx / pricing / modality)
def collect_openrouter():
    d = json.loads(fetch("https://openrouter.ai/api/v1/models"))
    out = []
    for m in d.get("data", []):
        arch = m.get("architecture") or {}
        pr = m.get("pricing") or {}
        try:
            pin = float(pr.get("prompt")) * 1e6
            pout = float(pr.get("completion")) * 1e6
        except Exception:
            pin = pout = None
        out.append({
            "id": m.get("id"), "name": m.get("name"), "slug": m.get("canonical_slug"),
            "hf": m.get("hugging_face_id"), "created": m.get("created"),
            "ctx": m.get("context_length"), "desc": m.get("description"),
            "modality": arch.get("modality"), "price_in": pin, "price_out": pout,
        })
    jdump(os.path.join(RAW, "openrouter.json"), {"fetched_at": now_iso(), "count": len(out), "models": out})
    log(f"OpenRouter: {len(out)} models")
    return out


# ---------------------------------------------------------------- Hacker News 热度
def collect_hn(names, limit=None):
    """并发抓 HN Algolia（8 并发），近 180 天内的相关帖子。"""
    from concurrent.futures import ThreadPoolExecutor
    cutoff = int((datetime.now(timezone.utc) - timedelta(days=180)).timestamp())
    targets = names[:limit] if limit else names

    def one(n):
        q = urllib.parse.quote(n)
        try:
            d = json.loads(fetch(f"https://hn.algolia.com/api/v1/search?query={q}&tags=story&hitsPerPage=30", retries=1))
        except Exception as e:
            log("HN fail", n, e)
            return n, None
        hits = [h for h in d.get("hits", []) if (h.get("created_at_i") or 0) >= cutoff]
        hits.sort(key=lambda h: (h.get("points") or 0), reverse=True)
        toks = [t for t in re.split(r"[^a-z0-9]+", n.lower()) if len(t) > 2]
        hits = [h for h in hits if all(t in (h.get("title") or "").lower() for t in toks)] if toks else hits
        return n, {
            "stories": len(hits),
            "points": sum((h.get("points") or 0) for h in hits),
            "comments": sum((h.get("num_comments") or 0) for h in hits),
            "top": [{"title": h.get("title"), "points": h.get("points"),
                     "comments": h.get("num_comments"),
                     "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
                     "hn": f"https://news.ycombinator.com/item?id={h.get('objectID')}",
                     "date": (h.get("created_at") or "")[:10]} for h in hits[:4]],
        }

    out = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for n, res in ex.map(one, targets):
            if res:
                out[n] = res
    jdump(os.path.join(RAW, "hn.json"), {"fetched_at": now_iso(), "models": out})
    log(f"HN: {len(out)} models queried")
    return out


def now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


# ---------------------------------------------------------------- 名称归一 / 匹配
STOP = re.compile(r"\((low|high|medium|thinking|non-thinking|reasoning|no reasoning|preview)\)", re.I)


def norm(s):
    s = STOP.sub("", (s or "").lower())
    s = s.replace("–", "-").replace("—", "-")
    s = re.sub(r"(?<=\d)\.(?=\d)", "-", s)          # 4.1 -> 4-1
    s = re.sub(r"(?<=\d) (?=\d)", "-", s)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return re.sub(r"-+", "-", s)


def vendor_key(v):
    v = (v or "").lower()
    mapping = {
        "google": "Google", "openai": "OpenAI", "anthropic": "Anthropic", "meta": "Meta",
        "deepseek": "DeepSeek", "alibaba": "Alibaba", "qwen": "Alibaba", "moonshot": "Moonshot",
        "xai": "xAI", "mistral": "Mistral", "zhipu": "Zhipu", "z-ai": "Zhipu", "amazon": "Amazon",
        "microsoft": "Microsoft", "nvidia": "NVIDIA", "cohere": "Cohere", "tencent": "Tencent",
        "bytedance": "ByteDance", "baidu": "Baidu", "minimax": "MiniMax", "ai21": "AI21",
        "inclusionai": "inclusionAI", "liquid": "Liquid AI", "kimi": "Moonshot", "glm": "Zhipu",
    }
    for k, val in mapping.items():
        if k in v:
            return val
    return v.title() if v else "Other"


# ---------------------------------------------------------------- 参数量解析
PARAM_TOTAL = [
    re.compile(r"(\d+(?:\.\d+)?)\s*[bB]\s*(?:total|parameters|params)", re.I),
    re.compile(r"(\d+(?:\.\d+)?)\s*[bB][- ]?parameter", re.I),
    re.compile(r"out of\s*(\d+(?:\.\d+)?)\s*[bB]\s*total", re.I),
    re.compile(r"(\d+(?:\.\d+)?)\s*[bB]\s*/\s*\d", re.I),
    re.compile(r"(\d+)\s*[x×]\s*(\d+(?:\.\d+)?)\s*[bB]", re.I),
]
ACTIVE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[bB]\s*(?:active|activated)", re.I)
CLASS_RANGE = {"tiny": (1, 8), "small": (8, 40), "medium": (40, 150), "large": (150, 600)}
CLASS_MID = {"tiny": 4, "small": 24, "medium": 95, "large": 300}


def parse_params(desc, param_class, open_weights, name=""):
    d = desc or ""
    total = active = None
    src = None
    # 「activates 8B parameters on input and 16B on output」这类句子里的 B 数是**激活**参数，
    # 不能被 PARAM_TOTAL 的 "8B parameters" 抓成总参（实测 DeepSeek V4.1 Flash 1214 被记成 8B）。
    act_nums = [float(x) for x in
                re.findall(r"(\d+(?:\.\d+)?)\s*[bB]\b(?=[^.]*\b(?:input|output|token|active|activates|forward))", d, re.I)]
    for sent in re.split(r"(?<=[.!?])\s+", d):
        if re.search(r"\bactivat\w*", sent, re.I):
            act_nums += [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*[bB]\b", sent)]
    if act_nums:
        active = max(act_nums)
    m = re.search(r"(\d+)\s*[x×]\s*(\d+(?:\.\d+)?)\s*[bB]", d, re.I)
    if m and not re.search(r"activat", d[:m.start()][-30:], re.I):
        total = int(m.group(1)) * float(m.group(2))
        src = "model-card"
    if total is None:
        for rx in PARAM_TOTAL:
            mm = rx.search(d)
            if mm and re.search(r"\bactivat\w*", d[max(0, mm.start() - 40):mm.start()], re.I):
                continue                      # 这句说的是激活参数，跳过
            if mm:
                v = float(mm.group(1))
                if 0.5 <= v <= 6000:
                    total = v
                    src = "model-card"
                    break
    a = ACTIVE_RE.search(d)
    if a:
        active = float(a.group(1)) or active
    if total is None and name:
        n = name
        mt = re.search(r"(\d+(?:\.\d+)?)\s*T\b", n)
        mab = re.search(r"(\d+(?:\.\d+)?)\s*B[- ]?[A/](\d+(?:\.\d+)?)\s*B", n, re.I) or \
              re.search(r"(?<!\d)(\d+)\s*A\s*(\d+(?:\.\d+)?)\s*B", n, re.I)
        mb = re.search(r"(\d+(?:\.\d+)?)\s*[bB]\b", n)
        if mt:
            total, src = float(mt.group(1)) * 1000, "model-name"
        elif mab:
            total, src = float(mab.group(1)), "model-name"
            if active is None:
                active = float(mab.group(2))
        elif mb:
            total, src = float(mb.group(1)), "model-name"
    if total is None and param_class in CLASS_MID:
        total = CLASS_MID[param_class]
        src = "aa-size-class"
    if total is None:
        src = "undisclosed"
    return {"total_b": round(total, 1) if total else None,
            "active_b": round(active, 1) if active else None,
            "source": src, "open_weights": bool(open_weights)}


# ---------------------------------------------------------------- 同一模型的多个思考档合并
EFFORT_RE = re.compile(r"\((.*?)\)\s*$")


def group_aa(aa):
    """AA 把同一模型的不同 reasoning effort 拆成多条，这里合并成一个基座模型 + variants。"""
    groups = {}
    for a in aa:
        groups.setdefault(a["slug"], []).append(a)
    out = []
    for slug, vs in groups.items():
        vs.sort(key=lambda x: (x.get("ii") is None, -(x.get("ii") or 0)))
        best = vs[0]
        base_name = re.sub(r"\s*\(.*?\)\s*$", "", best["name"] or best["short"] or slug)
        variants = []
        for v in vs:
            label = v.get("suffix") or (EFFORT_RE.search(v["name"] or "") or [None, None])[1] or "default"
            variants.append({"label": label, "ii": round(v["ii"], 2) if v.get("ii") else None,
                             "tps": round(v["tps"], 1) if v.get("tps") else None,
                             "ttft": round(v["ttft"], 2) if v.get("ttft") else None,
                             "price_in": v.get("price_in"), "price_out": v.get("price_out")})
        out.append({
            "slug": slug, "name": base_name, "vendor_raw": best.get("vendor"),
            "reasoning": best.get("reasoning"), "open_weights": best.get("open_weights"),
            "deprecated": all(v.get("deprecated") for v in vs),
            "param_class": best.get("param_class"), "ctx": best.get("ctx"),
            "suffix": None, "ii": best.get("ii"), "omniscience": best.get("omniscience"),
            "scores": best.get("scores") or {},
            "price_in": best.get("price_in"), "price_out": best.get("price_out"),
            "cache_hit": best.get("cache_hit"),
            "tps": best.get("tps"), "ttft": best.get("ttft"),
            "variants": variants,
        })
    return out


# ---------------------------------------------------------------- 评分
DIMS = {
    "reason": ["gpqa-diamond", "humanitys-last-exam", "hle-diamond", "critpt-v2-hard", "critpt", "aime-2025", "math-500"],
    "code": ["terminalbench-4-1", "terminal-bench-science", "terminalbench-hard", "frontiercode-2-0", "swe-bench-verified", "livecodebench"],
    "agent": ["tau2-bench", "automationbench-aa", "bfcl-v3", "mcp-atlas"],
    "instruct": ["ifbench"],
    "longctx": ["artificial-analysis-long-context-reasoning", "mlcr-aa"],
    "knowledge": ["omniscience-accuracy", "mmmU-pro" .lower(), "gdp-pdf", "mka"],
}
DIM_LABEL = {"reason": "推理", "code": "编码", "agent": "Agent/工具", "instruct": "指令遵循",
             "longctx": "长上下文", "knowledge": "知识/多模态"}
WEIGHTS = {"ii": 0.45, "reason": 0.15, "code": 0.18, "agent": 0.12, "instruct": 0.04,
           "longctx": 0.06, "knowledge": 0.0}


def pct(v, lo, hi):
    return max(0.0, min(100.0, (v - lo) / (hi - lo) * 100))


def _pctile(vals, p):
    if not vals:
        return None
    vs = sorted(vals)
    return vs[min(len(vs) - 1, max(0, int(len(vs) * p)))]


MIN_COVERAGE = 6
CAL_MIN_SAMPLES = 30      # benchmark 校准所需最少实测样本
CAL_MAX_BIAS = 10.0       # 单指标预测的平均偏差上限（分）
CAL_MAX_MAE = 10.0        # 单指标预测的 MAE 上限（分）


def _solve(A, b):
    """高斯消元解 A x = b（A 为 n x n）"""
    n = len(A)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[piv][c]) < 1e-12:
            return None
        M[c], M[piv] = M[piv], M[c]
        d = M[c][c]
        for r in range(n):
            if r == c:
                continue
            f = M[r][c] / d
            if f:
                for k in range(c, n + 1):
                    M[r][k] -= f * M[c][k]
    return [M[i][n] / M[i][i] for i in range(n)]


def _ridge_fit(X, y, lam=1.0):
    """带截距的岭回归，特征已标准化。返回 (coef, intercept)"""
    n, k = len(X), len(X[0])
    XtX = [[sum(X[i][a] * X[i][b] for i in range(n)) + (lam if a == b else 0) for b in range(k)] for a in range(k)]
    Xty = [sum(X[i][a] * y[i] for i in range(n)) for a in range(k)]
    coef = _solve(XtX, Xty)
    if coef is None:
        return None, None
    intercept = sum(y) / n - sum(coef[a] * sum(X[i][a] for i in range(n)) / n for a in range(k))
    return coef, intercept


DIM_KEYS = [d for d, w in WEIGHTS.items() if d != "ii"]
II_MIN_DIMS_FIT = 4      # 拟合样本至少要有 4 个维度
II_MIN_DIMS_PRED = 3     # 推算至少要有 3 个维度


def _pearson(xs, ys):
    n = len(xs)
    if n < 8:
        return 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = sum((x - mx) ** 2 for x in xs) ** 0.5
    dy = sum((y - my) ** 2 for y in ys) ** 0.5
    return num / (dx * dy) if dx and dy else 0.0


def _rank_pct(sorted_vals, v):
    """v 在 sorted_vals 中的百分位（0-100）"""
    if not sorted_vals:
        return None
    lo, hi = 0, len(sorted_vals)
    while lo < hi:
        mid = (lo + hi) // 2
        if sorted_vals[mid] < v:
            lo = mid + 1
        else:
            hi = mid
    return lo / max(len(sorted_vals) - 1, 1) * 100


def _quantile(sorted_vals, p):
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    x = p / 100 * (len(sorted_vals) - 1)
    i = int(x)
    f = x - i
    if i + 1 < len(sorted_vals):
        return sorted_vals[i] * (1 - f) + sorted_vals[i + 1] * f
    return sorted_vals[i]


II_MIN_BENCH = 1        # 只要有一个公开 benchmark 就可以推测（置信度按个数分级）
II_MIN_PAIRS = 8        # 某个 benchmark 与智力指数的相关性至少要 8 个共同样本


def fit_ii_from_dims(models):
    """分位数映射法：benchmark 百分位 → 智力指数分布分位。
    对每个 benchmark 算它与 AA 智力指数的相关性作权重；模型缺失的 benchmark 自然不参与。
    比线性回归稳健：不会外推出超出公开范围的数字。"""
    measured = [m for m in models if (m.get("aa") or {}).get("ii") is not None]
    iis = sorted(m["aa"]["ii"] for m in measured)
    if len(measured) < 12:
        return None
    dist, corr = {}, {}
    for m in models:
        for k, v in ((m.get("aa") or {}).get("scores") or {}).items():
            if isinstance(v, (int, float)):
                dist.setdefault(k, []).append(v)
    dist = {k: sorted(v) for k, v in dist.items() if len(v) >= MIN_COVERAGE}
    for k, vals in dist.items():
        xs, ys = [], []
        for m in measured:
            v = ((m.get("aa") or {}).get("scores") or {}).get(k)
            if isinstance(v, (int, float)):
                xs.append(v); ys.append(m["aa"]["ii"])
        if len(xs) >= II_MIN_PAIRS:
            corr[k] = _pearson(xs, ys)
    corr = {k: c for k, c in corr.items() if c > 0.15}
    if not corr:
        return None

    # benchmark 校准闸门：只用「现役考卷」。判据是用该 benchmark 单指标预测有真实智力指数的模型，
    # 偏差(|实际-预测|均值) 与 MAE 都必须 ≤10 分、样本 ≥30。退役/饱和考卷会系统性虚高 14~41 分。
    calib, dropped = {}, {}
    for k, c in list(corr.items()):
        errs = []
        for m in measured:
            v = ((m.get("aa") or {}).get("scores") or {}).get(k)
            if not isinstance(v, (int, float)):
                continue
            p = _rank_pct(dist[k], v)
            if p is None:
                continue
            errs.append(m["aa"]["ii"] - _quantile(iis, p))
        if len(errs) < CAL_MIN_SAMPLES:
            dropped[k] = {"n": len(errs), "reason": "样本不足"}
            continue
        b = sum(errs) / len(errs)
        mae_k = sum(abs(x) for x in errs) / len(errs)
        calib[k] = {"n": len(errs), "bias": round(b, 1), "mae": round(mae_k, 1),
                    "current": abs(b) <= CAL_MAX_BIAS and mae_k <= CAL_MAX_MAE}
        if abs(b) > CAL_MAX_BIAS:
            dropped[k] = {"n": len(errs), "bias": round(b, 1), "mae": round(mae_k, 1), "reason": "旧考卷（需偏差校正）"}
    if not corr:
        return None
    fit = {"dist": dist, "corr": corr, "iis": iis, "n": len(measured), "calib": calib, "dropped": dropped,
           "method": "分位数映射（benchmark 百分位 → 智力指数分布，权重=与智力指数的相关性）"}

    # 留一验证：用同一个方法预测已收录的模型，给出 MAE
    errs, errs_cur = [], []
    for m in measured:
        sc = {k: v for k, v in ((m.get("aa") or {}).get("scores") or {}).items() if k in corr}
        if len(sc) < II_MIN_BENCH:
            continue
        acc = wsum = 0.0
        for k, v in sc.items():
            p = _rank_pct(dist[k], v)
            if p is None:
                continue
            w = corr[k]
            _c = calib.get(k) or {}
            implied = _quantile(iis, p) + (0.0 if _c.get("current") else (_c.get("bias") or 0.0))
            acc += w * implied; wsum += w
        if wsum <= 0:
            continue
        pred = acc / wsum
        e = abs(pred - m["aa"]["ii"])
        errs.append(e)
        sc_cur = {k: v for k, v in sc.items() if (calib.get(k) or {}).get("current")}
        if len(sc_cur) >= 2:
            a2 = w2 = 0.0
            for k, v in sc_cur.items():
                p = _rank_pct(dist[k], v)
                if p is None:
                    continue
                a2 += corr[k] * _quantile(iis, p); w2 += corr[k]
            if w2 > 0:
                errs_cur.append(abs(a2 / w2 - m["aa"]["ii"]))
    fit["mae"] = round(sum(errs) / len(errs), 2) if errs else None
    fit["mae_current"] = round(sum(errs_cur) / len(errs_cur), 2) if errs_cur else None
    fit["mae_legacy"] = round(sum(errs) / len(errs), 2) if errs else None
    mu = sum(iis) / len(iis)
    fit["ii_range"] = (round(iis[0], 1), round(iis[-1], 1))
    fit["mean"] = round(mu, 2)
    return fit


def predict_ii(model, fit):
    if not fit:
        return None
    sc = {k: v for k, v in (((model.get("aa") or {}).get("scores")) or {}).items()
          if k in fit["corr"] and k in fit["dist"]}
    if len(sc) < II_MIN_BENCH:
        return None
    acc = wsum = 0.0
    n_cur = 0
    pct, wsum_pct = 0.0, 0.0
    calib = fit.get("calib") or {}
    for k, v in sc.items():
        p = _rank_pct(fit["dist"][k], v)
        if p is None:
            continue
        w = fit["corr"][k]
        c = calib.get(k) or {}
        # 现役考卷已校准（偏差小），不校正；旧考卷按「实际-预测」的实测偏差下修
        implied = _quantile(fit["iis"], p) + (0.0 if c.get("current") else (c.get("bias") or 0.0))
        acc += w * implied; wsum += w
        pct += w * p; wsum_pct += w
        if c.get("current"):
            n_cur += 1
    if wsum <= 0:
        return None
    lo, hi = fit["iis"][0], fit["iis"][-1]
    value = max(lo, min(hi, acc / wsum))
    n = len(sc)
    conf = "high" if n_cur >= 3 else ("mid" if n_cur >= 1 else "low")
    return {"value": round(value, 2), "n_bench": n, "n_current": n_cur,
            "pctile": round(pct / wsum_pct, 1), "n_train": fit["n"],
            "mae": fit["mae_current"] if n_cur >= 3 else (fit["mae"] or 19.0),
            "conf": conf}


def compute_scores(models):
    """跨模型 5-95 分位截断归一化每个公开 benchmark → 维度分 → (实测/推算智力指数) → 综合分。
    维度分只用「现役考卷」，否则老模型靠 GPQA/IFBench 这类已饱和考卷把 instruct/knowledge 拉满，
    在主榜里反超新模型。"""
    fit = fit_ii_from_dims(models)
    allowed = {k for k, v in ((fit or {}).get("calib") or {}).items() if v.get("current")}
    raw = {}
    for m in models:
        for k, v in ((m.get("aa") or {}).get("scores") or {}).items():
            if isinstance(v, (int, float)) and (not allowed or k in allowed):
                raw.setdefault(k, []).append(v)
    bounds = {}
    for k, vs in raw.items():
        if len(vs) < MIN_COVERAGE:
            continue
        lo, hi = _pctile(vs, 0.05), _pctile(vs, 0.95)
        if hi > lo:
            bounds[k] = (lo, hi)

    # pass 1：维度分
    for m in models:
        sc = (m.get("aa") or {}).get("scores") or {}
        dims = {}
        for dim, keys in DIMS.items():
            vals = []
            for k in keys:
                if k in sc and k in bounds and isinstance(sc[k], (int, float)):
                    lo, hi = bounds[k]
                    if hi > lo:
                        vals.append(max(0.0, min(100.0, (sc[k] - lo) / (hi - lo) * 100)))
            if vals:
                dims[dim] = round(sum(vals) / len(vals), 1)
        m["scores"] = {"dims": dims, "benchmarks": sorted(sc.keys())}

    # pass 2：智力指数（实测 / 推算）
    iis = [m["aa"]["ii"] for m in models if (m.get("aa") or {}).get("ii") is not None]
    if not iis:
        for m in models:
            m["composite"] = m["basis"] = None
        return
    ii_lo, ii_hi = min(iis), max(iis)
    for m in models:
        ii = (m.get("aa") or {}).get("ii")
        if ii is not None:
            m["ii_norm"] = round(pct(ii, ii_lo, ii_hi), 1)
            m["ii_source"] = "measured"
            m["ii_est"] = None
        else:
            est = predict_ii(m, fit)
            if est and ii_lo <= est["value"] <= ii_hi:
                m["ii_norm"] = round(pct(est["value"], ii_lo, ii_hi), 1)
                m["ii_source"] = "predicted"
                m["ii_est"] = est
            else:
                m["ii_norm"] = None
                m["ii_source"] = None
                m["ii_est"] = est

    # pass 3：综合分（推算的智力指数同样占 45% 权重，避免缺失维度被重新归一而虚高）
    for m in models:
        dims = m["scores"]["dims"]
        base = m.get("ii_norm")
        if base is None and not dims:
            m["composite"] = None
            m["basis"] = None
            continue
        comp = wsum = 0.0
        if base is not None:
            comp += WEIGHTS["ii"] * base
            wsum += WEIGHTS["ii"]
        for d, w in WEIGHTS.items():
            if d == "ii" or w <= 0:
                continue
            v = dims.get(d, base)
            if v is None:
                continue
            comp += w * v
            wsum += w
        m["composite"] = round(comp / wsum, 2) if wsum else None
        m["basis"] = "ii+dims" if m["ii_source"] == "measured" else ("ii-est" if m["ii_source"] == "predicted" else "dims-only")
        m["scores"]["ii_norm"] = base
    return fit


TIER_NAMES = {
    "S": "S · 前沿旗舰",
    "A": "A · 主力旗舰",
    "B": "B · 通用/性价比",
    "C": "C · 轻量/端侧",
    "D": "D · 待评测/特化",
}
POS_KEYS = [
    ("旗舰", ("ultra", "max", "pro", "opus", "flagship", "apex", "premier")),
    ("轻量", ("flash", "air", "lite", "mini", "nano", "tiny", "micro", "edge", "small", "bolt", "fast")),
    ("特化", ("codex", "coder", "code", "math", "reasoner", "thinking", "omni", "vl", "vision",
              "audio", "image", "video", "guard", "embed", "transcribe", "decision", "preview", "exp")),
]


def size_class(total):
    if total is None:
        return None
    if total >= 200:
        return "超大"
    if total >= 70:
        return "大"
    if total >= 20:
        return "中"
    return "小"


def position_of(m):
    toks = [t for t in re.split(r"[^a-z0-9]+", (m["name"] or "").lower()) if t]
    for tag, keys in POS_KEYS:
        for k in keys:
            if any(t == k for t in toks):
                return tag
    return "通用"


def assign_tiers(models):
    ranked = [m for m in models if m.get("composite") is not None and not m.get("deprecated")
              and (m.get("basis") == "ii+dims" or (m.get("basis") == "ii-est"
                   and ((m.get("ii_est") or {}).get("n_bench") or 0) >= 3))]
    vals = sorted(m["composite"] for m in ranked)
    n = len(vals)

    def q(p):
        return vals[min(n - 1, int(n * p))]

    th_s, th_a, th_b = q(0.92), q(0.72), q(0.32)
    for m in models:
        m["position"] = position_of(m)
        m["size_class"] = size_class((m.get("params") or {}).get("total_b"))
        c = m.get("composite")
        ok = m.get("basis") == "ii+dims" or (m.get("basis") == "ii-est"
                                            and ((m.get("ii_est") or {}).get("n_bench") or 0) >= 3)
        if c is None or not ok:
            m["tier"] = "D"
        elif c >= th_s:
            m["tier"] = "S"
        elif c >= th_a:
            m["tier"] = "A"
        elif c >= th_b:
            m["tier"] = "B"
        else:
            m["tier"] = "C"
    order = {"S": 0, "A": 1, "B": 2, "C": 3, "D": 4}
    by_vendor = {}
    for m in models:
        by_vendor.setdefault(m["vendor"], []).append(m)
    for v, group in by_vendor.items():
        group.sort(key=lambda m: (order.get(m["tier"], 9), -(m.get("composite") or 0)))
        for i, m in enumerate(group, 1):
            m["rank_in_vendor"] = i
    return {"thresholds": {"S": th_s, "A": th_a, "B": th_b}, "ranked": n}


# ---------------------------------------------------------------- 成本
# 价格只做参考，不再折算「一次对话/一次 Agent」这类模拟成本


def cost_block(official_in, official_out, orow, zen, go):
    """价格只做参考：以官方列表价为主，渠道更低就把差额标出来；不算加权/模拟任务成本。"""
    providers = {}
    if official_in is not None or official_out is not None:
        providers["official"] = {"in": official_in, "out": official_out, "label": "官方列表价"}
    if orow and (orow.get("price_in") is not None or orow.get("price_out") is not None):
        providers["openrouter"] = {"in": orow.get("price_in"), "out": orow.get("price_out"), "label": "OpenRouter"}
    if zen and (zen.get("price_in") is not None or zen.get("price_out") is not None):
        providers["opencode_zen"] = {"in": zen.get("price_in"), "out": zen.get("price_out"), "label": "OpenCode Zen 按量"}
    base = providers.get("official") or {}
    base_sum = (base.get("in") or 0) + (base.get("out") or 0)
    for k, p in providers.items():
        in_sum = (p.get("in") or 0) + (p.get("out") or 0)
        p["sum"] = round(in_sum, 4) if (p.get("in") is not None and p.get("out") is not None) else None
        p["vs_official_pct"] = (round((in_sum / base_sum - 1) * 100) if (base_sum and p["sum"] is not None) else None)
    cheaper = [k for k, p in providers.items()
               if k != "official" and p.get("vs_official_pct") is not None and p["vs_official_pct"] < 0]
    cheaper.sort(key=lambda k: providers[k]["sum"])
    out = {
        "providers": providers,
        "cheaper": cheaper,                       # 比官方更便宜的渠道（按 入+出 合计比）
        "cheapest": cheaper[0] if cheaper else None,
        "go": None,
    }
    q = (go or {}).get("quota") or {}
    if go and q.get("go"):
        gp_in, gp_out = go.get("price_in"), go.get("price_out")
        out["go"] = {
            "quota_go": q.get("go"), "quota_plus": q.get("go-plus"), "quota_teams": q.get("go-teams"),
            "price_in": gp_in, "price_out": gp_out,
            "cap_in_m_tokens": round(q["go"] / gp_in, 1) if gp_in else None,
        }
    return out


# ---------------------------------------------------------------- 新模型登记
REG_PATH = None   # 运行期赋值
NEW_DAYS = 14


def update_registry(models, oc, orouter=None, signals=None):
    """记录每个模型的首次出现日 / 最近出现日 / 榜单数据进度，用于「新模型跟踪」。"""
    reg = jload(REG_PATH, {}) or {}
    if isinstance(reg.get("models"), list) and not reg.get("entries"):
        # 兼容早期版本：文件里只有前端视图列表，没有 entries（一次性迁移）
        reg = {"entries": {}, "baseline_at": (reg.get("baseline_at") or reg.get("generated_at", ""))[:10]}
    seen = reg.setdefault("entries", {})
    baseline = not seen
    today = now_iso()[:10]
    if baseline:
        reg["baseline_at"] = today
    # OpenRouter 的 created 时间戳可用来回填「首次出现」，比首次抓到的日期准
    created = {}
    for r in (orouter or []):
        c = r.get("created")
        if not c:
            continue
        try:
            d = datetime.fromtimestamp(int(c), CST).strftime("%Y-%m-%d")
        except Exception:
            continue
        for k in (r.get("slug"), r.get("id"), r.get("name")):
            if k:
                created[norm(k)] = d
    def _first_seen(cid):
        if cid in created:
            return created[cid]
        for k, v in created.items():
            if k.endswith(cid) or cid.endswith("-" + k) or cid.endswith(k):
                return v
        return today

    for m in models:
        rec = seen.get(m["id"]) or {"first_seen": _first_seen(m["id"]), "baseline": baseline}
        rec.update({"last_seen": today, "name": m["name"], "vendor": m["vendor"],
                    "aa_benchmarks": len(((m.get("aa") or {}).get("scores")) or {}),
                    "has_ii": m.get("ii_source") == "measured"})
        rec.setdefault("first_seen", today)
        if m.get("rank_global"):
            rec["status"] = "listed"
        elif rec["aa_benchmarks"]:
            rec["status"] = "partial"
        else:
            rec["status"] = "pending"
        seen[m["id"]] = rec
        m["first_seen"] = rec["first_seen"]
        m["days_seen"] = _days_between(rec["first_seen"], today)
        m["is_new"] = (not rec.get("baseline")) and m["days_seen"] <= NEW_DAYS
    # 博主提及、但我和 AA 都还没有的模型：只登记为信号，不进榜
    for sg in (signals or []):
        rid = "sig-" + sg["key"]
        if rid in seen:
            seen[rid].update({"last_seen": today, "name": sg["name"]})
        else:
            seen[rid] = {"first_seen": today, "last_seen": today, "name": sg["name"],
                         "vendor": "", "aa_benchmarks": 0, "has_ii": False, "baseline": False,
                         "status": "signal", "source": f'{sg["creator"]}({sg["platform"]})',
                         "url": sg["url"], "title": sg["title"]}
    # OpenCode 目录里出现、但 AA 还没收录的模型：登记为 pending，每天自动重查（AA 每日全量抓）
    matched = {m["id"] for m in models}
    for kind, lst in (("go", oc.get("go") or []), ("zen", oc.get("zen") or [])):
        for c in lst:
            cid = norm(c.get("id") or "")
            if not cid or cid in matched:
                continue
            rec = seen.get(cid) or {"first_seen": _first_seen(cid), "baseline": baseline}
            rec.update({"last_seen": today, "name": c.get("name") or c.get("id"),
                        "vendor": vendor_key(c.get("id") or ""), "aa_benchmarks": rec.get("aa_benchmarks", 0),
                        "has_ii": False, "status": "pending", "in_opencode": kind})
            rec.setdefault("first_seen", today)
            rec["days_seen"] = _days_between(rec["first_seen"], today)
            rec["is_new"] = (not rec.get("baseline")) and rec["days_seen"] <= NEW_DAYS
            seen[cid] = rec
    reg["updated_at"] = now_iso()
    jdump(REG_PATH, reg)
    return reg


def _days_between(a, b):
    try:
        return (datetime.strptime(b, "%Y-%m-%d") - datetime.strptime(a, "%Y-%m-%d")).days
    except Exception:
        return 0


def registry_view(reg, models):
    """给前端的新模型列表：首次出现 ≤ NEW_DAYS、或数据还没齐的模型。"""
    by_id = {m["id"]: m for m in models}
    out = []
    for cid, rec in (reg.get("entries") or {}).items():
        m = by_id.get(cid)
        days = _days_between(rec.get("first_seen") or "", now_iso()[:10])
        bench = rec.get("aa_benchmarks") or 0
        status = rec.get("status")
        if rec.get("baseline") and status != "partial":
            continue
        if status == "listed" and days > NEW_DAYS:
            continue
        if status == "pending" and (days > NEW_DAYS or rec.get("baseline")):
            continue
        out.append({
            "id": cid, "name": rec.get("name"), "vendor": rec.get("vendor"),
            "first_seen": rec.get("first_seen"), "last_seen": rec.get("last_seen"),
            "days": days, "benchmarks": bench, "status": status,
            "has_ii": rec.get("has_ii"), "rank": (m or {}).get("rank_global"),
            "composite": (m or {}).get("composite"), "tier": (m or {}).get("tier"),
            "in_opencode": rec.get("in_opencode"),
            "baseline": rec.get("baseline"),
            "source": rec.get("source"), "url": rec.get("url"), "title": rec.get("title"),
        })
    order = {"signal": 0, "partial": 1, "pending": 2, "listed": 3}
    out.sort(key=lambda x: (order.get(x["status"], 9), -(x["days"] or 0), x["name"] or ""))
    return out


# ---------------------------------------------------------------- 合并

def collect_creators(creators):
    """抓「值得跟的博主」的最新内容。掘金 API / YouTube RSS / 任意 RSS 都能直连，B站与公众号留给 AI 任务。"""
    items = []
    for c in creators:
        for pf in (c.get("platforms") or []):
            kind = pf.get("type")
            try:
                if kind == "juejin":
                    body = json.dumps({"user_id": pf["user_id"], "sort_type": 2, "cursor": "0", "limit": 20}).encode()
                    req = urllib.request.Request("https://api.juejin.cn/content_api/v1/article/query_list", data=body,
                                                 headers={"content-type": "application/json",
                                                          "user-agent": UA, "referer": "https://juejin.cn/"})
                    with urllib.request.urlopen(req, timeout=30) as r:
                        payload = json.loads(r.read().decode("utf-8", "ignore"))
                    for a in (payload.get("data") or []):
                        i = a.get("article_info") or {}
                        if not i.get("title"):
                            continue
                        items.append({"creator": c["name"], "creator_id": c["id"], "platform": "掘金",
                                      "title": _clean(i["title"]), "url": "https://juejin.cn/post/" + str(i.get("article_id")),
                                      "date": datetime.fromtimestamp(int(i.get("ctime") or 0), CST).strftime("%Y-%m-%d"),
                                      "brief": _clean((i.get("brief_content") or ""))[:120]})
                elif kind == "youtube":
                    url = "https://www.youtube.com/feeds/videos.xml?channel_id=" + pf["channel_id"]
                    xml = fetch(url)
                    for chunk in re.findall(r"<entry>(.*?)</entry>", xml, re.S)[:20]:
                        t = re.search(r"<title>(.*?)</title>", chunk, re.S)
                        l = re.search(r'<link rel="alternate" href="([^"]+)"', chunk)
                        d = re.search(r"<published>(\d{4}-\d{2}-\d{2})", chunk)
                        if t and l:
                            items.append({"creator": c["name"], "creator_id": c["id"], "platform": "YouTube",
                                          "title": _clean(_xml_unescape(t.group(1))), "url": l.group(1),
                                          "date": d.group(1) if d else "", "brief": ""})
                elif kind == "rss":
                    xml = fetch(pf["url"])
                    blocks = re.findall(r"<entry>(.*?)</entry>", xml, re.S) or re.findall(r"<item>(.*?)</item>", xml, re.S)
                    for chunk in blocks[:20]:
                        t = re.search(r"<title[^>]*>(.*?)</title>", chunk, re.S)
                        l = re.search(r'<link[^>]*href="([^"]+)"', chunk) or re.search(r"<link>(.*?)</link>", chunk, re.S)
                        d = re.search(r"<(?:published|updated|pubDate)>([^<]*)<", chunk)
                        if not (t and l):
                            continue
                        date = _parse_date(d.group(1)) if d else ""
                        items.append({"creator": c["name"], "creator_id": c["id"], "platform": "博客",
                                      "title": _clean(_xml_unescape(t.group(1))), "url": l.group(1).strip(),
                                      "date": date, "brief": ""})
            except Exception as e:
                log(f"  creator {c.get('name')}/{kind} 抓取失败: {type(e).__name__} {e}")
    items.sort(key=lambda x: x.get("date") or "", reverse=True)
    jdump(os.path.join(RAW, "creators.json"), {"generated_at": now_iso(), "items": items})
    return items


def _parse_date(raw):
    raw = (raw or "").strip()
    if not raw:
        return ""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if m:
        return m.group(0)
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(raw).strftime("%Y-%m-%d")
    except Exception:
        pass
    m = re.search(r"(\d{4})/(\d{2})/(\d{2})", raw)
    if m:
        return "-".join(m.groups())
    return raw[:16]


def _xml_unescape(s):
    s = (s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
          .replace("&quot;", '"').replace("&apos;", "'").replace("&#39;", "'").replace("&#x27;", "'"))
    return re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), s)


def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()



def _gen_key(m):
    """粗代际键：厂商 + 名称里第一个版本号的主版本（Claude Opus 5.5 / 5 → claude-opus-5）。"""
    n = m.get("name") or ""
    mm = re.match(r"^([A-Za-z][A-Za-z0-9 ._\-]*?)\s*v?(\d+)", n, re.I)
    if not mm:
        return None
    fam = re.sub(r"[^a-z0-9]+", "-", mm.group(1).lower()).strip("-")
    return f"{_vendor_key_of(m)}:{fam}:{mm.group(2)}"


def _vendor_key_of(m):
    return re.sub(r"[^a-z0-9]+", "-", (m.get("vendor") or "?").lower()).strip("-")



def hf_release_dates(models, limit_req=120):
    """开权重模型：用 HuggingFace 模型卡的 createdAt 补发布日期（只认名字对得上的仓库，避免张冠李戴）。"""
    cache_path = os.path.join(ROOT, "data", "release_cache.json")
    cache = jload(cache_path, {}) or {}
    # 先用缓存补（同一模型不重复请求 HF）
    for m in models:
        c = cache.get(m["id"]) or {}
        if c.get("date") and not m.get("released"):
            m["released"] = c["date"]
            m["released_src"] = "huggingface"
    todo = [m for m in models if not m.get("released") and m.get("open_weights")
            and (cache.get(m["id"]) or {}).get("checked") != now_iso()[:10]]
    todo = todo[:limit_req]
    if not todo:
        return 0
    def fetch_one(m):
        q = re.sub(r"[^A-Za-z0-9.\-]+", "-", m["name"]).strip("-")
        url = "https://huggingface.co/api/models?" + urllib.parse.urlencode(
            {"search": q, "limit": 12, "sort": "downloads", "direction": -1})
        try:
            rows = json.loads(fetch(url, timeout=25, retries=1))
        except Exception:
            return None
        key = re.sub(r"[^a-z0-9]", "", m["name"].lower())
        best = None
        for r in rows or []:
            base = str(r.get("id", "")).split("/")[-1]
            bkey = re.sub(r"[^a-z0-9]", "", base.lower())
            if not (bkey == key or bkey.startswith(key)):
                continue
            ca = (r.get("createdAt") or "")[:10]
            if ca and (best is None or ca < best):
                best = ca
        return best
    got = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        for m, d in zip(todo, ex.map(fetch_one, todo)):
            cache[m["id"]] = {"checked": now_iso()[:10], "date": d}
            if d:
                m["released"] = d
                m["released_src"] = "huggingface"
                got += 1
    jdump(cache_path, cache)
    return got

def fill_release_dates(models):
    """发布日期：OpenRouter created / HuggingFace 模型卡是准确的；release_fix.json 里 AI 补录的优先采用；
    剩下的按「同厂商同代际」的已知发布月份估算（标注 est）。"""
    fixes = jload(os.path.join(ROOT, "data", "release_fix.json"), {}) or {}
    for m in models:
        fx = (fixes.get("models") or {}).get(m["id"])
        if fx and fx.get("released"):
            m["released"] = fx["released"]
            m["released_src"] = fx.get("source") or "ai-research"
            m["released_url"] = fx.get("url")
    known = {}
    for m in models:
        if m.get("released"):
            m.setdefault("released_src", "openrouter")
            k = _gen_key(m)
            if k:
                known.setdefault(k, []).append(m["released"])
    filled = 0
    for m in models:
        if m.get("released"):
            continue
        k = _gen_key(m)
        anchor = sorted(known.get(k) or [])
        if not anchor:
            continue
        # 同代际取最早已知日期所在月份（代际首发通常在最早那个模型上）
        m["released_est"] = anchor[0][:7]
        m["released_src"] = "family-est"
        filled += 1
    return filled

def _family_key(name):
    """模型家族键：取到第一个含数字的 token 为止（GPT-6.2 Astra → gpt62、Gemini 4 Carbon → gemini4）。"""
    toks = re.split(r"[\s\-_]+", (name or "").strip())
    out = []
    for t in toks:
        out.append(t)
        if re.search(r"\d", t):
            break
    return re.sub(r"[^a-z0-9]", "", "".join(out).lower())



MODEL_RE = re.compile(r"\b((?:gpt|gemini|claude|glm|qwen|kimi|deepseek|llama|grok|mistral|mimo|ernie|doubao|step|seed|hunyuan|minimax|ring|longcat|solar|olmo|gemma)[-\s]?[a-z]?\d+(?:\.\d+)?)\b", re.I)


def extract_signals(items, models):
    """博主在聊、但 AA 和我站都还没收录的模型名 → 登记为「博主提及」信号（T+0 就能看到）。"""
    fam = {_family_key(m["name"]) for m in models}
    names = {re.sub(r"[^a-z0-9]", "", m["name"].lower()) for m in models}
    out, seen = [], set()
    for it in items:
        if it.get("model_id"):
            continue
        for raw in MODEL_RE.findall(it["title"]):
            name = re.sub(r"\s+", "-", raw.strip())
            key = re.sub(r"[^a-z0-9]", "", name.lower())
            if key in seen or key in names or key in fam:
                continue
            seen.add(key)
            out.append({"name": raw.strip(), "key": key, "title": it["title"], "url": it["url"],
                        "creator": it["creator"], "platform": it["platform"], "date": it.get("date") or ""})
    return out


def attach_creators(models, items):
    """把博主内容挂到模型上。匹配分两级：全名命中（gpt62astra）优先，家族命中（gpt62）次之并标记 family。"""
    full, fam = {}, {}
    for m in models:
        fk = _family_key(m["name"])
        if fk and len(fk) >= 4:
            fam.setdefault(fk, []).append(m["id"])
        full[re.sub(r"[^a-z0-9]", "", m["name"].lower())] = m["id"]
    by_id = {}
    for it in items:
        t = re.sub(r"[^a-z0-9]", "", it["title"].lower())
        hit_full = [mid for key, mid in full.items() if len(key) >= 5 and key in t]
        if hit_full:
            for mid in hit_full:
                it["match"] = "exact"
                by_id.setdefault(mid, []).append(it)
            it["model_id"] = max(hit_full, key=lambda x: len(full and x))
            continue
        hit_fam = [(fk, mids) for fk, mids in fam.items() if len(fk) >= 4 and fk in t]
        if hit_fam:
            fk, mids = max(hit_fam, key=lambda x: len(x[0]))
            for mid in mids:
                c = dict(it); c["match"] = "family"
                by_id.setdefault(mid, []).append(c)
            it["model_id"] = mids[0]
        else:
            it["model_id"] = None
    for m in models:
        arr = by_id.get(m["id"], [])
        arr.sort(key=lambda x: x.get("date") or "", reverse=True)
        m["creators"] = arr[:4]
    return sum(1 for it in items if it.get("model_id"))


def merge(aa, oc, orouter, hn, param_fix=None):
    or_by_slug, or_by_name = {}, {}
    for r in orouter:
        for k in (r.get("slug"), r.get("id")):
            if k:
                or_by_slug[norm(k)] = r
                or_by_slug.setdefault(norm(str(k).split("/")[-1]), r)   # anthropic/claude-x → claude-x
        or_by_name[norm(r.get("name"))] = r
    oc_go = {norm(x["id"]): x for x in oc["go"]}
    oc_zen = {norm(x["id"]): x for x in oc["zen"]}
    for x in oc["zen"]:
        if x.get("canonical"):
            oc_zen.setdefault(norm(x["canonical"]), x)

    models = []
    for a in aa:
        slug = norm(a["slug"])
        name = norm(a["name"])
        base = slug
        for pre in ("google-", "openai-", "anthropic-", "meta-", "deepseek-", "alibaba-", "qwen-", "moonshot-", "xai-", "mistral-", "amazon-", "microsoft-", "zhipu-"):
            if base.startswith(pre):
                base = base[len(pre):]
                break
        orow = or_by_slug.get(slug) or or_by_slug.get(base) or or_by_name.get(name)
        go = oc_go.get(slug) or oc_go.get(base) or oc_go.get(name)
        zen = oc_zen.get(slug) or oc_zen.get(base) or oc_zen.get(name)
        params = parse_params((orow or {}).get("desc"), a.get("param_class"), a.get("open_weights"), a.get("name"))
        fix = (param_fix or {}).get(slug)
        if fix and fix.get("total_b"):
            params.update({"total_b": fix["total_b"], "active_b": fix.get("active_b"),
                           "source": "curated", "src_url": fix.get("source")})
        if params["total_b"] is None and zen and zen.get("price_in"):
            params["source"] = "undisclosed"
        models.append({
            "id": slug,
            "name": a["name"],
            "vendor": vendor_key(a.get("vendor_raw") or a.get("vendor")),
            "vendor_raw": a.get("vendor_raw") or a.get("vendor"),
            "reasoning": a.get("reasoning"),
            "open_weights": a.get("open_weights"),
            "deprecated": a.get("deprecated"),
            "variants": a.get("variants") or [],
            "ctx": a.get("ctx") or (orow or {}).get("ctx") or (zen or {}).get("ctx"),
            "price": {"in": a.get("price_in"), "out": a.get("price_out"), "cache": a.get("cache_hit")},
            "speed": {"tps": round(a["tps"], 1) if a.get("tps") else None,
                      "ttft": round(a["ttft"], 2) if a.get("ttft") else None},
            "params": params,
            "aa": {"ii": a.get("ii"), "omniscience": a.get("omniscience"), "scores": a.get("scores"),
                   "suffix": a.get("suffix"), "param_class": a.get("param_class")},
            "heat": hn.get(a["name"]) or {"stories": 0, "points": 0, "comments": 0, "top": []},
            "opencode": {
                "go": bool(go),
                "go_quota": (go or {}).get("quota"),
                "go_training": (go or {}).get("training"),
                "go_zdr": (go or {}).get("zdr"),
                "go_price_in": (go or {}).get("price_in"),
                "go_price_out": (go or {}).get("price_out"),
                "zen": bool(zen),
                "zen_id": (zen or {}).get("id"),
            },
            "cost": cost_block(a.get("price_in"), a.get("price_out"), orow, zen, go),
            "links": {
                "aa": f"https://artificialanalysis.ai/models/{a['slug']}",
                "openrouter": f"https://openrouter.ai/models/{orow['id']}" if orow else None,
            },
            "desc": ((orow or {}).get("desc") or "")[:600],
            "released": (lambda c: (datetime.fromtimestamp(int(c), CST).strftime("%Y-%m-%d") if c else None))((orow or {}).get("created")),
        })
    n_hf = hf_release_dates(models)
    if n_hf:
        log(f"RELEASE: HuggingFace 补了 {n_hf} 个")
    n_rel = fill_release_dates(models)
    log(f"RELEASE: {sum(1 for m in models if m.get('released'))} 个精确 / +{n_rel} 个按代际估算月份")
    ii_fit = compute_scores(models)
    # 现役考卷覆盖数：没有现役考卷成绩的模型（只有 GPQA/IFBench/TerminalBench-Hard 等退役考卷）
    # 与现役模型不在一个口径，一律排在所有现役模型之后，只做「垫底区」排序，避免老模型插队。
    cur_keys = {k for k, v in ((ii_fit or {}).get("calib") or {}).items() if v.get("current")}
    for m in models:
        m["n_current"] = len(set(((m.get("aa") or {}).get("scores")) or {}) & cur_keys)
        # 只有 ≥3 项现役考卷（conf=high）才能跟现役模型同台；1~2 项或全退役考卷的一律进垫底区
        m["legacy_papers"] = bool(((m.get("aa") or {}).get("scores")) and m["n_current"] < 3
                                  and m.get("ii_source") != "measured")
        m["paper_band"] = ("measured" if m.get("ii_source") == "measured" else
                           ("current" if m["n_current"] >= 3 else "thin"))
    models.sort(key=lambda m: (m.get("composite") is None, -(m.get("composite") or 0)))
    pool = [m for m in models if m.get("composite") is not None and not m.get("deprecated") and not m.get("legacy_papers")]
    legacy = [m for m in models if m.get("composite") is not None and not m.get("deprecated") and m.get("legacy_papers")]
    rank = 0
    for m in pool:
        rank += 1
        m["rank_global"] = rank
        m["rank_band"] = "current"
    for m in legacy:
        rank += 1
        m["rank_global"] = rank
        m["rank_band"] = "legacy"
    for m in models:
        if m.get("composite") is None:
            m["rank_global"] = None
            m["rank_band"] = None
    tier_info = assign_tiers(models)
    if ii_fit:
        tier_info["ii_model"] = {"n_train": ii_fit["n"], "mae": ii_fit["mae"],
                                 "mae_current": ii_fit.get("mae_current"),
                                 "ii_range": ii_fit["ii_range"], "method": ii_fit["method"],
                                 "n_bench_used": len(ii_fit["corr"]),
                                 "calib": {k: v for k, v in (ii_fit.get("calib") or {}).items()
                                           if not v.get("current")}}
    return models, tier_info


def build_meta(models, oc, aa_count, or_count, hn_count, tier_info=None):
    vendors = {}
    for m in models:
        vendors.setdefault(m["vendor"], 0)
        vendors[m["vendor"]] += 1
    go_models = [m for m in models if m["opencode"]["go"]]
    return {
        "generated_at": now_iso(),
        "creators": (jload(os.path.join(ROOT, "data", "creators.json"), {}) or {}).get("creators") or [],
        "sources": {
            "artificial_analysis": {"models": aa_count, "url": "https://artificialanalysis.ai/leaderboards/models"},
            "opencode_go": {"models": len(oc["go"]), "url": "https://opencode.ai/docs/console/go"},
            "opencode_zen": {"models": len(oc["zen"]), "url": "https://opencode.ai/docs/console/models"},
            "openrouter": {"models": or_count, "url": "https://openrouter.ai/models"},
            "hacker_news": {"models": hn_count, "url": "https://hn.algolia.com"},
        },
        "counts": {"models": len(models), "scored": sum(1 for m in models if m.get("composite") is not None),
                   "vendors": len(vendors), "go_matched": len(go_models), "go_catalog": len(oc["go"]),
                   "ranked": sum(1 for m in models if m.get("rank_global"))},
        "vendors": dict(sorted(vendors.items(), key=lambda kv: -kv[1])),
        "tier_info": tier_info or {},
        "method": {
            "composite": "综合分 = 0.45×AA智力指数(归一化) + 0.18×编码 + 0.15×推理 + 0.12×Agent + 0.06×长上下文 + 0.04×指令遵循；缺失维度用智力指数回填并标注",
            "benchmarks": DIMS,
            "tiers": TIER_NAMES,
            "tier_rule": "按综合分全站分位：前 8% → S，8-28% → A，28-68% → B，其余 → C；AA 未收录智力指数的 → D（只展示不排名）。定位标签（旗舰/轻量/特化/通用）由模型名后缀与规模推断",
            "params": "优先正文明确写出的总/激活参数（OpenRouter 描述），其次 AA 规模档（tiny<8B / small 8-40B / medium 40-150B / large>150B），都没有标 undisclosed",
            "heat": "Hacker News 近 180 天相关讨论（Algolia API），points 加总；仅作热度参考，不计入能力分",
        },
    }


def main():
    args = sys.argv[1:]
    skip_hn = "--skip-hn" in args
    hn_limit = None
    if "--hn-limit" in args:
        hn_limit = int(args[args.index("--hn-limit") + 1])
    os.makedirs(RAW, exist_ok=True)

    aa = collect_aa()
    grouped = group_aa(aa)
    log(f"AA grouped: {len(aa)} variants -> {len(grouped)} base models")
    oc = collect_opencode()
    orouter = collect_openrouter()
    if skip_hn:
        hn = (jload(os.path.join(RAW, "hn.json"), {}) or {}).get("models", {})
        log(f"HN: cached {len(hn)}")
    else:
        names = [m["name"] for m in grouped]
        hn = collect_hn(names[:hn_limit] if hn_limit else names, limit=hn_limit)
    curated = jload(os.path.join(ROOT, "data", "curated.json"), {}) or {}
    models, tier_info = merge(grouped, oc, orouter, hn, curated.get("param_fix") or {})
    cf = jload(os.path.join(ROOT, "data", "creators.json"), {}) or {}
    cite = collect_creators(cf.get("creators") or []) if cf.get("creators") else []
    manual = (jload(os.path.join(ROOT, "data", "creator_manual.json"), {}) or {}).get("items") or []
    if manual:                                   # AI 任务人工补录（B站 / 公众号等无公开接口的源）
        # 同一 url 已在自动抓里时用人工补录**覆盖**：自动抓的标题常被截断（没有模型名→挂不上模型），
        # 人工补录的标题是全名，覆盖后才能匹配上（实测：鱼皮《DeepSeek 又偷偷更新了》）。
        idx = {x["url"]: i for i, x in enumerate(cite) if x.get("url")}
        prepend = []
        for x in manual:
            u = x.get("url")
            if not u:
                continue
            if u in idx:
                old = cite[idx[u]]
                merged = dict(x)
                if old.get("creator_id"):
                    merged.setdefault("creator_id", old["creator_id"])
                cite[idx[u]] = merged
            else:
                prepend.append(x)
        cite = prepend + cite
        log(f"CREATORS: +{len(manual)} 条人工补录")
    n_attached = attach_creators(models, cite) if cite else 0
    if cite:
        jdump(os.path.join(ROOT, "data", "creator_feed.json"),
              {"generated_at": now_iso(), "items": cite[:60]})
    log(f"CREATORS: {len(cf.get('creators') or [])} 位博主 / {len(cite)} 条内容 / {n_attached} 条匹配到模型")
    global REG_PATH
    REG_PATH = os.path.join(ROOT, "data", "registry.json")
    signals = extract_signals(cite, models) if cite else []
    if signals:
        log(f"CREATORS: {len(signals)} 个博主提及但未收录的模型 -> {[x['name'] for x in signals][:6]}")
    reg = update_registry(models, oc, signals=signals)
    view = registry_view(reg, models)
    out = dict(reg)                                  # 含 entries / baseline_at（原始状态，必须持久化）
    out.update({"generated_at": now_iso(), "new_days": NEW_DAYS,
                "counts": {"total": len(reg.get("entries") or {}),
                           "new": sum(1 for v in view if v["days"] <= NEW_DAYS and not v.get("baseline")),
                           "pending": sum(1 for v in view if v["status"] == "pending")},
                "models": view})                     # 前端视图
    jdump(os.path.join(ROOT, "data", "registry.json"), out)
    log(f"REGISTRY: {len(reg.get('entries') or {})} known, {len(view)} tracked, "
        f"{sum(1 for v in view if v['status']=='pending')} pending")
    jdump(os.path.join(ROOT, "data", "models.json"), {"generated_at": now_iso(), "models": models})
    jdump(os.path.join(ROOT, "data", "opencode.json"), {"generated_at": now_iso(), **oc,
                                                        "notes": {"quota": "go/plus/teams 为各档月度美元上限，模型间独立不可挪用",
                                                                  "window": "每模型 5h=20% / 周=50% / 月=100%"}})
    meta = build_meta(models, oc, len(grouped), len(orouter), len(hn), tier_info)
    jdump(os.path.join(ROOT, "data", "meta.json"), meta)
    n_list, n_det = build_frontend_data(models, meta)
    log(f"FRONTEND: list.json {n_list} 条 / detail {n_det} 个文件")
    publish()
    log(f"BUILD ok: {meta['counts']}")


PUBLISH_DIR = os.environ.get("PUBLISH_DIR", "/var/www/model-radar")   # nginx 静态根（www-data 可读）



LIST_FIELDS = ("id", "name", "vendor", "tier", "position", "size_class", "open_weights", "reasoning",
               "composite", "rank_global", "rank_in_vendor", "rank_band", "legacy_papers", "ii_source",
               "ii_norm", "ctx", "released", "released_est", "released_src", "is_new", "basis")


def _trim(m):
    """列表页字段：保持和详情一样的字段路径，但只留表格/筛选/排序用得到的部分。"""
    out = {k: m.get(k) for k in LIST_FIELDS if m.get(k) is not None}
    if (m.get("aa") or {}).get("ii") is not None:
        out["aa"] = {"ii": m["aa"]["ii"]}
    if m.get("ii_est"):
        e = m["ii_est"]
        out["ii_est"] = {k: e.get(k) for k in ("value", "conf", "n_current", "n_bench", "mae") if e.get(k) is not None}
    if (m.get("params") or {}).get("total_b"):
        out["params"] = {"total_b": m["params"]["total_b"]}
    if (m.get("price") or {}).get("in") is not None:
        out["price"] = {"in": m["price"]["in"], "out": m["price"].get("out")}
    if (m.get("speed") or {}).get("tps"):
        out["speed"] = {"tps": m["speed"]["tps"]}
    h = m.get("heat") or {}
    if h.get("points") or h.get("stories"):
        out["heat"] = {"points": h.get("points") or 0, "stories": h.get("stories") or 0}
    if (m.get("opencode") or {}).get("go"):
        out["opencode"] = {"go": True}
    cst = m.get("cost") or {}
    if cst.get("cheapest"):
        lab = (cst.get("providers") or {}).get(cst["cheapest"]) or {}
        out["cost"] = {"cheapest": cst["cheapest"], "providers": {cst["cheapest"]: {"label": lab.get("label")}}}
    return out


def build_frontend_data(models, meta):
    """拆成三份：list.json（首屏，~40KB）+ detail/<id>.json（点开才拉）+ 其余按页签懒加载。"""
    data = os.path.join(ROOT, "data")
    lst = [_trim(m) for m in models]
    jdump(os.path.join(data, "list.json"), {"generated_at": meta.get("generated_at"), "models": lst})
    det_dir = os.path.join(data, "detail")
    os.makedirs(det_dir, exist_ok=True)
    keep = set()
    for m in models:
        name = f'{re.sub(r"[^A-Za-z0-9._-]+", "_", m["id"])}.json'
        keep.add(name)
        jdump(os.path.join(det_dir, name), m)
    for name in os.listdir(det_dir):            # 清掉已不存在的模型
        if name.endswith(".json") and name not in keep:
            os.remove(os.path.join(det_dir, name))
    return len(lst), len(keep)

def publish():
    """site/* -> site/data/*.json -> /var/www/model-radar（nginx 静态根）"""
    site = os.path.join(ROOT, "site")
    data = os.path.join(site, "data")
    if not os.path.isdir(data):
        return
    for name in sorted(os.listdir(os.path.join(ROOT, "data"))):      # 全部前端数据文件（不含 raw/）
        if not name.endswith(".json") or name == "creators.json":
            continue
        src = os.path.join(ROOT, "data", name)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(data, name))
    cur = os.path.join(ROOT, "data", "curated.json")
    if os.path.exists(cur):
        shutil.copyfile(cur, os.path.join(data, "curated.json"))
    det_src = os.path.join(ROOT, "data", "detail")
    if os.path.isdir(det_src):
        det_dst = os.path.join(data, "detail")
        os.makedirs(det_dst, exist_ok=True)
        for name in os.listdir(det_src):
            shutil.copyfile(os.path.join(det_src, name), os.path.join(det_dst, name))
    if os.path.isdir(PUBLISH_DIR) and os.access(PUBLISH_DIR, os.W_OK):
        stamp = datetime.now(CST).strftime("%Y%m%d%H%M")
        html = open(os.path.join(site, "index.html"), encoding="utf-8").read()
        html = re.sub(r'(app\.js|i18n\.js|style\.css)(\?v=[^"\']*)?', lambda m: f"{m.group(1)}?v={stamp}", html)
        for name in ("app.js", "i18n.js", "style.css"):   # 先铺资产，再原子换 index，避免 404 -> MR 未定义空白
            shutil.copyfile(os.path.join(site, name), os.path.join(PUBLISH_DIR, name))
        tmp_index = os.path.join(PUBLISH_DIR, ".index.html.tmp")
        with open(tmp_index, "w", encoding="utf-8") as fh:
            fh.write(html)
        os.replace(tmp_index, os.path.join(PUBLISH_DIR, "index.html"))
        os.makedirs(os.path.join(PUBLISH_DIR, "data"), exist_ok=True)
        for name in os.listdir(data):
            src = os.path.join(data, name)
            if os.path.isdir(src):
                dst_dir = os.path.join(PUBLISH_DIR, "data", name)
                os.makedirs(dst_dir, exist_ok=True)
                for sub in os.listdir(src):
                    shutil.copyfile(os.path.join(src, sub), os.path.join(dst_dir, sub))
            else:
                shutil.copyfile(src, os.path.join(PUBLISH_DIR, "data", name))


if __name__ == "__main__":
    main()
