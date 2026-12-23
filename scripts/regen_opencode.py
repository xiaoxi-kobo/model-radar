"""只重抓 OpenCode Go/Zen 目录并重写 data/opencode.json（不动其它数据）。

用途：给 Go 专栏补字段（如 peak 高峰加价标记）时，不必跑整条 pipeline
（pipeline 会重抓 AA/OpenRouter/HN，几分钟且会触发 AI 补数据任务）。

用法：
  .venv/bin/python scripts/regen_opencode.py
然后照常 publish（或直接拷 data/opencode.json 到 /var/www/model-radar/data/）。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pipeline as P  # noqa: E402


def main():
    oc = P.collect_opencode()
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()) + "+08:00",
        **oc,
        "notes": {
            "quota": "go/plus/teams 为各档月度美元上限，模型间独立不可挪用",
            "window": "每模型 5h=20% / 周=50% / 月=100%",
            "price": "price_in/price_out 为 $/M token 基准价；peak=true 表示工作日高峰（北京 09-12 / 14-18）单价 ×2",
        },
    }
    path = os.path.join(P.ROOT, "data", "opencode.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    g = out.get("go") or []
    n_peak = sum(1 for x in g if x.get("peak"))
    print(f"写出 {path}：go {len(g)} 个（其中有高峰加价 {n_peak} 个）/ zen {len(out.get('zen') or [])} 个")
    for x in g[:5]:
        print(f"  {x['name'][:26]:<26} 入{x.get('price_in')} 出{x.get('price_out')} 额度{x.get('quota', {}).get('go') if x.get('quota') else None}"
              + ("  ⚡" if x.get("peak") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
