"""批量打标：每条帖子 → 结构化观点（模型 / 任务 / 态度 / 强度 / 证据原句）。

成本纪律：
- 只对「命中模型词典」且非噪声的帖子打标（先过滤再花钱）；
- 一次请求 25 条，输出严格 JSON，坏行重试一次；
- 结果按 pid + 文本 hash 缓存到 state/labels.json，重跑不再付费。
"""
import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "state", "labels.json")
ENV = os.environ.get("OPENCODE_ENV_FILE", "")
BASE = "https://opencode.ai/inference/go/openai/v1"
# 直连上游（不经记忆垫片）：实测 prompt_tokens 35 vs 垫片的 10438，成本差 300 倍

TASKS = ["code", "writing", "longform", "agent", "vision", "cheap", "local", "chat", "math", "other"]

PROMPT = """你是中文/英文社区内容分析器。给定一批帖子（每条有 id），逐条判断作者对「模型」的主观评价。

对每条输出一个对象，字段：
- id: 原样返回
- models: 被评价的模型名，**必须写完整型号**（如 "Gemini 4 Argon"，不要拆成 "Gemini 4" + "Argon" 两段），最多3个；只谈价格/行业不带模型就给空数组
- tasks: 讨论的使用场景，取值限定 ["code","writing","longform","agent","vision","cheap","local","chat","math","other"]
- stance: -1 到 1 的浮点数。作者整体态度：-1=明显失望/劝退，-0.5=偏负面，0=中立/陈述事实，0.5=正面，1=极力推荐
- intensity: 0 到 1，评价的强烈程度（"垃圾"=0.9，"还行"=0.4）
- aspect: 评价针对的方面，如 ["speed","price","中文","准确性","幻觉","上下文","工具调用","限流"]
- quote: 最能代表态度的一句原文（不要改写，≤80字）
- confidence: 0 到 1，你不确定就低

判定要点：
- 纯新闻/转载/榜单截图不算评价 → stance=0, intensity=0
- 「性价比高」属于正面，但要记 aspect=price
- 带货、抽奖、求关注 → 整条丢弃，输出 {"id":..,"drop":true}

只输出 JSON 数组，不要解释。

帖子：
"""
CONF_SCHEMA = {"type": "array"}


def _api_key():
    """OpenCode Go 的 key：优先进程环境，其次 TDAI .env。"""
    k = os.environ.get("OPENCODE_API_KEY") or os.environ.get("PROXY_UPSTREAM_API_KEY")
    if k:
        return k.strip()
    if ENV:
        try:
            for line in open(ENV):
                if line.startswith("PROXY_UPSTREAM_API_KEY="):
                    return line.split("=", 1)[1].strip()
        except Exception:
            pass
    return ""


def call_llm(posts, model="deepseek-v4.1-flash", timeout=180):
    key = _api_key()
    if not key:
        raise RuntimeError("缺 API key：设 OPENCODE_API_KEY 环境变量（或 OPENCODE_ENV_FILE 指向含 PROXY_UPSTREAM_API_KEY 的 .env）")
    lines = []
    for p in posts:
        body = (p.get("body") or "")[:380].replace("\n", " ")
        lines.append(f'id={p["pid"]} | 平台={p["platform"]} | 标题={p.get("title") or ""} | 正文={body}')
    msg = PROMPT + "\n".join(lines)
    r = requests.post(BASE + "/chat/completions",
                      headers={"Authorization": f"Bearer {key}", "content-type": "application/json",
                               "x-opencode-session": "social-bus-analysis"},
                      json={"model": model, "temperature": 0.1, "max_tokens": 4000, "thinking": False,
                            "messages": [{"role": "user", "content": msg}]}, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"llm HTTP {r.status_code}: {r.text[:160]}")
    txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
    if not txt:
        raise RuntimeError("空响应（可能被 max_tokens 截断）")
    m = re.search(r"\[.*", txt, re.S)
    if not m:
        raise RuntimeError(f"返回不是 JSON 数组: {txt[:120]}")
    body = m.group(0)
    try:
        return json.loads(body)
    except Exception:
        salv = _salvage(body)
        if salv:
            return salv
        raise RuntimeError(f"JSON 解析失败: {body[:120]}")


