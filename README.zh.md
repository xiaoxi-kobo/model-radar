中文 | [English](README.md)

# MODEL RADAR · 模型雷达

把公开评测榜和社区里的真实讨论，做成一个每天自己刷新的模型选择页面。

线上站：**https://models.ai.libestor.top**（静态站，无登录）；页面右上角可切换 中文 / English

它回答两个不同的问题，分成两个页签、两套口径，互不混算：

| 页签 | 问题 | 数据来源 |
|---|---|---|
| **排行榜** | 考卷上谁分高 | Artificial Analysis、OpenCode Go/Zen、OpenRouter、Hacker News、博主 feed |
| **口碑榜** | 用的人怎么说 | 多平台帖子 + 评论 → LLM 逐条打标 → 聚合 |

---

## 一、排行榜（考卷分）

- **综合分** = `0.45×AA智力指数(归一) + 0.18×编码 + 0.15×推理 + 0.12×Agent + 0.06×长上下文 + 0.04×指令`。
  每个 benchmark 先做 5%–95% 分位截断的 min-max；覆盖模型 < 6 个的 benchmark 丢弃；维度缺失用智力指数回填。
- **等级**按全站分位：前 8% = S，8–28% = A，28–68% = B，其余 = C；数据不足 = D。
- **推算（≈）**：AA 未收录智力指数的模型，用「分位数映射」推算——先算每个 benchmark 与已收录模型智力指数的相关性（>0.15 才用），
  按相关性加权模型在各 benchmark 上的百分位，再映射回智力指数分布（不外推），留一法回测给出 MAE，页面上带 `≈`。
- **跨代考卷校准**：AA 换过几轮考卷，同一套映射在退役/饱和考卷上会系统性虚高，因此对每个 benchmark 单独回测 bias（样本 ≥30 才用），只给旧考卷的推算值做校正，并按命中现役考卷数标注置信度。
- **分区**：主榜（AA 实测，或 ≥3 项现役考卷并据此推算）正常排名；只有旧考卷/不足 3 项现役考卷的进垫底区续排并标注「口径不同」；一项都没有的不给分。
- **价格**：三个价格面分开列，不混算；只保留一个派生物——订阅额度 ÷ 目录单价 = 可跑输入 token（用该订阅目录自己的单价）。
- **发布日**：官方博客/文档 → OpenRouter `created` → HuggingFace 模型卡 → 同代际估算（标 `估`）→ `—`，不猜。

## 二、口碑榜（社区主观评价）

四道漏斗，每道都在控制成本与噪声：

1. **清洗**：过短（<12 字）、含带货词（抽奖/返现/优惠券）丢弃；SimHash(64bit) 汉明距离 ≤3 判重（分带 LSH 加速），跨平台去重。
2. **实体识别**：只在命中模型词典（由榜单模型名自动生成别名）的帖子上跑 LLM；别名取「品牌+版本+型号」拼接，不收 `pro/mini/flash` 这类通用词。
3. **打标**：LLM 批量（10 条/次，`thinking:false`，并发 6，直连上游）输出严格 JSON：模型 / 任务 / 态度 stance(-1~1) / 强度 / 方面 / 原句 / 置信度。结果按文本 hash 缓存，重跑不重复付费。评论作为独立记录进同一管线。
4. **聚合**（每条 模型×任务 独立算）：

```
s = stance × intensity                                  单条态度
w = min(1 + log1p(赞 + 2×评论 + 0.02×播放), 4)           互动热度对数压缩
d = 0.5^(天数/60)                                       60 天半衰期
μ = Σ(w·conf·d·s) / (Σ(w·conf·d) + 6)                   先验 6
score = 50 + 50μ                                        ci = 1.96σ/√n_eff
争议度 = 2·min(正权重, 反权重) / (正+反)，按各任务 n_eff 加权
```

护栏：`n_eff < 8` 不排名（只标样本不足）；同作者对同模型只计最强一条；统计单元是具体型号，不做家族聚合；
超过 400 天的型号不进榜；证据只保留「平台 · 日期 · 原句 · 原文链接」，隐去作者昵称并打码 `@`。

