/* MODEL RADAR — 前端渲染 */
window.MR = window.MR || { lang: "zh", t: (zh) => zh, pos: (s) => s || "", size: (s) => s || "" };
const DIMS_ORDER = ["reason", "code", "agent", "instruct", "longctx", "knowledge"];
const DIMS_LABEL = { reason: "推理", code: "编码", agent: "Agent/工具", instruct: "指令遵循", longctx: "长上下文", knowledge: "知识/多模态" };
const WEIGHTS = { ii: .45, reason: .15, code: .18, agent: .12, instruct: .04, longctx: .06, knowledge: 0 };
const SRC_LABEL = { "model-card": "模型卡", "model-name": "模型名", "aa-size-class": "规模档·估算", undisclosed: "未披露" };

let DATA = [], META = {}, GO = { go: [], zen: [] }, CURATED = {}, byId = {};
let FEED = [];
const S = { tab: "overview", q: "", vendor: "", tiers: new Set(), ow: false, go: false, cur: false, sort: "composite", vendorAll: false };
const hasCurrent = m => m.ii_source === "measured" || ((m.ii_est || {}).n_current || 0) > 0;

const $ = s => document.querySelector(s);
function priceTip(m) {
  const p = (m.cost && m.cost.providers && m.cost.providers[m.cost.cheapest]) || {};
  let label = p.label || "";
  label = label ? label.replace("按量", MR.lang === "en" ? " pay-as-you-go" : "按量") : MR.t("有渠道", "a channel");
  return label + MR.t(" 更便宜", " is cheaper");
}
const el = (t, c, h) => { const e = document.createElement(t); if (c) e.className = c; if (h !== undefined) e.innerHTML = h; return e; };
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
const num = (v, d = 1) => v == null ? "—" : (Math.round(v * 10 ** d) / 10 ** d).toLocaleString();
const pctext = v => v > 0 ? "#" + v : "—";

function fp(v) {
  if (v == null) return "—";
  if (v === 0) return "0";
  if (v < 0.01) return v.toFixed(4);
  if (v < 0.1) return v.toFixed(3);
  if (v < 1) return v.toFixed(2);
  return v < 10 ? v.toFixed(1) : Math.round(v).toString();
}
function fctx(c) {
  if (!c) return "—";
  if (c >= 1e6) return (c / 1e6).toFixed(c % 1e6 ? 1 : 0) + "M";
  return Math.round(c / 1024) + "K";
}
function fpar(m) {
  const p = m.params || {};
  if (!p.total_b) return '<span class="dim">—</span>';
  const mark = p.source === "aa-size-class" ? '<span class="warn" title="按规模档估算">≈</span>' : "";
  const act = p.active_b ? `<span class="dim">/${num(p.active_b, 0)}</span>` : "";
  return `${mark}${num(p.total_b, 0)}B${act}`;
}
function tierBadge(t) { return `<span class="badge b-${t}">${t}</span>`; }
function heatCell(h) {
  if (!h || !h.points) return '<span class="dim">0</span>';
  const w = Math.min(100, Math.log10(h.points + 1) / 3 * 100);
  return `<span class="num">${h.points}</span> <span class="bar" style="display:inline-block;width:34px;vertical-align:middle"><i style="width:${w}%"></i></span>`;
}

function relCell(m) {
  if (m.released) return `<span title="发布 ${m.released}">${m.released.slice(0, 7)}</span>`;
  if (m.released_est) return `<span class="warn" title="按同代际模型发布月份估算">${m.released_est} 估</span>`;
  return '<span class="dim">—</span>';
}

function lowTag(m) {
  const e = m.ii_est || {};
  if (m.ii_source !== "predicted" || e.conf === "high") return "";
  if (e.conf === "low")
    return `<span class="low-tag" title="只有旧版考卷成绩（GPQA / IFBench / TerminalBench-Hard 等），与现役考卷口径不同，误差约 ±19 分">旧考卷</span>`;
  return `<span class="low-tag" title="现役考卷只有 ${e.n_current || 1} 项，其余为旧考卷，参考误差约 ±10 分">参考</span>`;
}

/* ---------------- 过滤/排序 ---------------- */
function filtered() {
  const q = S.q.trim().toLowerCase();
  let rows = DATA.filter(m => {
    if (S.vendor && m.vendor !== S.vendor) return false;
    if (S.tiers.size && !S.tiers.has(m.tier)) return false;
    if (S.ow && !m.open_weights) return false;
    if (S.go && !m.opencode?.go) return false;
    if (S.cur && !hasCurrent(m)) return false;
    if (q && !((m.name || "") + " " + (m.vendor || "") + " " + (m.position || "")).toLowerCase().includes(q)) return false;
    return true;
  });
  const key = {
    composite: m => -(m.composite ?? -1),
    heat: m => -(m.heat?.points || 0),
    tps: m => -(m.speed?.tps || 0),
    price_in: m => m.price?.in ?? 1e9,
    ctx: m => -(m.ctx || 0),
    params: m => -(m.params?.total_b || 0),
    released: m => -Date.parse(m.released || (m.released_est ? m.released_est + "-01" : "1970-01-01")),
  }[S.sort];
  rows.sort((a, b) => {
    if (S.sort === "composite") {
      const ra = a.rank_global || 9e9, rb = b.rank_global || 9e9;
      if (ra !== rb) return ra - rb;          // 未上榜（无 AA 智力指数）沉底
    }
    return key(a) - key(b) || (a.rank_global || 9e9) - (b.rank_global || 9e9);
  });
  return rows;
}

