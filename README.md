English | [中文](README.zh.md)

> Detailed docs under `docs/` are currently written in Chinese.

# MODEL RADAR · 模型雷达

Turns public benchmark leaderboards and real community discussion into a single model-selection page that refreshes itself every day.

Live site: **https://models.ai.libestor.top** (static, no login; the web UI switches between 中文 / English in the header)

It answers two different questions, split into two tabs with two methodologies that are never mixed:

| Tab | Question | Data sources |
|---|---|---|
| **Leaderboard** | Who scores higher on the exams | Artificial Analysis, OpenCode Go/Zen, OpenRouter, Hacker News, creator feeds |
| **Opinion board** | What the people using it say | Multi-platform posts + comments → per-item LLM labeling → aggregation |

---

## 1. Leaderboard (benchmark scores)

- **Composite score** = `0.45×AA Intelligence Index (normalized) + 0.18×coding + 0.15×reasoning + 0.12×Agent + 0.06×long-context + 0.04×instruction`.
  Each benchmark is first min-max normalized with 5%–95% percentile clipping; benchmarks covering < 6 models are dropped; missing dimensions are backfilled with the Intelligence Index.
- **Tier** by site-wide percentile: top 8% = S, 8–28% = A, 28–68% = B, the rest = C; insufficient data = D.
- **Estimates (≈)**: for models AA has no Intelligence Index for, use "percentile mapping" — compute each benchmark's correlation with the Intelligence Index of catalogued models (use only > 0.15), weight the model's percentile on each benchmark by correlation, then map back into the Intelligence Index distribution (no extrapolation); leave-one-out backtesting gives the MAE, shown with `≈` on the page.
- **Cross-generation calibration**: AA has rotated benchmark sets several times and the same mapping systematically overestimates on retired/saturated benchmarks, so a bias is backtested per benchmark (used only with ≥ 30 samples) and applied only to estimates from legacy benchmarks; confidence is labelled by how many current benchmarks are hit.
- **Zones**: the main board (AA-measured, or ≥ 3 current benchmarks and estimated from them) ranks normally; models with only legacy benchmarks or fewer than 3 current benchmarks go to a bottom zone, still ranked, marked "different methodology"; models with none are not scored.
- **Prices**: three price surfaces are listed separately and never blended; only one derived value is kept — subscription quota ÷ catalog unit price = runnable input tokens (using that subscription catalog's own unit price).
- **Release date**: official blog/docs → OpenRouter `created` → HuggingFace model card → same-generation estimate (marked `est.`) → `—`, no guessing.

## 2. Opinion board (community subjective evaluation)

Four funnels, each controlling cost and noise:

1. **Cleaning**: drop posts that are too short (< 12 characters) or contain promo words (giveaways/cashback/coupons); SimHash (64-bit) Hamming distance ≤ 3 dedupe (banded LSH acceleration), cross-platform.
2. **Entity recognition**: run the LLM only on posts that hit the model dictionary (aliases generated automatically from leaderboard model names); aliases join "brand+version+model", excluding generic words like `pro/mini/flash`.
3. **Labeling**: LLM in batches (10 posts per call, `thinking:false`, concurrency 6, direct to upstream) outputs strict JSON: model / task / stance (−1..1) / intensity / aspect / quote / confidence. Results are cached by text hash so reruns are not charged twice. Comments enter the same pipeline as independent records.
4. **Aggregation** (computed per model × task):

```
s = stance × intensity                                  single-item attitude
w = min(1 + log1p(likes + 2×comments + 0.02×views), 4)   log-compressed engagement
d = 0.5^(days/60)                                       60-day half-life
μ = Σ(w·conf·d·s) / (Σ(w·conf·d) + 6)                   prior 6
score = 50 + 50μ                                        ci = 1.96σ/√n_eff
controversy = 2·min(pos weight, neg weight) / (pos+neg), weighted by each task's n_eff
```

Guardrails: `n_eff < 8` is not ranked (only "insufficient sample"); for the same author and model only the strongest item counts; the statistical unit is the concrete model, never family aggregation; models older than 400 days are excluded from the board; evidence keeps only "platform · date · quote · original link", author nicknames are removed and `@` handles are masked.

**History boards**: labeled results are bucketed by `created_at` into months/weeks (60 periods in total) into a SQLite trace store (`state/trace.db`, append-only) and exported to `data/opinion-history/`.

---

## Layout

```
pipeline.py                leaderboard: collect → aggregate → score → publish (stdlib only, single file)
opinion/
  pipeline.py              opinion board: read db → clean/dedupe → match models → label → aggregate → data/opinion.json
  label.py                 batch labeling (LLM, JSON cache, binary-split retry on failure, truncation salvage)
  aggregate.py             attitude aggregation, effective sample size, confidence intervals, controversy
  entities.py              model aliases and entity matching
  normalize.py             model-name fragment merging and normalization
  text.py                  cleaning / dedupe
  history.py               weekly/monthly history boards
  trace.py                 trace store (SQLite, append-only upsert) and export
  db.py                    posts / comments schema (collector is another project; schema compatible)
site/                      frontend: index.html / app.js / style.css (vanilla JS, no build)
deploy/nginx.conf          example nginx server block
scripts/regen_opencode.py  recompute one data source only
data/                      per-run outputs (not committed, see .gitignore)
state/                     caches and SQLite (not committed)
```

## Quick start

```bash
# leaderboard (stdlib only)
python3 pipeline.py --skip-hn        # rebuild reusing HN cache
python3 -m http.server 8000 -d site  # preview http://localhost:8000

# opinion board (needs posts/comments tables in state/social.db, see opinion/db.py)
pip install -r requirements.txt
export OPENCODE_API_KEY=...          # for labeling, OpenAI-compatible endpoint
python3 -m opinion.pipeline --all    # outputs data/opinion.json
python3 -m opinion.history           # weekly/monthly history boards
python3 -m opinion.trace --all       # trace store
```

## Environment variables

| Variable | Purpose |
|---|---|
| `OPENCODE_API_KEY` | Labeling + fetching the OpenCode Go catalog (the leaderboard still works without it, just without subscription quota info) |
| `OPENCODE_ENV_FILE` | Optional: path to a dotenv file containing `PROXY_UPSTREAM_API_KEY=` |
| `MODEL_RADAR_LIST` | Model list read by the opinion module, defaults to `data/list.json` |
| `PUBLISH_DIR` | Publish directory (defaults to `/var/www/model-radar`, auto-synced when writable) |

The repository contains no credentials and no scraped data.

## Deployment

`deploy/nginx.conf` is the example server block used in production: TLS, `/data/` only accepts same-origin requests with `Sec-Fetch-Site: same-origin`, a UA blacklist, rate limiting. On publish, `pipeline.py` syncs `site/*` and `data/*.json` to `PUBLISH_DIR`.

## Automation shape

- **Daily script-only job**: full refetch → rebuild → publish; silent on success, alerts only on failure; it also writes "new models + incomplete data" as a to-do list.
- **Conditionally triggered AI job**: exits immediately if the to-do list is empty; otherwise picks at most 3 models to search for reviews, long-form write-ups and parameter counts, writes `data/curated.json` and rebuilds.
- Manual/automatic fixes all go to `data/curated.json`; never edit `data/models.json` directly (it gets overwritten by the next fetch).

## Boundaries

- Data comes from public APIs and public pages; the project only aggregates and converts, it does not create data. Estimated values carry `≈` with an error note.
- Opinion is **statistics over subjective samples**, not a conclusion about product quality; models with too few samples are not ranked.
- Scraping must respect each site's terms and rate limits; cite the original link when referencing reviews.
- This project is not a selection or procurement recommendation.

## License

[MITNC-1.0](LICENSE) — MIT + NO CLAUDE. Free to use, modify and distribute; may not be licensed to Anthropic and its affiliates.
