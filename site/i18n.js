/* MODEL RADAR — 中 / EN 界面切换（DOM 文本字典 + MutationObserver；不改动数据内容）
   规则：
   - EXACT：整段文本（忽略空白）精确匹配 → 整段换成英文；
   - FRAG：混合了数值的句子片段替换（按长度倒序）；
   - 证据/引用/链接等数据文本（a、.evrow、.meta）不翻译，保留原文。 */
(function () {
  "use strict";

  const EXACT_LIST = [
    // ---- 页面骨架 / 导航 / 筛选 ----
    ["MODEL RADAR · 模型雷达", "MODEL RADAR"],
    ["公开评测聚合 · 模型等级 · OpenCode Go 额度", "Public benchmark aggregation · model tiers · OpenCode Go quota"],
    ["全局总榜", "Overall leaderboard"],
    ["厂商榜 / 等级", "Vendors / tiers"],
    ["新模型跟踪", "New models"],
    ["口碑榜", "Opinion board"],
    ["方法论", "Methodology"],
    ["全部厂商", "All vendors"],
    ["S 旗舰", "S Flagship"],
    ["A 主力", "A Mainstay"],
    ["B 通用", "B General"],
    ["C 轻量", "C Lightweight"],
    ["D 待评测", "D Untested"],
    ["仅开源权重", "Open weights only"],
    ["仅 Go 订阅", "Go subscription only"],
    ["仅现役考卷", "Current benchmarks only"],
    ["按综合分", "By composite score"],
    ["按讨论热度", "By discussion heat"],
    ["按出字速度", "By output speed"],
    ["按输入单价↑", "By input price ↑"],
    ["按上下文", "By context"],
    ["按参数量", "By parameters"],
    ["按发布时间", "By release date"],
    ["模型", "Model"],
    ["厂商", "Vendor"],
    ["发布", "Released"],
    ["等级 / 定位", "Tier / position"],
    ["参数", "Params"],
    ["上下文", "Context"],
    ["$/M 入·出", "$/M in·out"],
    ["出字/s", "tok/s"],
    ["热度", "Heat"],
    ["综合分", "Composite"],
    ["▲ 点任意一行看详情：各维度分、思考档、民间讨论、订阅额度。综合分与等级口径见 [04] 方法论。",
     "▲ Click any row for details: per-dimension scores, thinking tiers, community discussion and subscription quota. The composite score and tier rules are explained in the Methodology tab."],
    ["= 该数值是推算的（智力指数按同类 benchmark 分位映射，参数量按规模档估），点开详情能看到推算依据与误差；",
     "= estimated value (Intelligence Index mapped by percentile across similar benchmarks; parameter count estimated from size class); open the detail pane for the derivation and error;"],
    ["旧考卷", "Legacy"],
    ["= 该模型只有 AA 已退役考卷的成绩，推算误差约 ±19 分； 完全没有 benchmark 可推的模型标",
     "= this model only has scores from AA's retired benchmarks; estimate error ≈ ±19 points; models with no benchmark at all are marked"],
    ["，不参与排名。点开任意模型可下拉选另一个模型逐项对比。",
     ", and are not ranked. Open any model and pick another from the dropdown to compare item by item."],
    // ---- 口碑榜 ----
    ["仅样本充足 (n_eff≥8)", "Well-sampled only (n_eff≥8)"],
    ["按争议度排", "By controversy"],
    ["口碑分", "Opinion score"],
    ["样本", "Samples"],
    ["争议度", "Controversy"],
    ["主要任务", "Top tasks"],
    ["最常被夸 / 被骂", "Most praised / criticized"],
    ["口碑分与 [01] 的考卷综合分是两套口径：这里是", "The opinion score and the [01] benchmark composite are two separate methodologies: this one is"],
    ["人说的话", "what people say"],
    ["——把 B站/小红书/X/HN/掘金/YouTube 等平台的帖子逐条抽取「态度 × 强度」， 按互动量加权、按 60 天半衰期衰减、同作者去重后做贝叶斯平滑（先验 6）。50 = 中立，>55 明显正面，<45 明显负面。",
     " — posts from Bilibili / Xiaohongshu / X / HN / Juejin / YouTube are labeled one by one for stance × intensity, weighted by engagement, decayed with a 60-day half-life, deduplicated per author and Bayesian-smoothed (prior 6). 50 = neutral, >55 clearly positive, <45 clearly negative."],
    ["2 × min(正方权重, 反方权重) / (正方权重 + 反方权重)", "2 × min(pro weight, con weight) / (pro weight + con weight)"],
    ["，再按各任务的有效样本数加权平均。", ", then averaged weighted by each task's effective sample size."],
    ["0 表示基本一边倒，1.0 表示正反各占一半、彻底分裂", "0 means essentially one-sided; 1.0 means evenly split, fully divided"],
    ["；对照：", "; reference:"],
    ["。 它衡量的是「同一模型内部意见是否打架」，与口碑分高低无关——一个 55 分但争议 0.8 的模型＝喜欢的人很喜欢、讨厌的人很讨厌，选之前要看展开里的原句。",
     ". It measures whether opinions about the same model clash, independent of the score level — a 55-score model with 0.8 controversy is loved by some and disliked by others; read the quotes in the expanded row before choosing."],
    ["⚠样本少", "⚠ Few samples"],
    ["= 有效样本 n_eff < 8（权重和，不是条数），数值只作参考不入榜；点任意一行看原句证据（含平台与链接）。",
     "= effective sample n_eff < 8 (sum of weights, not count); the score is indicative only and unranked; click any row to see quote evidence (with platform and link)."],
    // ---- 厂商榜 ----
    ["排序：厂商内等级 → 综合分", "Sort: tier within vendor → composite"],
    ["展开全部厂商", "Show all vendors"],
    ["只看主要厂商", "Main vendors only"],
    // ---- OpenCode Go ----
    ["类型", "Type"],
    ["月额度 Go / Plus / Teams", "Monthly quota Go / Plus / Teams"],
    ["价格 $/M（入/出）", "Price $/M (in/out)"],
    ["额度≈可跑", "Quota ≈ runnable"],
    ["数据政策", "Data policy"],
    ["额度为「各模型独立」的月度美元上限，不可挪用；每模型窗口 5 小时 20% / 周 50% / 月 100%（周一 00:00 UTC 重置）。 价格取官方目录的输入/输出单价（$/百万 token）",
     "Quotas are monthly USD caps per model, independent and non-transferable; per-model windows: 5h 20% / week 50% / month 100% (reset Monday 00:00 UTC). Prices are the official catalog input/output rates ($/million tokens)"],
    ["不含高峰加价", "excluding peak surcharge"],
    ["：标 ⚡ 的型号在工作日高峰（北京 09:00-12:00 / 14:00-18:00）单价 ×2。 「额度≈可跑」= 该模型 Go 档月额度 ÷ 输入价，只算输入、不含输出。 超额可选免费模型，或开 Extra Usage 回落账户余额。",
     ": models marked ⚡ cost ×2 during weekday peak hours (Beijing 09:00-12:00 / 14:00-18:00). \"Quota ≈ runnable\" = the model's Go-tier monthly quota ÷ input price, input only, excluding output. Beyond the quota, use free models or enable Extra Usage to fall back to account balance."],
    ["GO 目录模型", "GO catalog models"],
    ["最大单模型月额度 (Go)", "Largest single-model monthly quota (Go)"],
    ["全部模型额度相加", "Sum of all model quotas"],
    ["仅作规模参考 · 额度互相独立不可挪用", "Scale reference only · quotas are independent and non-transferable"],
    ["套餐", "Plans"],
    ["Teams $20/人 · 5h=20% 周=50% 月=100%", "Teams $20/user · 5h=20% week=50% month=100%"],
    ["数据更新", "Data updated"],
    ["GET /inference/go/v1/models 实时", "GET /inference/go/v1/models live"],
    ["入", "in"],
    ["出", "out"],
    // ---- 新模型 ----
    ["每日自动对比：新出现的模型只要", "Daily automatic diff: a newly appearing model — as soon as it"],
    ["有任何一项榜单数据", "has any benchmark data"],
    ["就立刻上榜（数据不全的按现有 benchmark 推算并标注），剩下的每天继续补。",
     " — goes on the board immediately (incomplete ones are estimated from available benchmarks and marked); the rest are filled in daily."],
    ["状态", "Status"],
    ["首次出现", "First seen"],
    ["已录入 benchmark", "Benchmarks logged"],
    ["综合分 / 排名", "Composite / rank"],
    ["来源", "Source"],
    ["博主最新（自动抓取，模型发布后 1~3 天）", "Latest from creators (auto-crawled, 1–3 days after release)"],
    ["日期", "Date"],
    ["博主", "Creator"],
    ["标题", "Title"],
    ["对应模型", "Model"],
    ["「评测中」= AA 已有部分 benchmark 但不足 3 项，先用现有数据推算（≈）并显示在校内，不进总榜排名； 「仅目录」= 只出现在 OpenCode / OpenRouter 目录、AA 还没有任何测评，继续每日重查。",
     "\"Testing\" = AA has some benchmarks but fewer than 3; estimated (≈) from existing data and shown on the card without an overall rank; \"Catalog only\" = listed only in the OpenCode / OpenRouter catalogs with no AA evaluation yet; rechecked daily."],
    ["基线已建立（", "Baseline established ("],
    ["）——今天没有新模型。", ") — no new models today."],
    ["从下一个交易日开始，新出现的模型会自动进入这里，并在拿到第一项 benchmark 后直接上榜。",
     "From the next trading day, newly appearing models enter here automatically and go straight onto the board once the first benchmark arrives."],
    ["博主提及", "Creator mention"],
    ["评测中", "Testing"],
    ["仅目录", "Catalog only"],
    ["已上榜", "On the board"],
    ["· 暂无排名", "· not ranked yet"],
    ["目录", "catalog"],
    ["/ 出", "/ out"],
    ["OpenCode Go 目录", "OpenCode Go catalog"],
    ["OpenCode Zen 目录", "OpenCode Zen catalog"],
    ["价格（$/百万 token，官方价为主）", "Prices ($ per million tokens; official price preferred)"],
    ["渠道", "Channel"],
    ["输入", "Input"],
    ["输出", "Output"],
    ["对比官方", "vs official"],
    ["· 基准", "· benchmark"],
    ["OpenCode Zen 按量", "OpenCode Zen pay-as-you-go"],
    ["没有比官方更低的公开渠道价。", "No public channel price below the official one."],
    ["OpenRouter 展示的是聚合最低报价（可能含限时促销或特定托管商），只作参考；下单前以渠道页面实价为准。",
     "OpenRouter shows the lowest aggregated offer (may include limited-time promos or specific hosts) — reference only; check the channel's live price before ordering."],
    ["差值 = 对比模型 − 当前模型；", "Delta = compared model − current model; "],
    ["出字速度 tok/s", "Output speed tok/s"],
    ["官方价 入·出 $/M", "Official price in·out $/M"],
    ["最低渠道价", "Cheapest channel price"],
    // ---- 方法论 ----
    ["数据从哪来", "Where the data comes from"],
    ["本页不是评测机构，只是搬运工。所有分数、价格、额度都来自下列公开来源，每日自动抓取，页面不手工改数：",
     "This page is not an evaluation body, just a porter. All scores, prices and quotas come from the public sources below, fetched automatically every day; numbers are never edited by hand:"],
    ["取了什么", "What is taken"],
    ["链接", "Link"],
    ["全局分怎么算", "How the overall score is computed"],
    ["先把每个公开 benchmark 在全体模型上做", "Each public benchmark is first min-max normalized across all models with"],
    ["5%~95% 分位截断", "5%–95% percentile clipping"],
    ["的 min-max 归一化（压掉离群值），按维度取均值，再加权：", " (outliers clipped), averaged per dimension, then weighted:"],
    ["缺失维度用 Artificial Analysis 智力指数（同样归一化）回填。", "Missing dimensions are backfilled with the Artificial Analysis Intelligence Index (normalized the same way)."],
    ["没有智力指数的模型怎么处理（推算）", "Models without an Intelligence Index (estimation)"],
    ["AA 常把刚发布、或只跑了一部分 benchmark 的模型标成“无智力指数”。直接按维度算会让它虚高——缺测的弱项被丢掉、权重被重新归一（GPT-5.3 Codex 曾因此排到第 4：它只有 9 个较老的 benchmark，gpqa 0.915 这类单项在归一后接近满分）。",
     "AA often marks newly released models, or those that ran only some benchmarks, as \"no Intelligence Index\". Scoring them directly by dimension inflates them — untested weak spots are dropped and weights renormalized (GPT-5.3 Codex once ranked #4 this way: it had only 9 older benchmarks, and single items like gpqa 0.915 approached full marks after normalization)."],
    ["现在的做法是", "The current approach is"],
    ["推算", "estimation"],
    ["：对每个公开 benchmark，先算它与已收录模型 AA 智力指数的相关性（只保留相关系数 > 0.15 的，当前用到 32 个 benchmark）；再看该模型在这个 benchmark 上处于全体模型的第几百分位；按相关性加权得到综合百分位，最后映射回智力指数的分布（",
     ": for each public benchmark, compute its correlation with the Intelligence Index of AA-rated models (keep only correlations > 0.15; currently 32 benchmarks are used); then find the model's percentile on that benchmark across all models; weight by correlation to get an overall percentile and finally map back into the Intelligence Index distribution ("],
    ["分位数映射", "percentile mapping"],
    ["，不会外推出公开范围之外的数字）。", ", never extrapolating beyond the published range)."],
    ["可信度让它自己交代：留一法回测（用同样方法预测已收录的 72 个模型）平均误差", "Confidence is stated upfront: leave-one-out backtesting (predicting the 72 models with a published Intelligence Index the same way) gives a mean error of"],
    ["±3.6 分", "±3.6 points"],
    ["；只用现役考卷时", "; with current benchmarks only,"],
    ["±2.9 分", "±2.9 points"],
    ["（智力指数区间 1.7~64.8）。页面上所有推算值都带", " (Intelligence Index range 1.7–64.8). All estimates on the page carry"],
    ["，详情里写明「推算 · 用了几个 benchmark · 同类误差」。参数量、价格缺口等同理：模型卡没有的用规模档估中位（",
     ", and the detail pane says \"estimated · N benchmarks · like-for-like error\". The same applies to parameter counts and missing prices: if the model card has none, estimate the median from the size class ("],
    ["），价格没有公开的显示 “—”，不猜。", "); unpublished prices show \"—\" — no guessing."],
    ["三个口径区（不同考卷不上同一张桌子）", "Three methodology zones (different tests never share one table)"],
    ["①主榜（现役考卷同口径）", "① Main board (current-benchmark methodology)"],
    ["：AA 实测智力指数，或有", ": AA-measured Intelligence Index, or"],
    ["≥3 项现役考卷", "≥3 current benchmarks"],
    ["（FrontierCode 2.0 / TerminalBench 4.1 / HLE-Diamond / Omniscience / CritPT-v2 / AutomationBench / GDPval / GDP-PDF 等）并据此推算的模型 —— 2026-11-30 为",
     " (FrontierCode 2.0 / TerminalBench 4.1 / HLE-Diamond / Omniscience / CritPT-v2 / AutomationBench / GDPval / GDP-PDF etc.) and estimated from them — as of 2026-11-30:"],
    ["103 个", "103 models"],
    ["。只有这一区参与 1..N 的名次。", ". Only this zone takes part in the 1..N ranking."],
    ["②垫底区", "② Bottom zone"],
    ["：只有旧版考卷（GPQA-Diamond / IFBench / TerminalBench-Hard / τ²-Bench / MMMU-Pro / 旧版 HLE 等，AA 已对它们停止打新分）或榜单数据不足 3 项的模型 —— 合计",
     ": models with only legacy benchmarks (GPQA-Diamond / IFBench / TerminalBench-Hard / τ²-Bench / MMMU-Pro / legacy HLE etc., which AA no longer scores) or fewer than 3 current benchmarks — total"],
    ["100 个", "100 models"],
    ["，按推算分排在主榜之后，编号续排（#104 起），表里有一条分隔线并标注「口径不同，勿直接比名次」。",
     ", placed after the main board by estimated score, numbering continues (#104 onward), with a divider in the table noting \"different methodology — do not compare ranks directly\"."],
    ["③未评分", "③ Unscored"],
    ["：连一项榜单数据都没有（只在 OpenCode / OpenRouter 目录里），不给分不给名次。",
     ": no benchmark data at all (only in the OpenCode / OpenRouter catalogs); no score, no rank."],
    ["口径一致性", "Methodology consistency"],
    ["：主榜里连「维度分」也只用现役考卷算 —— 早前维度分把 GPQA / IFBench / MMMU / τ² 这些已饱和考卷也算进去，导致只有部分现役考卷的老模型（如 Gemini 3.1 Pro Preview）靠 instruct 98 分挤进前 16，把一批 11 月的新模型压在下面。修正后该模型回落到 #36，前 20 名 100% 是 AA 实测模型。",
     ": even the dimension scores on the main board use only current benchmarks — earlier they included saturated tests like GPQA / IFBench / MMMU / τ², letting an older model with only some current benchmarks (e.g. Gemini 3.1 Pro Preview) squeeze into the top 16 on an instruct score of 98, pressing a batch of November models below. After the fix that model fell to #36, and the top 20 are 100% AA-measured models."],
    ["为什么这么做：旧考卷已经饱和，用它推出来的分系统性虚高（见下表），而老模型（o3、Llama 4、gpt-oss 这类）恰好只有旧考卷成绩，混在一张榜上就会出现「2026 年的模型打不过 2025 年的模型」——这不是模型弱，是考卷不同。把口径不同的挪到垫底区之后，主榜内同代际的强弱顺序才可信。",
     "Why: legacy benchmarks are saturated and scores estimated from them are systematically inflated (table below), while older models (o3, Llama 4, gpt-oss…) happen to have only legacy scores. Mixing them on one board produces \"2026 models losing to 2025 models\" — not because the model is weak but because the tests differ. Once different methodologies are moved to the bottom zone, ordering within a generation on the main board becomes trustworthy."],
    ["旧考卷偏差校正", "Legacy-benchmark bias correction"],
    ["AA 换过几轮考卷。同一套分位映射用在", "AA has rotated its benchmark sets several times. The same percentile mapping applied to"],
    ["已经退役/饱和", "retired/saturated"],
    ["的考卷上会系统性虚高：拿只用单个 benchmark 的预测去对 72 个有真实智力指数的模型回测，平均偏差是",
     " benchmarks is systematically inflated: backtesting single-benchmark predictions against the 72 models with a real Intelligence Index gives mean biases of"],
    ["GPQA-Diamond −28.4、TerminalBench-Hard −37.6、IFBench −41.2、τ²-Bench −26.5、MMMU-Pro −14.3、HLE（旧版）−20.0、CritPT（旧版）−16.4、AA-LCR −18.4",
     "GPQA-Diamond −28.4, TerminalBench-Hard −37.6, IFBench −41.2, τ²-Bench −26.5, MMMU-Pro −14.3, HLE (legacy) −20.0, CritPT (legacy) −16.4, AA-LCR −18.4"],
    ["；而现役考卷（FrontierCode 2.0 / TerminalBench 4.1 / HLE-Diamond / Omniscience / CritPT-v2 / AutomationBench 等）偏差都在 ±5 分内。",
     "; current benchmarks (FrontierCode 2.0 / TerminalBench 4.1 / HLE-Diamond / Omniscience / CritPT-v2 / AutomationBench etc.) all have bias within ±5 points."],
    ["所以管线给每个 benchmark 单独算了实测偏差（样本 ≥30 才用），", "So the pipeline computes a measured bias per benchmark (used only with ≥30 samples),"],
    ["旧考卷的推算值按该偏差下修", "shifts legacy-benchmark estimates down by that bias"],
    ["，现役考卷不动。只有旧考卷成绩的模型会在综合分旁标", ", and leaves current benchmarks alone. Models with only legacy scores get a"],
    ["（误差约 ±19 分，", " tag next to the composite (error ≈ ±19 points;"],
    ["不要和现役模型按名次硬比", "do not compare ranks against current-benchmark models directly"],
    ["）；想只看口径一致的模型，点工具栏的「仅现役考卷」。", "); to see only consistent models, click \"Current benchmarks only\" in the toolbar."],
    ["只有连 3 个 benchmark 都没有、或推算值落到公开范围之外的，仍标", "Models with no benchmarks at all (or estimates outside the published range) are marked"],
    ["不参与排名（这类只给维度分参考）。", " and not ranked (dimension scores are informational only)."],
    ["等级 / 定位怎么定", "How tiers / positions are set"],
    ["档", "Tier"],
    ["含义", "Meaning"],
    ["判定", "Rule"],
    ["前沿旗舰", "Frontier flagship"],
    ["综合分全站前 8%", "Top 8% of composite score"],
    ["主力旗舰", "Main flagship"],
    ["前 8%~28%", "8–28%"],
    ["通用 / 性价比", "General / value"],
    ["轻量 / 端侧", "Lightweight / edge"],
    ["其余有分模型", "Remaining scored models"],
    ["待评测 / 特化", "Untested / specialized"],
    ["可用维度 < 3 或已下架", "< 3 usable dimensions or delisted"],
    ["定位标签", "Position tags"],
    ["（旗舰 / 通用 / 轻量 / 特化）由模型名后缀与规模推断：", " (flagship / general / lightweight / specialized) are inferred from model-name suffixes and size:"],
    ["→ 旗舰；", "→ flagship;"],
    ["→ 轻量；", "→ lightweight;"],
    ["→ 特化。", "→ specialized."],
    ["参数量", "Parameters"],
    ["：优先用模型卡/简介里明确写出的总参数与激活参数（MoE 会记成", ": prefer the total and active parameters stated in the model card / summary (MoE is recorded as"],
    ["总/激活", "total/active"],
    ["）；没有公开数的闭源模型，用 Artificial Analysis 的规模档（tiny<8B / small 8-40B / medium 40-150B / large≥150B）估中位值，并在详情里标",
     "); for closed models without public numbers, estimate the median from Artificial Analysis's size class (tiny<8B / small 8-40B / medium 40-150B / large≥150B) and mark it in the detail pane as"],
    ["估算", "estimated"],
    ["成本怎么比", "How costs are compared"],
    ["同一模型常常有不止一个价格面，页面上分开列、", "One model often has several price surfaces; they are listed separately and"],
    ["不混着算", "never blended"],
    ["官方列表价", "Official list price"],
    ["—— 厂商公布价（Artificial Analysis 收录）；", " — vendor's published price (collected by Artificial Analysis);"],
    ["—— 聚合商转售价；", " — aggregator resale price;"],
    ["—— 按量付费价。三者可能一致也可能不一致（例如 GLM-5.3 官方 $1.4/$4.4，Zen 按量 $0.56/$1.76）。",
     " — pay-as-you-go price. They may or may not agree (e.g. GLM-5.3 official $1.4/$4.4, Zen pay-as-you-go $0.56/$1.76)."],
    ["混合 3:1", "Blended 3:1"],
    ["= (3×输入价 + 输出价) / 4 —— 按常见输入/输出 token 比例折算的“每百万 token 实际价”，用来横向比。",
     "= (3×input price + output price) / 4 — the effective \"price per million tokens\" at a common input/output ratio, for cross-model comparison."],
    ["单次对话", "One chat turn"],
    ["= 1k 输入 + 500 输出；", "= 1k input + 500 output;"],
    ["一次 Agent 会话", "One agent session"],
    ["= 30k 输入 + 5k 输出。都用", "= 30k input + 5k output. Both use"],
    ["最便宜渠道", "the cheapest channel"],
    ["的价格算，取价渠道写在详情里。", "'s price; the channel used is named in the detail pane."],
    ["不按 token 卖，是“每模型每月美元额度”：详情里给出 额度 ÷ 单价 = 可跑的输入 token 量，以及折合多少次对话 / 多少次 Agent 会话。",
     " is not sold by tokens but as a monthly USD allowance per model: the detail pane shows quota ÷ unit price = runnable input tokens, and the equivalent number of chats / agent sessions."],
    ["热度 / 民间评价", "Heat / community feedback"],
    ["热度的自动化部分是", "The automated part of heat is"],
    ["Hacker News 近 180 天", "Hacker News, last 180 days"],
    ["相关帖子的条数与点赞加总（Algolia API 实时抓），只当“火不火”的参考，", " — count of related posts and total upvotes (fetched live via the Algolia API), used only as an \"is it hot\" signal,"],
    ["不进能力分", "not part of the capability score"],
    ["。更细的民间口碑（公众号 / 社区长测 / 吐槽）由每周一次的人工+AI 更新任务维护，写进详情页的「民间评价」区块。",
     ". More detailed community opinion (blogs / long-term community tests / complaints) is maintained by a weekly human+AI update task and written into the \"community feedback\" section of the detail pane."],
    ["更新节奏", "Update cadence"],
    ["免责", "Disclaimer"],
    ["分数是相对量：同一套 benchmark 里「谁比谁强」，不代表绝对值。榜单会随上游数据与模型上下架变动；历史数据不留档，每次刷新即覆盖。",
     "Scores are relative: \"who is stronger than whom\" within one benchmark, not absolute values. The board changes with upstream data and model additions/retirements; no history is archived — each refresh overwrites."],
    // ---- app.js 静态标签 ----
    ["推理", "Reasoning"],
    ["编码", "Coding"],
    ["Agent/工具", "Agent/Tools"],
    ["指令遵循", "Instruction"],
    ["长上下文", "Long context"],
    ["知识/多模态", "Knowledge/Multimodal"],
    ["模型卡", "Model card"],
    ["模型名", "Model name"],
    ["规模档·估算", "size class · est."],
    ["未披露", "Undisclosed"],
    ["没有命中，换个关键词", "No match — try another keyword"],
    ["(下架)", "(delisted)"],
    ["参考", "Ref"],
    ["与官方持平", "same as official"],
    ["官方最低", "Official lowest"],
    ["模型对比", "Model comparison"],
    ["选择要对比的模型…", "Pick a model to compare…"],
    ["=推算值", "= estimate"],
    ["选一个模型，逐项比综合分、六维、每个 benchmark、价格与任务成本。", "Pick a model to compare composite, six dimensions, every benchmark, prices and task cost item by item."],
    ["载入对比模型…", "Loading comparison model…"],
    ["对比模型详情加载失败。", "Failed to load the comparison model."],
    ["指标", "Metric"],
    ["原始 benchmark（pp = 百分点）", "Raw benchmarks (pp = percentage points)"],
    ["博主实测 / 使用体验（自动跟踪，区别于榜单的主观参考）", "Creator reviews / hands-on (auto-tracked; subjective, separate from benchmarks)"],
    ["来源：跟着固定名单的博主抓文章/视频；「家族级」表示标题只提到模型家族（如 GPT-6.2），没有点名具体档位。",
     "Source: articles/videos from a fixed creator list; \"family-level\" means the title only names the model family (e.g. GPT-6.2) without a specific variant."],
    ["还没有抓到博主内容。", "No creator content fetched yet."],
    ["正在加载模型详情…", "Loading model details…"],
    ["详情加载失败，刷新重试。", "Failed to load details — refresh and retry."],
    ["思考档 / 变体（AA 实测）", "Thinking tiers / variants (AA-measured)"],
    ["档位", "Variant"],
    ["智力指数", "Intelligence Index"],
    ["首字延迟", "TTFT"],
    ["HN 讨论", "HN thread"],
    ["近 180 天没抓到相关讨论（冷门或名字差异）", "No related discussion in the last 180 days (niche or name mismatch)"],
    ["本周人工/评测更新任务尚未覆盖此模型，或暂无值得收录的长文。", "The weekly human/evaluation update task hasn't covered this model yet, or no long-form piece worth including."],
    ["关键参数", "Key specs"],
    ["◌ AA 未收录智力指数 · 不参与总榜排名", "◌ No AA Intelligence Index · not ranked overall"],
    ["全局排名", "Overall rank"],
    ["厂商内排名", "Rank within vendor"],
    ["AA 智力指数", "AA Intelligence Index"],
    ["未收录且无法推算", "Not listed and cannot be estimated"],
    ["发布时间", "Released"],
    ["HuggingFace 模型卡", "HuggingFace model card"],
    ["未收录", "Not listed"],
    ["参数（总）", "Parameters (total)"],
    ["激活参数", "Active parameters"],
    ["出字速度", "Output speed"],
    ["TTFT（含思考）", "TTFT (with thinking)"],
    ["价格 $/M", "Price $/M"],
    ["讨论热度", "Discussion heat"],
    ["OP 订阅", "OP subscription"],
    ["仅 Zen 按量", "Zen pay-as-you-go only"],
    ["不在 OpenCode 目录", "Not in the OpenCode catalog"],
    ["维度分（全站归一 0-100）", "Dimension scores (site-normalized 0–100)"],
    ["民间讨论（Hacker News · 近 180 天）", "Community discussion (Hacker News · last 180 days)"],
    ["精选评测 / 长文（人工+AI 精选）", "Featured reviews / long reads (human + AI curated)"],
    ["原始 benchmark 分（Artificial Analysis 实测）", "Raw benchmark scores (Artificial Analysis measured)"],
    ["分数", "Score"],
    ["AA 智力指数（综合多项公开评测的聚合）", "AA Intelligence Index (aggregate of several public evaluations)"],
    ["数据源：Artificial Analysis · OpenCode · OpenRouter · Hacker News", "Sources: Artificial Analysis · OpenCode · OpenRouter · Hacker News"],
    ["写代码", "Coding"],
    ["写作", "Writing"],
    ["长文", "Long-form"],
    ["闲聊", "Chitchat"],
    ["便宜", "Cheap"],
    ["多模态", "Multimodal"],
    ["数学", "Math"],
    ["本地", "Local"],
    ["杂项", "Other"],
    ["暂无原句证据", "No quote evidence yet"],
    ["数据接口拒绝了本次请求（403）。请用新版 Chrome / Edge / Safari 打开，或关闭广告拦截插件后重试。",
     "The data endpoint rejected this request (403). Please open with a recent Chrome / Edge / Safari, or disable ad-blockers and retry."],
    ["有维度分", "Scored"],
    ["上榜", "Ranked"],
    ["GO 目录", "GO catalog"],
    ["本地时间", "Local time"],
    // ---- 方法论表格数据源说明 & 更新节奏 ----
    ["智力指数、各 benchmark 原始分、出字速度、首字延迟、价格、规模档", "Intelligence Index, raw benchmark scores, output speed, TTFT, prices, size class"],
    ["订阅内模型清单、各档月额度、单价、训练/ZDR 标记", "In-subscription model list, monthly quota per tier, unit prices, training/ZDR flags"],
    ["公开模型目录与按量价格（含免费档）", "Public model catalog and pay-as-you-go prices (including free tier)"],
    ["模型简介（挖参数量/激活参数）、上下文、型号归并", "Model summaries (extracting parameter/active counts), context, variant merging"],
    ["近 180 天讨论热度（帖数 / 点赞 / 评论）", "Discussion heat over the last 180 days (posts / upvotes / comments)"],
    ["每日 10:05 由服务器上的纯脚本任务全量重抓并重建本页（不消耗模型额度）；每周一次人工 + AI 的评测更新任务补「精选评测 / 民间口碑 / 参数量估算」。两处任务都跑在同一台服务器上，写入即生效。",
     "Every day at 10:05 a script-only job on the server refetches everything and rebuilds this page (no model quota spent); a weekly human + AI task adds featured reviews / community opinion / parameter estimates. Both jobs run on the same server and take effect as soon as they write."],
    // ---- title / 属性 ----
    ["聚合公开评测的 AI 模型排行榜 + OpenCode Go 订阅额度面板", "Aggregated public-benchmark AI model leaderboard + OpenCode Go subscription quota panel"],
    ["搜索模型 / 厂商…  ( / 聚焦 )", "Search models / vendors…  ( / to focus )"],
    ["只看有 AA 现役考卷（FrontierCode 2.0 / HLE-Diamond / TerminalBench 4.1 等）成绩的模型，排除仅有旧版考卷的推算",
     "Only models with scores on AA current benchmarks (FrontierCode 2.0 / HLE-Diamond / TerminalBench 4.1 etc.); excludes estimates from legacy benchmarks only"],
    ["争议度高 = 同一模型既有人力挺也有人劝退", "High controversy = strong advocates and strong detractors for the same model"],
    ["0 = 一边倒；0.5 ≈ 3:1；1.0 = 正反各半。算法见下方说明", "0 = one-sided; 0.5 ≈ 3:1; 1.0 = evenly split. See the note below for the formula"],
    ["按规模档估算", "estimated from size class"],
    ["按同代际模型发布月份估算", "estimated from release month of same-generation models"],
    ["只有旧版考卷成绩（GPQA / IFBench / TerminalBench-Hard 等），与现役考卷口径不同，误差约 ±19 分",
     "legacy-benchmark scores only (GPQA / IFBench / TerminalBench-Hard etc.); different methodology from current benchmarks; error ≈ ±19 points"],
    ["按该模型 Go 档月额度 ÷ 输入价估算", "estimated as the model's Go-tier monthly quota ÷ input price"],
    ["工作日高峰（北京 09-12 / 14-18）单价 ×2", "weekday peak hours (Beijing 09–12 / 14–18): unit price ×2"],
    ["工作日高峰（北京 09:00-12:00 / 14:00-18:00）单价 ×2", "weekday peak (Beijing 09:00–12:00 / 14:00–18:00): unit price ×2"],
    ["AA 未收录智力指数：只给维度分参考，不参与总榜排名", "No AA Intelligence Index: dimension scores only, not ranked overall"],
    ["有渠道更便宜", "cheaper channel available"],
    ["榜单数据不足 3 项，暂不排名", "fewer than 3 benchmarks — not ranked yet"],
    ["省", "Save"],
    ["训练", "trained"],
    ["不训练", "not trained"],
    ["留存", "retained"],
    ["载入中…", "Loading…"],
    ["不训练 · ZDR", "not trained · ZDR"],
    ["不训练 · ", "not trained · "],
    ["训练 · ZDR", "trained · ZDR"],
    ["详情加载失败，刷新重试。", "Failed to load details; refresh and retry."],
    ["智力指数为推算值（按同类 benchmark 分位映射），不是 AA 实测", "Intelligence Index is estimated (percentile mapping across similar benchmarks), not AA-measured"],
    ["博主已经在聊，榜单还没收录", "creators are talking about it; not on the board yet"],
    ["有效样本不足", "insufficient effective samples"],
    [" 更便宜", " is cheaper"]
  ];

  // 混合了数值的句子片段（应用前会先把空白折叠成单空格）
  const FRAG_LIST = [
    ["跟着的博主：", "Creators followed: "],
    ["AA 智力指数（综合多项公开评测的聚合） —— 权重 ", "AA Intelligence Index (aggregate of several public evaluations) — weight "],
    ["推理 —— 权重 ", "Reasoning — weight "],
    ["编码 —— 权重 ", "Coding — weight "],
    ["Agent/工具 —— 权重 ", "Agent/Tools — weight "],
    ["指令遵循 —— 权重 ", "Instruction — weight "],
    ["长上下文 —— 权重 ", "Long context — weight "],
    ["↑ 以上为「现役考卷」同口径排名 · 以下 ", "↑ Above: current-benchmark ranking · Below: "],
    [" 个模型只有旧版考卷或榜单数据不足（<3 项现役考卷），口径不同，仅按推算分垫底排列，请勿与上方直接比名次",
     " models with only legacy benchmarks or fewer than 3 current benchmarks; different methodology — ordered at the bottom by estimated score, do not compare ranks directly with those above"],
    [" 个模型 · 最高 ", " models · top "],
    [" 个 —— 切到「全局总榜」按厂商筛", " more — switch to Overall leaderboard to filter by vendor"],
    ["其中 ", "of which "],
    [" 个 chat / ", " chat / "],
    [" 个其它类型", " other types"],
    ["低于官方 ", "below official "],
    ["比官方贵 ", "above official "],
    ["）· 按目录价 $", ") · at catalog price $"],
    [" 计，$ ", " — $ "],
    [" 约合 ", " ≈ "],
    ["M 输入 token", "M input tokens"],
    ["（各模型额度独立、不可挪用；5h=20% / 周=50% / 月=100%）", "(quotas are independent per model; 5h=20% / week=50% / month=100%)"],
    ["比官方便宜：", "Cheaper than official: "],
    [" · 月额度 $", " · monthly quota $"],
    [" 月额度 $", " monthly quota $"],
    ["（Plus $", " (Plus $"],
    [" / Teams $", " / Teams $"],
    ["）· 按目录价 $", ") · at catalog price $"],
    [" · 基准", " · benchmark"],
    ["推算 · ", "estimated · "],
    [" 个 benchmark · 同类误差 ±", " benchmarks · like-for-like error ±"],
    ["(归一 ", "(normalized "],
    ["（按同代际估算月份）", " (estimated from same-generation month)"],
    [" 入 · ", " in · "],
    [" 出 · 缓存 ", " out · cache "],
    [" 帖", " posts"],
    [" 项", " benchmarks"],
    ["天)", " days)"],
    [" · 家族级", " · family-level"],
    ["（知识/多模态仅展示，不计权）", " (Knowledge/Multimodal shown only, no weight)"],
    ["综合分权重：AA 智力 ", "Composite weights: AA Intelligence "],
    ["% · 编码 ", "% · Coding "],
    ["% · 推理 ", "% · Reasoning "],
    ["% · 长上下文 ", "% · Long context "],
    ["% · 指令 ", "% · Instruction "],
    [" —— 权重 ", " — weight "],
    ["数据源：", "Sources: "],
    ["任务明细：", "Task detail: "],
    ["，争议 ", ", controversy "],
    [" 争议 ", " controversy "],
    [" 模型 / ", " models / "],
    [" 有分 / ", " scored / "],
    [" 厂商 · Go ", " vendors · Go "],
    [" 条帖子 · 生成于 ", " posts · generated "],
    ["样本 ", "Samples: "],
    ["发布 ", "Released "],
    ["已发布 ", "Released "],
    ["现役考卷只有 ", "Only "],
    [" 项，其余为旧考卷，参考误差约 ±10 分", " current benchmark(s); the rest are legacy; indicative error ≈ ±10 points"],
    ["开源权重", "open weights"],
    ["闭源", "closed weights"],
    [" · 推理模型", " · reasoning model"],
    [" 估", " est."]
  ];

  const normKey = s => String(s).replace(/\s+/g, "");
  const EXACT = new Map(EXACT_LIST.map(([zh, en]) => [normKey(zh), en]));
  const FRAG = FRAG_LIST.slice().sort((a, b) => b[0].length - a[0].length);

  const ATTRS = ["title", "placeholder", "aria-label", "alt", "content"];
  const SKIP_SEL = "script,style,a,.evrow,.meta,.evrow td";

  let stored = null;
  try { stored = localStorage.getItem("mr-lang"); } catch (e) {}
  let LANG = stored === "en" || stored === "zh" ? stored
    : (/^zh/i.test(navigator.language || "zh") ? "zh" : "en");

  const TEXT_ORIG = new WeakMap();
  const ATTR_ORIG = new WeakMap();

  function translateText(s) {
    const k = normKey(s);
    if (!k) return s;
    if (EXACT.has(k)) return EXACT.get(k);
    let out = s.replace(/\s+/g, " ");
    for (const [zh, en] of FRAG) {
      if (out.indexOf(zh) !== -1) out = out.split(zh).join(en);
    }
    return out;
  }

  function skipped(node) {
    let p = node.nodeType === 1 ? node : node.parentElement;
    for (let i = 0; p && i < 6; i++, p = p.parentElement) {
      if (p.matches && p.matches(SKIP_SEL)) return true;
    }
    return false;
  }

  function doText(node) {
    if (skipped(node)) return;
    if (LANG === "en") {
      if (!TEXT_ORIG.has(node)) TEXT_ORIG.set(node, node.nodeValue);
      const src = TEXT_ORIG.get(node);
      const out = translateText(src);
      if (out !== node.nodeValue) node.nodeValue = out;
    } else {
      if (TEXT_ORIG.has(node)) {
        const o = TEXT_ORIG.get(node);
        if (o !== node.nodeValue) node.nodeValue = o;
      }
    }
  }

  function doAttr(el, name) {
    if (!el || el.nodeType !== 1) return;
    if (el.id === "langToggle") return;
    if (el.matches && el.matches("a")) return;
    const v = el.getAttribute(name);
    if (v == null) return;
    let rec = ATTR_ORIG.get(el);
    if (!rec) { rec = {}; ATTR_ORIG.set(el, rec); }
    if (LANG === "en") {
      if (!(name in rec)) rec[name] = v;
      const out = translateText(rec[name]);
      if (out !== v) el.setAttribute(name, out);
    } else if (name in rec) {
      if (rec[name] !== v) el.setAttribute(name, rec[name]);
    }
  }

  function walk(root) {
    if (!root) return;
    if (root.nodeType === 3) { doText(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 9 && root.nodeType !== 11) return;
    if (root.nodeType === 1) {
      if (root.matches && root.matches(SKIP_SEL)) return;
      for (const a of ATTRS) if (root.hasAttribute && root.hasAttribute(a)) doAttr(root, a);
    }
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    let n; const texts = [];
    while ((n = w.nextNode())) texts.push(n);
    texts.forEach(doText);
    const els = root.querySelectorAll ? root.querySelectorAll("[title],[placeholder],[aria-label],[alt]") : [];
    els.forEach(el => { for (const a of ["title", "placeholder", "aria-label", "alt"]) if (el.hasAttribute(a)) doAttr(el, a); });
    const md = root.querySelector && root.querySelector('meta[name="description"]');
    if (md) doAttr(md, "content");
  }

  let busy = false;
  let obs = null;
  function connect() {
    if (!obs) {
      obs = new MutationObserver(muts => {
        if (busy || LANG !== "en") return;
        busy = true; obs.disconnect();
        try {
          for (const m of muts) {
            if (m.type === "childList") m.addedNodes.forEach(nd => { if (nd.nodeType === 1 || nd.nodeType === 3) walk(nd); });
            else if (m.type === "characterData") doText(m.target);
            else if (m.type === "attributes") doAttr(m.target, m.attributeName);
          }
        } finally { obs.observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["title", "placeholder", "aria-label", "alt", "content"] }); busy = false; }
      });
    }
    obs.observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["title", "placeholder", "aria-label", "alt", "content"] });
  }

  function applyAll() {
    if (busy) return;
    busy = true;
    if (obs) obs.disconnect();
    try {
      document.documentElement.lang = LANG === "en" ? "en" : "zh-CN";
      walk(document.documentElement);
    } finally { busy = false; if (LANG === "en") connect(); }
  }

  // 给 app.js 用的渲染期双语助手（带数值的句子）
  window.MR = {
    get lang() { return LANG; },
    t(zh, en) { return LANG === "en" ? en : zh; },
    pos(s) {
      if (!s) return "";
      if (LANG !== "en") return s;
      return ({ "旗舰": "Flagship", "通用": "General", "轻量": "Lightweight", "特化": "Specialized" })[s] || s;
    },
    size(s) {
      if (!s) return "";
      if (LANG !== "en") return s;
      return ({ "小": "Small", "中": "Medium", "大": "Large", "超大": "XL" })[s] || s;
    }
  };

  function refreshApp() {
    try {
      if (typeof S === "undefined") return;
      // 恢复所有已渲染过的视图，并保持详情弹窗打开
      const openItem = document.querySelector("#modal.on") ? window.__mrDetail : null;
      const cmpVal = openItem ? ((document.getElementById("cmpSel") || {}).value || "") : "";
      if (typeof renderRows === "function") renderRows();
      if (typeof DATA !== "undefined" && DATA.length && typeof renderVendors === "function") renderVendors();
      if (typeof LAZY !== "undefined") {
        if (LAZY.go && typeof renderGo === "function") renderGo();
        if (LAZY.new && typeof renderNew === "function") renderNew();
        if (LAZY.opinion && typeof renderOpinion === "function") renderOpinion();
      }
      if (typeof renderMethod === "function") renderMethod();
      const va = document.getElementById("vendorAll");
      if (va) va.textContent = S.vendorAll ? MR.t("只看主要厂商", "Main vendors only") : MR.t("展开全部厂商", "Show all vendors");
      if (openItem && typeof openDetail === "function") {
        Promise.resolve(openDetail(openItem)).then(full => {
          const sel = document.getElementById("cmpSel");
          if (cmpVal && sel && full) { sel.value = cmpVal; if (typeof renderCompare === "function") renderCompare(full, cmpVal); }
        });
      }
    } catch (e) {}
  }

  function updateBtn() {
    const b = document.getElementById("langToggle");
    if (!b) return;
    b.textContent = LANG === "zh" ? "EN" : "中文";
    b.title = LANG === "zh" ? "Switch to English" : "切换到中文";
    b.setAttribute("aria-label", b.title);
  }

  function setLang(l) {
    if (l === LANG) return;
    LANG = l;
    try { localStorage.setItem("mr-lang", l); } catch (e) {}
    busy = true;
    if (obs) obs.disconnect();
    busy = false;
    refreshApp();           // 重渲染当前页签（含带数值的句子）
    applyAll();
    updateBtn();
  }

  function addButton() {
    if (document.getElementById("langToggle")) return;
    const hdr = document.querySelector("header");
    if (!hdr) return;
    const b = document.createElement("button");
    b.id = "langToggle";
    b.type = "button";
    b.onclick = () => setLang(LANG === "zh" ? "en" : "zh");
    const st = document.createElement("style");
    st.textContent = "#langToggle{position:fixed;top:14px;right:14px;z-index:40;background:rgba(10,14,20,.85);color:var(--cyan,#38bdf8);border:1px solid rgba(56,189,248,.35);border-radius:999px;padding:4px 12px;font-size:12px;letter-spacing:1px;cursor:pointer;backdrop-filter:blur(6px)}#langToggle:hover{border-color:var(--cyan,#38bdf8);color:#fff}";
    document.head.appendChild(st);
    document.body.appendChild(b);
    updateBtn();
  }

  function init() {
    addButton();
    applyAll();
    connect();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