function renderRows() {
  const rows = filtered();
  const tb = $("#rows");
  tb.innerHTML = "";
  if (!rows.length) { tb.innerHTML = '<tr><td colspan="10" class="empty">没有命中，换个关键词</td></tr>'; return; }
  const frag = document.createDocumentFragment();
  window.__sepDone = false;
  rows.forEach(m => {
    const tr = el("tr");
    const sc = m.composite;
    tr.innerHTML = `
      <td class="rk ${m.rank_global === 1 ? "top1" : ""}">${m.rank_global || '<span class="dim">·</span>'}</td>
      <td><span class="mname">${esc(m.name)}</span>${m.open_weights ? ' <span class="ow">OPEN</span>' : ""}${m.opencode?.go ? ' <span class="go-tag">GO</span>' : ""}${m.is_new ? ' <span class="new-tag">NEW</span>' : ""}${m.rank_global ? "" : ' <span class="dim" title="榜单数据不足 3 项，暂不排名">评测中</span>'}${m.deprecated ? ' <span class="dim">(下架)</span>' : ""}</td>
      <td class="vend hide-s">${esc(m.vendor)}</td>
      <td class="hide-s num dim">${relCell(m)}</td>
      <td>${tierBadge(m.tier)}<span class="pos">${esc(MR.pos(m.position))}${m.size_class ? " · " + MR.size(m.size_class) : ""}</span></td>
      <td class="hide-s num">${fpar(m)}</td>
      <td class="hide-s num dim">${fctx(m.ctx)}</td>
      <td class="hide-s num dim">${fp(m.price?.in)}·${fp(m.price?.out)}${m.cost?.cheapest ? ' <span class="go-tag" title="' + esc(priceTip(m)) + '">' + MR.t("省", "Save") + '</span>' : ""}</td>
      <td class="hide-s num dim">${m.speed?.tps ? Math.round(m.speed.tps) : "—"}</td>
      <td class="hide-s">${heatCell(m.heat)}</td>
      <td><div style="display:flex;align-items:center;gap:8px"><span class="score">${m.ii_source === "predicted" ? '<span class="warn" title="智力指数为推算值（按同类 benchmark 分位映射），不是 AA 实测">≈</span>' : ""}${lowTag(m)}${sc == null ? "—" : num(sc, 1)}</span>
        <span class="bar" style="width:60px"><i style="width:${Math.max(2, sc || 0)}%;${m.basis === "dims-only" ? "opacity:.45" : ""}"></i></span>${m.basis === "dims-only" ? '<span class="dim" title="AA 未收录智力指数：只给维度分参考，不参与总榜排名">◌</span>' : ""}</div></td>`;
    tr.onclick = () => openDetail(m);
    if (S.sort === "composite" && m.rank_band === "legacy" && !window.__sepDone) {
      window.__sepDone = true;
      const sep = el("tr");
      sep.className = "seprow";
      sep.innerHTML = `<td colspan="10">↑ 以上为「现役考卷」同口径排名 · 以下 ${DATA.filter(x => x.rank_band === "legacy").length} 个模型只有旧版考卷或榜单数据不足（&lt;3 项现役考卷），口径不同，仅按推算分垫底排列，请勿与上方直接比名次</td>`;
      frag.appendChild(sep);
    }
    frag.appendChild(tr);
  });
  tb.appendChild(frag);
}

/* ---------------- 厂商榜 ---------------- */
function renderVendors() {
  const g = {};
  DATA.forEach(m => (g[m.vendor] = g[m.vendor] || []).push(m));
  const order = { S: 0, A: 1, B: 2, C: 3, D: 4 };
  const vendors = Object.entries(g).map(([v, ms]) => {
    ms.sort((a, b) => (order[a.tier] - order[b.tier]) || ((b.composite ?? -1) - (a.composite ?? -1)));
    return { v, ms, top: ms.reduce((s, m) => Math.max(s, m.composite ?? 0), 0), n: ms.length };
  }).sort((a, b) => b.top - a.top || b.n - a.n);
  const shown = S.vendorAll ? vendors : vendors.filter(x => x.n >= 3).slice(0, 24);
  const grid = $("#vgrid"); grid.innerHTML = "";
  shown.forEach(({ v, ms, n }) => {
    const card = el("div", "vcard");
    card.innerHTML = `<h3>${esc(v)} <small>${MR.t(`${n} 个模型 · 最高 ${num(ms[0]?.composite ?? 0, 1)}`, `${n} models · top ${num(ms[0]?.composite ?? 0, 1)}`)}</small></h3>`;
    ms.slice(0, S.vendorAll ? 99 : 7).forEach(m => {
      const row = el("div", "vrow");
      row.innerHTML = `<span class="dim">${m.rank_in_vendor || "·"}</span>
        <span class="vn">${esc(m.name)} ${m.open_weights ? '<span class="ow">OPEN</span>' : ""}</span>
        <span class="vm">${fpar(m)} · ${fctx(m.ctx)}</span>
        <span>${tierBadge(m.tier)} <span class="score">${m.composite == null ? "—" : num(m.composite, 1)}</span></span>`;
      row.onclick = () => openDetail(m);
      card.appendChild(row);
    });
    if (n > 7 && !S.vendorAll) {
      const more = el("div", "tagline", MR.t(`+${n - 7} 个 —— 切到「全局总榜」按厂商筛`, `+${n - 7} more — switch to Overall leaderboard to filter by vendor`));
      card.appendChild(more);
    }
    grid.appendChild(card);
  });
}