def load_cache():
    if os.path.exists(CACHE):
        try:
            return json.load(open(CACHE))
        except Exception:
            return {}
    return {}


def save_cache(c):
    tmp = CACHE + ".tmp"
    json.dump(c, open(tmp, "w"), ensure_ascii=False)
    os.replace(tmp, CACHE)


def _key(p):
    h = hashlib.md5(((p.get("title") or "") + (p.get("body") or "")).encode()).hexdigest()[:10]
    return f'{p["platform"]}:{p["pid"]}:{h}'


def _salvage(txt):
    """输出被截断时，逐个对象抢救（找成对的 {...}）。"""
    out, depth, start = [], 0, None
    for i, ch in enumerate(txt):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    out.append(json.loads(txt[start:i + 1]))
                except Exception:
                    pass
                start = None
    return out


def _label_chunk(chunk, model, verbose):
    """先整批，失败就对半拆；最后抢救截断的 JSON。"""
    try:
        return call_llm(chunk, model=model)
    except Exception as e:
        if len(chunk) > 1:
            mid = len(chunk) // 2
            return _label_chunk(chunk[:mid], model, verbose) + _label_chunk(chunk[mid:], model, verbose)
        if verbose:
            print(f"    单条也失败，跳过: {str(e)[:70]}")
        return []


def label_all(posts, batch=10, sleep=0.0, verbose=True, model="deepseek-v4.1-flash", workers=6,
              deadline=None, save_every=30):
    """批量打标。deadline 是 epoch 秒：到点后不再发新请求，已完成的照常落盘。

    两个防「白干」的设计（2026-12 踩过：11 天打标全白跑）：
    1. **边跑边存缓存**：原来只在结尾 save_cache，被 cron 3600s 杀掉后 4 小时的工作全丢，
       下一轮还是从零开始，于是永远跑不完。
    2. **时间预算**：到 deadline 就收工，宁可少打一点也要让 pipeline 走到聚合、把
       opinion.json 写出来——榜单停更比少几条样本严重得多。
    """
    cache = load_cache()
    lock = threading.Lock()
    todo = [p for p in posts if _key(p) not in cache]
    if verbose:
        print(f"待打标 {len(todo)} 条（缓存命中 {len(posts) - len(todo)}）", flush=True)
    chunks = [todo[i:i + batch] for i in range(0, len(todo), batch)]
    done = [0]
    saved = [0]
    skipped = [0]

    def work(chunk):
        if deadline and time.time() > deadline:
            skipped[0] += len(chunk)
            return 0
        res = _label_chunk(chunk, model, False)
        by_id = {str(x.get("id")): x for x in res if isinstance(x, dict)}
        n = 0
        with lock:
            for p in chunk:
                lab = by_id.get(str(p["pid"]))
                if lab is None:
                    continue
                cache[_key(p)] = lab
                n += 1
            done[0] += n
            if done[0] % 50 == 0 or (verbose and done[0] <= 50):
                print(f"  打标 {done[0]}/{len(todo)}", flush=True)
            # 边跑边落盘：每完成 save_every 批就写一次，被杀也不丢
            if len(chunks) and (len(cache) - saved[0]) >= save_every * batch:
                save_cache(cache)
                saved[0] = len(cache)
        return n

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(work, chunks))
    save_cache(cache)
    if verbose:
        if skipped[0]:
            print(f"  ⏱ 到时间预算，跳过 {skipped[0]} 条（下轮续跑，缓存不丢）", flush=True)
        print(f"缓存总量 {len(cache)} 条", flush=True)

    out = []
    for p in posts:
        k = _key(p)
        if k in cache:
            out.append({**p, "label": cache[k]})
    return out
