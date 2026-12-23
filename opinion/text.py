"""文本归一 + SimHash 去重（海量分析的第一道闸门）。"""
import hashlib
import re

URL_RE = re.compile(r"https?://\S+")
MENTION_RE = re.compile(r"[@#]\S+")
EMOJI_RE = re.compile("[\U00010000-\U0010ffff\u2600-\u27bf]", flags=re.UNICODE)
WS_RE = re.compile(r"\s+")

# 带货/抽奖/纯情绪等低信息量特征
NOISE_HINTS = ("抽奖", "转发抽", "优惠券", "返现", "点赞过", "领取", "团购", "代下单")


def norm(text):
    t = (text or "").lower()
    t = URL_RE.sub(" ", t)
    t = MENTION_RE.sub(" ", t)
    t = EMOJI_RE.sub(" ", t)
    t = re.sub(r"[^\w\u4e00-\u9fff ]+", " ", t)
    return WS_RE.sub(" ", t).strip()


def simhash(text, bits=64):
    v = [0] * bits
    for tok in norm(text).split():
        h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
        for i in range(bits):
            v[i] += 1 if (h >> i) & 1 else -1
    out = 0
    for i in range(bits):
        if v[i] > 0:
            out |= 1 << i
    return out


def hamming(a, b):
    return bin(a ^ b).count("1")


def is_noise(title, body):
    t = (title or "") + " " + (body or "")
    if len(norm(t)) < 12:
        return True
    return any(h in t for h in NOISE_HINTS)


def dedupe(items, threshold=3):
    """items: [{pid,title,body,...}] → (保留, 丢弃数)。同平台内 + 跨平台都去重。

    实现：4×16bit 分带 LSH。
    64 位 simhash 切成 4 个 16 位带，两条距离 ≤3 的指纹必然至少有一带完全相同
    （鸽笼原理：3 位差异最多打掉 3 个带）→ 只和「同带候选」比精确汉明距离，
    召回与两两全比完全一致，复杂度从 O(n²) 降到接近 O(n)。

    原实现是 any(hamming(h,x) for x in hashes) 的两两比对，25 万条量级下约 300 亿次比较，
    纯 Python 跑不完 —— 2026-12 那 11 天「打标任务 3600s 超时、opinion.json 不更新」
    就是栽在这一步。
    """
    keep, dropped = [], 0
    bands = [{} for _ in range(4)]
    for it in items:
        h = simhash((it.get("title") or "") + " " + (it.get("body") or ""))
        keys = [(h >> (16 * i)) & 0xFFFF for i in range(4)]
        cands = set()
        for i, k in enumerate(keys):
            cands.update(bands[i].get(k, ()))
        dup = False
        for idx in cands:
            if hamming(h, keep[idx][1]) <= threshold:
                dup = True
                break
        if dup:
            dropped += 1
            continue
        for i, k in enumerate(keys):
            bands[i].setdefault(k, []).append(len(keep))
        keep.append((it, h))
    return [it for it, _h in keep], dropped