/* ---------------- OpenCode Go ---------------- */
function renderGo() {
  const g = GO.go || [];
  const quotas = g.map(x => x.quota?.go || 0).filter(Boolean);
  const tot = quotas.reduce((a, b) => a + b, 0);
  const maxq = Math.max(...quotas, 0);
  const stats = $("#gostats");
  stats.innerHTML = `
    <div class="kpi"><div class="lab">GO 目录模型</div><div class="val">${g.length}</div><div class="sub">${MR.t(`其中 ${g.filter(x => x.type === "chat").length} 个 chat / ${g.filter(x => x.type !== "chat").length} 个其它类型`, `${g.filter(x => x.type === "chat").length} chat / ${g.filter(x => x.type !== "chat").length} other types`)}</div></div>
    <div class="kpi"><div class="lab">最大单模型月额度 (Go)</div><div class="val">$${maxq}</div><div class="sub">${esc(g.find(x => (x.quota?.go || 0) === maxq)?.name || "")}</div></div>
    <div class="kpi"><div class="lab">全部模型额度相加</div><div class="val">$${tot}</div><div class="sub">仅作规模参考 · 额度互相独立不可挪用</div></div>
    <div class="kpi"><div class="lab">套餐</div><div class="val">Go $10 / Plus $40</div><div class="sub">Teams $20/人 · 5h=20% 周=50% 月=100%</div></div>
    <div class="kpi"><div class="lab">数据更新</div><div class="val">${esc((META.generated_at || "").slice(5, 16).replace("T", " "))}</div><div class="sub">GET /inference/go/v1/models 实时</div></div>`;
  const tb = $("#gorows"); tb.innerHTML = "";
  g.slice().sort((a, b) => (b.quota?.go || 0) - (a.quota?.go || 0)).forEach((x, i) => {
    const m = byId[x.id] || byId[(x.canonical || "")];
    const perM = (x.price_in && x.quota?.go) ? (x.quota.go / x.price_in) : null;
    const tr = el("tr");
    tr.innerHTML = `<td class="rk">${i + 1}</td>
      <td><span class="mname">${esc(x.name)}</span> <span class="dim">${esc(x.id)}</span></td>
      <td class="hide-s dim">${esc(x.type || "chat")}</td>
      <td><span class="qbar"><b>$${x.quota?.go ?? "—"}</b><span class="dim">/ $${x.quota?.["go-plus"] ?? "—"} / $${x.quota?.["go-teams"] ?? "—"}</span></span></td>
      <td class="num"><span class="dim">入</span><b>${fp(x.price_in)}</b> <span class="dim">/ 出</span><b>${fp(x.price_out)}</b>${x.peak ? ' <span class="warn" title="工作日高峰（北京 09-12 / 14-18）单价 ×2">⚡</span>' : ""}</td>
      <td class="num dim" title="按该模型 Go 档月额度 ÷ 输入价估算">${perM ? (perM >= 1000 ? num(perM / 1000, 1) + "B" : num(perM, 1) + "M") + " tok" : "—"}</td>
      <td class="hide-s num dim">${fctx(x.ctx)}</td>
      <td class="hide-s dim">${x.training ? '<span class="warn">训练</span>' : "不训练"} · ${x.zdr ? "ZDR" : '<span class="warn">留存</span>'}</td>
      <td>${m && m.composite != null ? `<span class="score">${num(m.composite, 1)}</span> ${tierBadge(m.tier)}` : '<span class="dim">—</span>'}</td>`;
    if (m) tr.onclick = () => openDetail(m);
    tb.appendChild(tr);
  });
}


/* ---------------- 成本 / 对比 ---------------- */
function fmtII(m) {
  if (m.ii_source === "measured") return num(m.aa.ii, 1);
  if (m.ii_est) return `≈${num(m.ii_est.value, 1)}`;
  return "—";
}
function costSection(m) {
  const c = m.cost;
  if (!c || !Object.keys(c.providers || {}).length) return "";
  const off = c.providers.official;
  const rows = Object.entries(c.providers).map(([k, p]) => {
    let tag = "";
    if (k !== "official" && p.vs_official_pct != null) {
      tag = p.vs_official_pct === 0
        ? `<span class="dim">与官方持平</span>`
        : p.vs_official_pct < 0
          ? `<span class="go-tag">低于官方 ${Math.abs(p.vs_official_pct)}%</span>`
          : `<span class="dim">比官方贵 ${p.vs_official_pct}%</span>`;
    }
    return `<tr><td>${esc(p.label)}${k === "official" ? ' <span class="dim">· 基准</span>' : ""}</td>
      <td class="num">${fp(p.in)}</td><td class="num">${fp(p.out)}</td><td>${tag}</td></tr>`;
  }).join("");
  const cheaper = (c.cheaper || []).map(k => c.providers[k]);
  const go = c.go ? `<div class="note">
      <b>${MR.t("OpenCode Go 订阅内", "Included in OpenCode Go")}</b> · 月额度 $${c.go.quota_go}（Plus $${c.go.quota_plus} / Teams $${c.go.quota_teams}）·
      按目录价 $${fp(c.go.price_in)}/$${fp(c.go.price_out)} 计，$ ${c.go.quota_go} 约合 <b>${c.go.cap_in_m_tokens ?? "—"}M 输入 token</b>
      <span class="dim">（各模型额度独立、不可挪用；5h=20% / 周=50% / 月=100%）</span></div>` : "";
  return `<div class="sect"><h4>价格（$/百万 token，官方价为主）</h4>
    <table><thead><tr><th>渠道</th><th>输入</th><th>输出</th><th>对比官方</th></tr></thead><tbody>${rows}</tbody></table>
    ${cheaper.length ? `<div class="note">比官方便宜：${cheaper.map(p => `${esc(p.label)} $${fp(p.in)}/$${fp(p.out)}`).join(" · ")}</div>`
                      : `<div class="note dim">没有比官方更低的公开渠道价。</div>`}
    <div class="note dim">OpenRouter 展示的是聚合最低报价（可能含限时促销或特定托管商），只作参考；下单前以渠道页面实价为准。</div>
    ${go}</div>`;
}
function cheapestTxt(m) {
  const c = m.cost || {};
  const k = c.cheapest;
  if (!k || !c.providers?.[k]) return '<span class="dim">官方最低</span>';
  const p = c.providers[k];
  return `${esc(p.label)} $${fp(p.in)}/$${fp(p.out)} <span class="dim">(${p.vs_official_pct}%)</span>`;
}