**历史榜**：打标结果按 `created_at` 切月/周（共 60 个时段）写入 SQLite 追溯库（`state/trace.db`，只追加），导出 `data/opinion-history/`。

---

## 目录结构

```
pipeline.py                排行榜：采集 → 聚合 → 算分 → 发布（纯 stdlib，单文件）
opinion/
  pipeline.py              口碑榜：读库 → 清洗去重 → 认模型 → 打标 → 聚合 → data/opinion.json
  label.py                 批量打标（LLM，JSON 缓存，失败二分重试 + 截断抢救）
  aggregate.py             态度聚合、有效样本、置信区间、争议度
  entities.py              模型别名与实体匹配
  normalize.py             模型名碎片合并与归一
  text.py                  清洗 / 去重
  history.py               周/月历史榜生成
  trace.py                 追溯库（SQLite，只追加 upsert）与导出
  db.py                    posts / comments 表结构（采集端另一项目，schema 兼容即可）
site/                      前端：index.html / app.js / style.css（原生 JS，无构建）
deploy/nginx.conf          nginx server block 示例
scripts/regen_opencode.py  只重算单个数据源
data/                      每次运行的产物（不入库，见 .gitignore）
state/                     缓存与 SQLite（不入库）
```

## 快速开始

```bash
# 排行榜（纯标准库）
python3 pipeline.py --skip-hn        # 复用 HN 缓存重建
python3 -m http.server 8000 -d site  # 预览 http://localhost:8000

# 口碑榜（需要 state/social.db 里有 posts/comments 表，见 opinion/db.py）
pip install -r requirements.txt
export OPENCODE_API_KEY=...          # 打标用，OpenAI 兼容接口
python3 -m opinion.pipeline --all    # 产出 data/opinion.json
python3 -m opinion.history           # 周/月历史榜
python3 -m opinion.trace --all       # 追溯库
```

## 环境变量

| 变量 | 用途 |
|---|---|
| `OPENCODE_API_KEY` | 打标 + 拉 OpenCode Go 目录（缺它排行榜仍可用，只是没有订阅额度信息） |
| `OPENCODE_ENV_FILE` | 可选：指向一个含 `PROXY_UPSTREAM_API_KEY=` 的 dotenv 文件 |
| `MODEL_RADAR_LIST` | 口碑模块读取的模型清单，默认 `data/list.json` |
| `PUBLISH_DIR` | 发布目录（默认 `/var/www/model-radar`，可写时自动同步） |

仓库内不含任何凭证，也不含抓取到的数据。

## 部署

`deploy/nginx.conf` 是线上使用的 server block 示例：TLS、`/data/` 只接受同源 `Sec-Fetch-Site: same-origin` 的请求、
UA 黑名单、限流。`pipeline.py` 发布时会把 `site/*` 与 `data/*.json` 同步到 `PUBLISH_DIR`。

## 自动化形态

- **每日纯脚本**：全量重抓 → 重建 → 发布，成功静默、失败才告警；顺手把「新模型 + 数据不全」写成待办。
- **条件触发的 AI 任务**：待办为 0 直接结束；不为 0 才最多挑 3 个模型去搜评测、补长文与参数量，写入 `data/curated.json` 后重建。
- 人工/自动修正统一写 `data/curated.json`，不直接改 `data/models.json`（会被下次采集覆盖）。

## 边界

- 数据来自公开接口与公开页面，仅做聚合与换算，不创造数据；推算值均带 `≈` 并附误差说明。
- 口碑是**主观样本的统计**，不是产品质量结论；样本不足的模型不排名。
- 抓取请遵守各站点条款与频率限制；引用评测内容请回到原文链接。
- 本项目不构成任何选型或采购建议。

## License

[MITNC-1.0](LICENSE) — MIT + NO CLAUDE。可自由使用、修改、分发；不得授权给 Anthropic 及其关联方使用。