function compareSection(m) {
  const opts = DATA.filter(x => x.id !== m.id && x.composite != null)
    .map(x => `<option value="${esc(x.id)}">#${x.rank_global || "·"} ${esc(x.name)} · ${esc(x.vendor)}</option>`).join("");
  return `<div class="sect"><h4>模型对比</h4>
    <div class="tools" style="margin-bottom:10px">
      <select id="cmpSel"><option value="">选择要对比的模型…</option>${opts}</select>
      <span class="hint">差值 = 对比模型 − 当前模型；<span class="warn">≈</span>=推算值</span>
    </div>
    <div id="cmpBody"><div class="hint">选一个模型，逐项比综合分、六维、每个 benchmark、价格与任务成本。</div></div></div>`;
}
async function renderCompare(a, bId) {
  const box = document.querySelector("#cmpBody");
  if (!bId) { box.innerHTML = '<div class="hint">——</div>'; return; }
  box.innerHTML = '<div class="hint">载入对比模型…</div>';
  const b = await loadDetail(bId);
  if (!b) { box.innerHTML = '<div class="hint">对比模型详情加载失败。</div>'; return; }
  const dlt = (x, y) => (x == null || y == null) ? "—" : (y - x >= 0 ? "+" : "") + num(y - x, 2);
  const rows = [];
  const push = (label, va, vb, dv) => rows.push(`<tr><td class="dim">${label}</td><td class="num">${va}</td><td class="num">${vb}</td><td class="num ${dv && dv[0] === "+" ? "score" : ""}">${dv || "—"}</td>`);
  push("综合分", num(a.composite, 1), num(b.composite, 1), dlt(a.composite, b.composite));
  push(MR.t("等级 / 定位", "Tier / position"), `${a.tier} ${MR.pos(a.position)}`, `${b.tier} ${MR.pos(b.position)}`, "");
  push("智力指数", fmtII(a), fmtII(b), dlt(a.aa?.ii ?? a.ii_est?.value, b.aa?.ii ?? b.ii_est?.value));
  push("参数（总）", a.params?.total_b ? num(a.params.total_b, 0) + "B" : "—", b.params?.total_b ? num(b.params.total_b, 0) + "B" : "—", "");
  push("上下文", fctx(a.ctx), fctx(b.ctx), "");
  push("出字速度 tok/s", a.speed?.tps ? Math.round(a.speed.tps) : "—", b.speed?.tps ? Math.round(b.speed.tps) : "—", "");
  push("官方价 入·出 $/M", `${fp(a.price?.in)}·${fp(a.price?.out)}`, `${fp(b.price?.in)}·${fp(b.price?.out)}`, "");
  push("最低渠道价", cheapestTxt(a), cheapestTxt(b), "");
  push("Go 月额度 $", a.cost?.go?.quota_go ?? "—", b.cost?.go?.quota_go ?? "—", "");
  const dimRowStart = rows.length;
  DIMS_ORDER.forEach(d => {
    const va = (a.scores?.dims || {})[d], vb = (b.scores?.dims || {})[d];
    push(DIMS_LABEL[d], va == null ? "—" : num(va, 0), vb == null ? "—" : num(vb, 0), dlt(va, vb));
  });
  const keys = [...new Set([...Object.keys(a.aa?.scores || {}), ...Object.keys(b.aa?.scores || {})])].sort();
  const benchRows = keys.map(k => {
    const va = a.aa?.scores?.[k], vb = b.aa?.scores?.[k];
    const f = v => v == null ? '<span class="dim">—</span>' : (v <= 1 ? (v * 100).toFixed(1) + "%" : num(v, 2));
    const dv = (va != null && vb != null) ? ((vb - va) * (va <= 1 ? 100 : 1)).toFixed(1) : "";
    return `<tr><td class="dim">${esc(k)}</td><td class="num">${f(va)}</td><td class="num">${f(vb)}</td><td class="num">${dv ? (dv > 0 ? "+" : "") + dv + (va <= 1 ? "pp" : "") : "—"}</td></tr>`;
  }).join("");
  box.innerHTML = `<table><thead><tr><th>指标</th><th>${esc(a.name)}</th><th>${esc(b.name)}</th><th>Δ</th></tr></thead>
    <tbody>${rows.join("")}</tbody></table>
    ${keys.length ? `<h4 style="margin:14px 0 8px;font-size:11px;letter-spacing:1.5px;color:var(--cyan)">原始 benchmark（pp = 百分点）</h4>
    <table><thead><tr><th>benchmark</th><th>${esc(a.name)}</th><th>${esc(b.name)}</th><th>Δ</th></tr></thead><tbody>${benchRows}</tbody></table>` : ""}`;
}

/* ---------------- 详情 ---------------- */
function bloggerSection(m) {
  const cs = m.creators || [];
  if (!cs.length) return "";
  const li = cs.map(c => `<li><a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.title)}</a>
    <span class="dim"> — ${esc(c.creator)} · ${esc(c.platform)} · ${esc(c.date || "")}${c.match === "family" ? " · 家族级" : ""}</span></li>`).join("");
  return `<div class="sect"><h4>博主实测 / 使用体验（自动跟踪，区别于榜单的主观参考）</h4>
    <ul class="disc">${li}</ul>
    <div class="note">来源：跟着固定名单的博主抓文章/视频；「家族级」表示标题只提到模型家族（如 GPT-6.2），没有点名具体档位。</div></div>`;
}

function renderFeed() {
  const box = $("#feedrows");
  if (!box) return;
  const items = FEED.filter(x => x.model_id || /(模型|实测|gpt|claude|gemini|deepseek|qwen|kimi|glm|llm|agent|codex|sora|o[0-9])/i.test(x.title)).slice(0, 24);
  if (!items.length) { box.innerHTML = `<tr><td colspan="4" class="empty">还没有抓到博主内容。</td></tr>`; return; }
  box.innerHTML = "";
  items.forEach(it => {
    const tr = el("tr");
    const m = it.model_id ? byId[it.model_id] : null;
    tr.innerHTML = `<td class="dim">${esc(it.date || "")}</td>
      <td>${esc(it.creator)} <span class="dim">· ${esc(it.platform)}</span></td>
      <td><a href="${esc(it.url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${esc(it.title)}</a></td>
      <td class="dim">${m ? esc(m.name) : "—"}</td>`;
    box.appendChild(tr);
  });
}

const DETAIL = new Map();
async function loadDetail(id) {
  if (DETAIL.has(id)) return DETAIL.get(id);
  const f = id.replace(/[^A-Za-z0-9._-]+/g, "_") + ".json";
  try {
    const r = await fetch("data/detail/" + f, { cache: "default" });
    if (!r.ok) return null;
    const d = await r.json();
    DETAIL.set(id, d);
    return d;
  } catch (e) { return null; }
}

async function openDetail(listItem) {
  window.__mrDetail = listItem;
  $("#mask").classList.add("on"); $("#modal").classList.add("on"); document.body.classList.add("lock");
  $("#mtitle").textContent = listItem.name;
  $("#msub").textContent = "载入中…";
  $("#mbody").innerHTML = '<div class="hint">正在加载模型详情…</div>';
  const full = await loadDetail(listItem.id);
  if (!full) { $("#mbody").innerHTML = '<div class="hint">详情加载失败，刷新重试。</div>'; return; }
  $("#mbody").innerHTML = detailHtml(full);
  const cmpSel = $("#cmpSel");
  if (cmpSel) cmpSel.onchange = e => renderCompare(full, e.target.value);
  $("#modal").scrollTop = 0;
  return full;
}

function detailHtml(m) {
  $("#mtitle").textContent = m.name;
  $("#msub").innerHTML = `${esc(m.vendor)} · ${tierBadge(m.tier)} ${esc(MR.pos(m.position))}${m.size_class ? " · " + MR.size(m.size_class) + " " + MR.t("模型", "model") : ""} · ${m.open_weights ? "开源权重" : "闭源"}${m.reasoning ? " · 推理模型" : ""}`;
  const dims = (m.scores || {}).dims || {};
  const raw = (m.aa || {}).scores || {};
  const variants = m.variants || [];
  const heat = m.heat || {};
  const cur = CURATED[m.id] || [];
  const go = m.opencode || {};

  const dimBars = DIMS_ORDER.map(d => dims[d] == null
    ? `<div class="dbar"><span class="l dim">${DIMS_LABEL[d]}</span><span class="bar dimbar"></span><span class="v dim">—</span></div>`
    : `<div class="dbar"><span class="l">${DIMS_LABEL[d]}</span>
      <span class="bar"><i style="width:${dims[d]}%"></i></span><span class="v">${num(dims[d], 0)}</span></div>`).join("");

  const varRows = variants.length > 1 ? `<div class="sect"><h4>思考档 / 变体（AA 实测）</h4>
    <table><thead><tr><th>档位</th><th>智力指数</th><th>出字/s</th><th>首字延迟</th><th>$/M 入·出</th></tr></thead><tbody>
    ${variants.map(v => `<tr><td>${esc((v.label || "").split(",")[0])}</td><td class="num">${v.ii == null ? "—" : num(v.ii, 1)}</td>
      <td class="num dim">${v.tps ? Math.round(v.tps) : "—"}</td><td class="num dim">${v.ttft ? v.ttft.toFixed(2) + "s" : "—"}</td>
      <td class="num dim">${fp(v.price_in)}·${fp(v.price_out)}</td></tr>`).join("")}
    </tbody></table></div>` : "";

  const benchKeys = Object.keys(raw).filter(k => typeof raw[k] === "number").sort();
  const benchRows = benchKeys.map(k => `<tr><td class="dim">${esc(k)}</td><td class="num">${raw[k] <= 1 ? (raw[k] * 100).toFixed(1) + "%" : num(raw[k], 2)}</td></tr>`).join("");

  const hn = (heat.top || []).map(t => `<li><a href="${esc(t.url || t.hn)}" target="_blank" rel="noopener">${esc(t.title)}</a>
      <div class="meta">${esc(t.date || "")} · ${(t.points || 0).toLocaleString()} points · ${(t.comments || 0).toLocaleString()} comments · <a href="${esc(t.hn)}" target="_blank" rel="noopener">${MR.t("HN 讨论", "HN thread")}</a></div></li>`).join("")
    || '<li class="dim">近 180 天没抓到相关讨论（冷门或名字差异）</li>';

  const curList = cur.map(a => `<li><a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a>
      <div class="meta">${esc(a.source || "")}${a.date ? " · " + esc(a.date) : ""}${a.take ? " · " + esc(a.take) : ""}</div></li>`).join("")
    || '<li class="dim">本周人工/评测更新任务尚未覆盖此模型，或暂无值得收录的长文。</li>';

  return `
    <div class="grid2">
      <div>
        <div class="sect" style="margin-top:0"><h4>关键参数</h4>
          <div class="kv">
            <span class="k">综合分</span><span class="v"><span class="score">${m.composite == null ? "—" : num(m.composite, 1)}</span> ${m.basis === "dims-only" ? '<span class="warn">◌ AA 未收录智力指数 · 不参与总榜排名</span>' : ""}</span>
            <span class="k">全局排名</span><span class="v">${pctext(m.rank_global)}</span>
            <span class="k">厂商内排名</span><span class="v">${pctext(m.rank_in_vendor)} / ${DATA.filter(x => x.vendor === m.vendor).length}</span>
            <span class="k">AA 智力指数</span><span class="v">${m.ii_source === "measured" ? num(m.aa.ii, 1) : (m.ii_est ? `<span class="warn">≈ ${num(m.ii_est.value, 1)}</span> <span class="dim">推算 · ${m.ii_est.n_bench} 个 benchmark · 同类误差 ±${num(m.ii_est.mae, 1)}</span>` : '<span class="dim">未收录且无法推算</span>')}${(m.scores || {}).ii_norm != null ? ` <span class="dim">(归一 ${num(m.scores.ii_norm, 0)})</span>` : ""}</span>
            <span class="k">发布时间</span><span class="v">${m.released ? `${m.released} <span class="dim">(${m.released_src === "huggingface" ? "HuggingFace 模型卡" : "OpenRouter"})</span>` : (m.released_est ? `<span class="warn">${m.released_est}（按同代际估算月份）</span>` : '<span class="dim">未收录</span>')}</span>
            <span class="k">参数（总）</span><span class="v">${m.params?.total_b ? num(m.params.total_b, 0) + "B" : "未披露"}${m.params?.total_b ? ` <span class="dim">${SRC_LABEL[m.params.source] || ""}</span>` : ""}</span>
            <span class="k">激活参数</span><span class="v">${m.params?.active_b ? num(m.params.active_b, 0) + "B" : '<span class="dim">—</span>'}</span>
            <span class="k">上下文</span><span class="v">${fctx(m.ctx)}</span>
            <span class="k">出字速度</span><span class="v">${m.speed?.tps ? Math.round(m.speed.tps) + " tok/s" : "—"}</span>
            <span class="k">TTFT（含思考）</span><span class="v">${m.speed?.ttft ? m.speed.ttft.toFixed(2) + "s" : "—"}</span>
            <span class="k">价格 $/M</span><span class="v">${fp(m.price?.in)} 入 · ${fp(m.price?.out)} 出 · 缓存 ${fp(m.price?.cache)}</span>
            <span class="k">讨论热度</span><span class="v">${heat.points || 0} pts / ${heat.stories || 0} 帖</span>
            <span class="k">OP 订阅</span><span class="v">${go.go ? `<span class="go-tag">GO</span> ${MR.t("月额度", "monthly quota")} $${go.go_quota?.go} · ${go.go_training ? MR.t("训练", "trained") : MR.t("不训练", "not trained")}/${go.go_zdr ? "ZDR" : MR.t("留存", "retained")}` : (go.zen ? "仅 Zen 按量" : '<span class="dim">不在 OpenCode 目录</span>')}</span>
          </div>
          <div class="tagline" style="margin-top:10px">
            ${m.links?.aa ? `<a href="${esc(m.links.aa)}" target="_blank" rel="noopener">↗ Artificial Analysis</a>` : ""}
            ${m.links?.openrouter ? ` · <a href="${esc(m.links.openrouter)}" target="_blank" rel="noopener">↗ OpenRouter</a>` : ""}
          </div>
          ${m.desc ? `<div class="tagline">${esc(m.desc.slice(0, 300))}…</div>` : ""}
        </div>
      </div>
      <div>
        <div class="sect" style="margin-top:0"><h4>维度分（全站归一 0-100）</h4>${dimBars}
          <div class="note">综合分权重：AA 智力 ${WEIGHTS.ii * 100}% · 编码 ${WEIGHTS.code * 100}% · 推理 ${WEIGHTS.reason * 100}% · Agent ${WEIGHTS.agent * 100}% · 长上下文 ${WEIGHTS.longctx * 100}% · 指令 ${WEIGHTS.instruct * 100}%（知识/多模态仅展示，不计权）</div>
        </div>
      </div>
    </div>
    ${costSection(m)}
    ${compareSection(m)}
    ${varRows}
    <div class="sect"><h4>民间讨论（Hacker News · 近 180 天）</h4><ul class="disc">${hn}</ul></div>
    ${bloggerSection(m)}
    <div class="sect"><h4>精选评测 / 长文（人工+AI 精选）</h4><ul class="disc">${curList}</ul></div>
    ${benchKeys.length ? `<div class="sect"><h4>原始 benchmark 分（Artificial Analysis 实测）</h4>
      <table><thead><tr><th>benchmark</th><th>分数</th></tr></thead><tbody>${benchRows}</tbody></table></div>` : ""}
  `;
}
function closeDetail() { window.__mrDetail = null; $("#mask").classList.remove("on"); $("#modal").classList.remove("on"); document.body.classList.remove("lock"); }

/* ---------------- 新模型跟踪 ---------------- */
let REG = { models: [], counts: {} };
function renderNew() {
  const tb = $("#newrows");
  const list = REG.models || [];
  renderFeed();
  const cr = (META.creators || []);
  const cbox = $("#creators");
  if (cbox) cbox.innerHTML = cr.length
    ? "跟着的博主：" + cr.map(c => `<a href="${esc((c.platforms || [])[0]?.url || "#")}" target="_blank" rel="noopener">${esc(c.name)}</a> <span class="dim">(${esc((c.tags || []).join("·"))})</span>`).join(" · ")
    : "";
  $("#newmeta").textContent = MR.t(`登记 ${REG.counts?.total || 0} 个模型 · 近 ${REG.new_days || 14} 天新增 ${REG.counts?.new || 0} 个`, `Tracked ${REG.counts?.total || 0} models · ${REG.counts?.new || 0} new in the last ${REG.new_days || 14} days`);
  if (!list.length) {
    tb.innerHTML = `<tr><td colspan="7" class="empty">基线已建立（${esc((REG.generated_at || "").slice(0, 10))}）——今天没有新模型。<br>
      从下一个交易日开始，新出现的模型会自动进入这里，并在拿到第一项 benchmark 后直接上榜。</td></tr>`;
    return;
  }
  tb.innerHTML = "";
  list.forEach(v => {
    const m = byId[v.id];
    const st = v.status === "signal" ? `<span class="badge b-A" title="博主已经在聊，榜单还没收录">博主提及</span>`
      : v.status === "partial" ? `<span class="badge b-B">评测中</span>`
      : v.status === "pending" ? `<span class="badge b-D">仅目录</span>`
      : `<span class="badge b-S">已上榜</span>`;
    const tr = el("tr");
    tr.innerHTML = `<td>${st}</td>
      <td><span class="mname">${esc(v.name)}</span>${(v.days <= 3 && !v.baseline) ? ' <span class="new-tag">NEW</span>' : ""}</td>
      <td class="vend hide-s">${esc(v.vendor || "")}</td>
      <td class="hide-s num dim">${m ? relCell(m) : (v.release ? esc(v.release) : '<span class="dim">—</span>')}</td>
      <td class="num dim">${esc(v.first_seen || "")} <span class="dim">(${v.days}天)</span></td>
      <td class="hide-s num dim">${v.benchmarks || 0} 项</td>
      <td>${v.status === "signal" && v.url
          ? `<a href="${esc(v.url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${esc((v.title || "来源").slice(0, 26))}…</a>`
          : `${v.composite != null ? `<span class="score">${num(v.composite, 1)}</span>` : '<span class="dim">—</span>'}
        ${v.rank ? `<span class="dim">· #${v.rank}</span>` : '<span class="warn">· 暂无排名</span>'}`}</td>
      <td class="hide-s dim">${v.source || (v.in_opencode ? "OpenCode " + v.in_opencode : m ? "AA" : "目录")}</td>`;
    if (m) tr.onclick = () => openDetail(m);
    tb.appendChild(tr);
  });
}

/* ---------------- 方法论表 ---------------- */
function renderMethod() {
  const src = META.sources || {};
  const rows = {
    artificial_analysis: ["Artificial Analysis", "智力指数、各 benchmark 原始分、出字速度、首字延迟、价格、规模档"],
    opencode_go: ["OpenCode Go 目录", "订阅内模型清单、各档月额度、单价、训练/ZDR 标记"],
    opencode_zen: ["OpenCode Zen 目录", "公开模型目录与按量价格（含免费档）"],
    openrouter: ["OpenRouter", "模型简介（挖参数量/激活参数）、上下文、型号归并"],
    hacker_news: ["Hacker News (Algolia)", "近 180 天讨论热度（帖数 / 点赞 / 评论）"],
  };
  $("#srctable").innerHTML = Object.entries(rows).map(([k, v]) => {
    const s = src[k] || {};
    return `<tr><td>${v[0]}</td><td>${v[1]}${s.models ? MR.t(` <span class="dim">(${s.models} 条)</span>`, ` <span class="dim">(${s.models} entries)</span>`) : ""}</td>
      <td><a href="${esc(s.url || "#")}" target="_blank" rel="noopener">↗ ${esc((s.url || "").replace(/^https?:\/\//, "").slice(0, 34))}</a></td></tr>`;
  }).join("");
  $("#weightlist").innerHTML = Object.entries(WEIGHTS).filter(([, w]) => w > 0).map(([k, w]) =>
    `<li>${k === "ii" ? "AA 智力指数（综合多项公开评测的聚合）" : DIMS_LABEL[k]} —— 权重 <code>${(w * 100).toFixed(0)}%</code></li>`).join("");
  $("#croninfo").innerHTML = "每日 10:05 由服务器上的纯脚本任务全量重抓并重建本页（不消耗模型额度）；每周一次人工 + AI 的评测更新任务补「精选评测 / 民间口碑 / 参数量估算」。两处任务都跑在同一台服务器上，写入即生效。";
  const c = META.counts || {};
  $("#foot-l").innerHTML = MR.t(`<span class="led"></span>generated ${esc((META.generated_at || "").replace("T", " "))} · ${c.models || 0} 模型 / ${c.ranked || 0} 有分 / ${c.vendors || 0} 厂商 · Go ${c.go_catalog || 0} 条`, `<span class="led"></span>generated ${esc((META.generated_at || "").replace("T", " "))} · ${c.models || 0} models / ${c.ranked || 0} ranked / ${c.vendors || 0} vendors · Go ${c.go_catalog || 0} entries`);
  $("#foot-r").innerHTML = `数据源：Artificial Analysis · OpenCode · OpenRouter · Hacker News`;
}

/* ---------------- 启动 ---------------- */
const LAZY = { go: false, new: false, opinion: false };
let OPINION = { models: [] };
async function loadGo() {
  if (LAZY.go) return;
  const go = await fetch("data/opencode.json", { cache: "default" }).then(r => r.ok ? r.json() : null).catch(() => null);
  GO = go || { go: [], zen: [] };
  LAZY.go = true;
}
async function loadNewTab() {
  if (LAZY.new) return;
  const [reg, feed] = await Promise.all([
    fetch("data/registry.json", { cache: "default" }).then(r => r.ok ? r.json() : null).catch(() => null),
    fetch("data/creator_feed.json", { cache: "default" }).then(r => r.ok ? r.json() : null).catch(() => null)
  ]);
  REG = reg || { models: [], counts: {} };
  FEED = (feed && feed.items) || [];
  LAZY.new = true;
}

async function loadOpinion() {
  if (LAZY.opinion) return;
  const op = await fetch("data/opinion.json", { cache: "default" }).then(r => r.ok ? r.json() : null).catch(() => null);
  OPINION = op || { models: [] };
  LAZY.opinion = true;
}

/* ---------------- 05 口碑榜 ---------------- */
const OPTASK = { code: "写代码", agent: "Agent/工具", writing: "写作", longform: "长文", chat: "闲聊", cheap: "便宜", vision: "多模态", math: "数学", local: "本地", other: "杂项" };
const OPTASK_EN = { code: "Coding", agent: "Agent/Tools", writing: "Writing", longform: "Long-form", chat: "Chitchat", cheap: "Cheap", vision: "Multimodal", math: "Math", local: "Local", other: "Other" };
const taskLabel = t => MR.lang === "en" ? (OPTASK_EN[t] || t) : (OPTASK[t] || t);
function renderOpinion() {
  const onlyMature = $("#opMature").classList.contains("on");
  const byContra = $("#opContra").classList.contains("on");
  let rows = (OPINION.models || []).filter(r => r.score != null && !String(r.model_id).startsWith("raw:"));
  if (onlyMature) rows = rows.filter(r => r.n >= 8);
  rows.sort((a, b) => byContra ? b.controversy - a.controversy : b.score - a.score);
  const tb = $("#oprows");
  tb.innerHTML = "";
  rows.forEach((r, i) => {
    const mature = r.n >= 8;
    const tasks = Object.entries(r.tasks || {}).sort((a, b) => b[1].n - a[1].n).slice(0, 3)
      .map(([t, c]) => `${taskLabel(t)} <span class="dim">${num(c.score, 0)}</span>`).join(" · ");
    const qs = r.quotes || [];
    const best = qs.filter(q => q.stance > 0)[0], worst = qs.filter(q => q.stance < 0)[0];
    const brief = [best ? `<span style="color:var(--good,#3fb950)">“${esc(best.text.slice(0, 26))}”</span>` : "",
                   worst ? `<span style="color:var(--bad,#f85149)">“${esc(worst.text.slice(0, 26))}”</span>` : ""].join("<br>");
    const tr = el("tr");
    tr.innerHTML = `<td class="dim">${i + 1}</td>
      <td><b>${esc(r.name)}</b></td>
      <td><span class="score">${num(r.score, 1)}</span>${mature ? "" : ' <span class="warn" title="有效样本不足">⚠</span>'}</td>
      <td class="dim">${r.n}</td>
      <td>${r.controversy >= 0.5 ? `<span class="low-tag">${num(r.controversy, 2)}</span>` : `<span class="dim">${num(r.controversy, 2)}</span>`}</td>
      <td class="hide-s dim">${tasks || "—"}</td>
      <td class="hide-s" style="font-size:12px">${brief || '<span class="dim">—</span>'}</td>`;
    tr.style.cursor = "pointer";
    tr.onclick = () => {
      const nx = tr.nextElementSibling;
      if (nx && nx.classList.contains("evrow")) { nx.remove(); return; }
      const ev = el("tr", "evrow");
      ev.innerHTML = `<td colspan="7" style="background:rgba(255,255,255,.03);font-size:12.5px;line-height:1.7">
        ${qs.map(q => `<div>${q.stance > 0 ? "👍" : "👎"} <span class="dim">[${esc(q.platform)}${q.at ? " " + esc(q.at) : ""}]</span>
          ${q.url ? `<a href="${esc(q.url)}" target="_blank" rel="noopener">${esc(q.text)}</a>` : esc(q.text)}
          </div>`).join("") || `<div class="dim">${MR.t("暂无原句证据", "No source quotes yet")}</div>`}
        <div class="dim" style="margin-top:6px">${MR.t("任务明细：", "Task detail: ")}${Object.entries(r.tasks || {}).map(([t, c]) =>
          `${taskLabel(t)} ${num(c.score, 1)} (n=${c.n}, ${MR.t("争议", "controversy")} ${num(c.controversy, 2)})`).join(" ｜ ")}</div>
      </td>`;
      tr.after(ev);
    };
    tb.appendChild(tr);
  });
  $("#opmeta").textContent = MR.t(`样本 ${OPINION.posts_used || 0} 条帖子 · 生成于 ${(OPINION.generated_at || "").replace("T", " ")}`, `Posts: ${OPINION.posts_used || 0} · generated ${(OPINION.generated_at || "").replace("T", " ")}`);
}

async function boot() {
  const j = u => fetch(u, { cache: "default" }).then(r => {
    if (r.status === 403) throw new Error("blocked");
    return r.ok ? r.json() : null;
  }).catch(e => { if (e && e.message === "blocked") throw e; return null; });
  let lst, meta, cur;
  try {
    [lst, meta, cur] = await Promise.all([
      j("data/list.json"), j("data/meta.json"), j("data/curated.json")
    ]);
  } catch (e) {
    // 被反爬策略拦下（缺 Sec-Fetch 头的旧浏览器/脚本）：给一句人话，别留白屏
    document.body.insertAdjacentHTML("afterbegin",
      '<div style="padding:14px 18px;background:#3a1d1d;color:#ffb4b4;font-size:14px">' +
      '数据接口拒绝了本次请求（403）。请用新版 Chrome / Edge / Safari 打开，或关闭广告拦截插件后重试。</div>');
    return;
  }
  DATA = (lst && lst.models) || [];
  META = meta || {};
  CURATED = (cur && cur.models) || {};
  DATA.forEach(m => byId[m.id] = m);

  const c = META.counts || {};
  $("#stats").innerHTML = `
    <span><span class="k">模型</span> <b>${c.models || 0}</b> <span class="k">上榜</span> <b>${c.ranked || 0}</b> <span class="k">有维度分</span> <b>${c.scored || 0}</b></span>
    <span><span class="k">厂商</span> <b>${c.vendors || 0}</b></span>
    <span><span class="k">GO 目录</span> <b>${c.go_catalog || 0}</b></span>
    <span><span class="k">本地时间</span> <b>${esc((META.generated_at || "").replace("T", " ").slice(0, 16))}</b></span>`;

  const vs = [...new Set(DATA.map(m => m.vendor))].sort((a, b) => a.localeCompare(b));
  $("#vendor").innerHTML = '<option value="">全部厂商</option>' + vs.map(v => `<option>${esc(v)}</option>`).join("");

  $("#q").oninput = e => { S.q = e.target.value; renderRows(); };
  $("#vendor").onchange = e => { S.vendor = e.target.value; renderRows(); };
  $("#sort").onchange = e => { S.sort = e.target.value; renderRows(); };
  $("#owOnly").onclick = e => { S.ow = !S.ow; e.target.classList.toggle("on", S.ow); renderRows(); };
  $("#goOnly").onclick = e => { S.go = !S.go; e.target.classList.toggle("on", S.go); renderRows(); };
  $("#curOnly").onclick = e => { S.cur = !S.cur; e.target.classList.toggle("on", S.cur); renderRows(); };
  document.querySelectorAll(".chip[data-tier]").forEach(ch => ch.onclick = () => {
    const t = ch.dataset.tier;
    S.tiers.has(t) ? S.tiers.delete(t) : S.tiers.add(t);
    ch.classList.toggle("on", S.tiers.has(t)); renderRows();
  });
  $("#vendorAll").onclick = e => { S.vendorAll = !S.vendorAll; e.target.textContent = S.vendorAll ? MR.t("只看主要厂商", "Main vendors only") : MR.t("展开全部厂商", "Show all vendors"); renderVendors(); };
  document.querySelectorAll("nav button").forEach(b => b.onclick = () => {
    document.querySelectorAll("nav button").forEach(x => x.classList.remove("on"));
    b.classList.add("on");
    ["overview", "vendors", "go", "new", "opinion", "method"].forEach(t => $("#tab-" + t).style.display = t === b.dataset.tab ? "" : "none");
    S.tab = b.dataset.tab;
    if (S.tab === "vendors") renderVendors();
    if (S.tab === "go") { if (!LAZY.go) loadGo().then(renderGo); else renderGo(); }
    if (S.tab === "new") { if (!LAZY.new) loadNewTab().then(renderNew); else renderNew(); }
    if (S.tab === "opinion") { if (!LAZY.opinion) loadOpinion().then(renderOpinion); else renderOpinion(); }
    if (S.tab === "method") renderMethod();
  });
  $("#opMature").onclick = e => { e.target.classList.toggle("on"); renderOpinion(); };
  $("#opContra").onclick = e => { e.target.classList.toggle("on"); renderOpinion(); };
  $("#mclose").onclick = closeDetail;
  $("#mask").onclick = closeDetail;
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") closeDetail();
    if (e.key === "/" && document.activeElement.tagName !== "INPUT") { e.preventDefault(); $("#q").focus(); }
  });

  renderRows(); renderMethod();
}
boot();
