/* Radar UI: hash routes, no framework. Every number shown is a field of window.RADAR
   (built by ui/build.py from data/); this file only selects, labels and formats. */
(() => {
const D = window.RADAR;
const $app = document.getElementById("app");

/* ---------- labels (English display; see ui/TODO.md for engine-side strings) ---------- */
const SECTIONS = {
  publishing:       {label:"Publishing",       sub:"Young games to sign and scale",            c:"var(--blue)",   tab:"publishing"},
  ma:               {label:"M&A",              sub:"Established studios to buy",               c:"var(--orange)", tab:"ma"},
  social:           {label:"Social",           sub:"Young social apps",                        c:"var(--teal)",   tab:"social"},
  studios_to_watch: {label:"Studios to watch", sub:"Real local traction, not global-ready yet", c:"var(--yellow)", tab:"watch"},
  relationships:    {label:"Relationships",    sub:"A fresh round blocks M&A: build the link", c:"var(--violet)", tab:"watch"},
};
const PICK_FROM = ["publishing", "ma", "social"];   // proposal per slot when ui/picks leaves the id empty
const TAG_LABELS = [
  [/^hit local \((\w{2})\)$/, m => `${flag(m[1])} Local hit`],
  [/^portée de traction : inconnue/, () => "Scope unknown (Play)"],
  [/^source: Google Play$/, () => "Google Play only"],
  [/^international$/, () => "🌍 International"],
];
const VERDICT = {"OK":["Passed",""], "à reformuler":["Rewritten after review","rw"], "ko":["Rejected","ko"], "KO":["Rejected","ko"]};
const OWNER_TYPE = {studio:"Studio", independent:"Independent company", label:"Label of a larger company", individual:"Solo developer"};
const PART_LABEL = {velocity:"Velocity", chart_climb:"Chart climb", category_fit:"Category fit", fit:"Social fit"};
const SRC_NAME = {producthunt:"Product Hunt", hackernews:"Show HN", appstore:"App Store", googleplay:"Google Play (unofficial)",
                  betalist:"BetaList", appstore_top_grossing:"App Store top-grossing"};
const HOT = /fast riser|pre-funding|bootstrapped|Local hit|experienced/;

/* ---------- format helpers ---------- */
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const flag = cc => cc && /^[A-Z]{2}$/.test(cc) ? String.fromCodePoint(...[...cc].map(ch => 0x1F1A5 + ch.charCodeAt(0))) : "";
const n0 = v => Math.round(v).toLocaleString("en-US");
const n1 = v => v >= 100 ? n0(v) : v.toLocaleString("en-US", {maximumFractionDigits:1});
const usd = v => v >= 1e6 ? "$" + (v/1e6).toLocaleString("en-US", {maximumFractionDigits:1}) + "M" : "$" + n0(v);
const paris = iso => new Date(iso).toLocaleString("en-GB", {timeZone:"Europe/Paris", weekday:"short", day:"numeric", month:"short", hour:"2-digit", minute:"2-digit"});
const stripLever = s => String(s || "").replace(/^(Publishing|M&A|Social|Studios to watch|Relationships)\s*:\s*/, "");
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const chart = c => String(c || "").split("-").map((p, i) => i === 0 && p.length === 2 ? p.toUpperCase() : cap(p)).join(" ");
const tagLabel = t => { for (const [re, f] of TAG_LABELS) { const m = t.match(re); if (m) return f(m); } return t; };
const href = (key, it) => `#/item/${key}/${encodeURIComponent(it.id)}`;

/* ---------- local state (shortlist / dismiss) ---------- */
const store = {
  get(k) { try { return new Set(JSON.parse(localStorage.getItem("radar." + k) || "[]")); } catch { return new Set(); } },
  toggle(k, id) { const s = this.get(k); s.has(id) ? s.delete(id) : s.add(id); localStorage.setItem("radar." + k, JSON.stringify([...s])); },
};

/* ---------- data lookups ---------- */
const all = () => Object.entries(D.sections).flatMap(([k, s]) => s.items.map(it => [k, it]));
const find = id => all().find(([, it]) => it.id === id);

function headline(it) {
  const pv = it.play_velocity, lv = it.local_velocity, sc = it.traction_scope;
  if (pv && pv.installs_per_day != null)
    return {big:n0(pv.installs_per_day), u:"installs/day", short:"Google Play", sub:`Google Play · ${n0(pv.real_installs)} installs in ${pv.days_since_release} days`};
  if (lv && sc && sc.scope === "local")
    return {big:n1(lv.ratings_per_day), u:"ratings/day", short:`${flag(lv.country)} ${lv.country}`, sub:`${flag(lv.country)} ${lv.country} App Store · ${lv.basis}`};
  if (it.ratings_per_day != null)
    return {big:n1(it.ratings_per_day), u:"ratings/day", short:"US+GB+FR", sub:`US + GB + FR App Store · ${it.age_days} days since release`};
  return null;
}
function facts(it) {
  const f = [];
  if (it.age_days != null && it.age_days <= 120) f.push(`${it.age_days} d old`);
  if (it.raised_usd) f.push(`${usd(it.raised_usd)} raised`);
  if (it.top_grossing) f.push(`${it.top_grossing} top-grossing`);
  if (it.rank_trend && it.rank_trend.best_gain > 0) f.push(`▲${it.rank_trend.best_gain} ${chart(it.rank_trend.best_chart)}`);
  return f;
}
const icon = (it, cls = "ic") => it.icon_url
  ? `<img class="${cls}" src="${esc(it.icon_url)}" alt="" loading="lazy">`
  : `<div class="${cls} mono">${esc([...it.name][0])}</div>`;
const ring = it => `<div class="ring num" style="--v:${it.section_score}"><b>${it.section_score}</b></div>`;
const tagChips = (it, n) => (it.tags || []).slice(0, n).map(tagLabel).map(x => `<span class="chip ${HOT.test(x) ? "hot" : ""}">${esc(x)}</span>`).join("");
const acts = it => { const sl = store.get("shortlist").has(it.id), ds = store.get("dismissed").has(it.id);
  return `<div class="acts"><button data-act="shortlist" data-id="${esc(it.id)}" class="${sl ? "on" : ""}" title="Shortlist">${sl ? "★" : "☆"}</button><button data-act="dismissed" data-id="${esc(it.id)}" class="${ds ? "off" : ""}" title="${ds ? "Restore" : "Dismiss"}">${ds ? "↺" : "✕"}</button></div>`; };

const topbar = (left, right = `<a class="round" href="#/methodology" title="Methodology">ⓘ</a>`) =>
  `<div class="top">${left}${right}</div>`;
const brand = `<div class="brand"><div class="mark"></div>Radar</div>`;
const back = to => `<a class="round" href="${to}" data-back title="Back">‹</a>`;
const footer = () => `<footer>Last updated: ${esc(paris(D.generated_at))} Paris · Sources: App Store charts (US, GB, FR, KR, TR, VN), Google Play charts (unofficial), Product Hunt, Show HN, BetaList, verified funding rounds.<br>
  Every number comes from a source field; text marked <span class="ai">AI</span> is written by the LLM and checked by an automatic review. <a href="#/methodology">Methodology</a></footer>`;

/* ---------- Digest ---------- */
function pickSlots() {
  const used = new Set();
  return PICK_FROM.map((k, i) => {
    const p = (D.picks || [])[i] || {};
    if (p.id) { const hit = find(p.id); if (hit) { used.add(p.id); return {key:hit[0], it:hit[1], p, chosen:true}; }
                return {missing:p.id, p}; }
    return {key:k, p, chosen:false};
  }).map(s => {
    if (s.missing || s.it) return s;
    const it = (D.sections[s.key]?.items || []).find(x => !used.has(x.id));
    if (it) used.add(it.id);
    return it ? {...s, it} : null;
  }).filter(Boolean);
}
function pickCard({key, it, p, chosen, missing}) {
  if (missing) return `<div class="missing">Pick <b>${esc(missing)}</b> from ui/picks/${esc(D.week)}.md is not in any section today.</div>`;
  const s = SECTIONS[key], h = headline(it);
  const chips = [...facts(it).map(x => `<span class="chip">${esc(x)}</span>`), tagChips(it, 3)].join("");
  const bbn = `<div class="bbn"><div><b>Bull</b>${esc(p.bull || "to write")}</div><div><b>Bear</b>${esc(p.bear || "to write")}</div><div><b>Next step</b>${esc(p.next || "to write")}</div></div>`;
  const take = p.take
    ? `<div class="take written"><div class="k">My take</div><p>${esc(p.take)}</p>${bbn}</div>`
    : `<div class="take"><div class="k">✍︎ My take — not written yet</div><p>${chosen ? "Picked." : "Proposed by the pipeline."} Nothing is published without my own words.</p>${bbn}</div>`;
  return `<article class="pick" data-href="${href(key, it)}" style="--acc:${s.c}">
    <div class="lev"><span>${s.label}</span><span>${esc(it.category)}</span></div>
    <div class="row">${icon(it)}<div class="ttl"><div class="n">${esc(it.name)}</div><div class="o">${esc(it.owner)}</div></div>${ring(it)}</div>
    <div class="stat">${h ? `<div><div class="big num">${h.big}<span class="u">${h.u}</span></div><div class="sub">${esc(h.sub)}</div></div>` : "<div></div>"}<span class="fit num">Fit ${it.voodoo_fit}</span></div>
    <div class="chips">${chips}</div>
    <div class="why"><div class="k">Why it matters for Voodoo <span class="ai">AI summary</span></div><p>${esc(stripLever(it.why_voodoo))}</p></div>
    ${take}
    <div class="foot-row">${acts(it)}<a class="src-btn" href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.data_source)} ↗</a></div>
  </article>`;
}
function tile(key) {
  const s = SECTIONS[key], sec = D.sections[key]; if (!sec) return "";
  const top = sec.items[0], to = s.tab === "watch" ? `#/watch/${key}` : `#/s/${key}`;
  return `<a class="tile" href="${to}" style="--acc:${s.c}"><div class="bar"></div>
    <div class="t"><b>${s.label}</b><div class="s">${s.sub}</div>
      <div class="lead">${top ? `<em class="num">${top.section_score}</em> · ${esc(top.name)}` : "Nothing clears the bar today"}</div></div>
    <div class="stack">${sec.items.slice(0, 3).map(it => icon(it)).join("")}</div>
    <div class="cnt num">${sec.items.length}</div><div class="chev">›</div></a>`;
}
function digest() {
  const T = D.trend, slots = pickSlots();
  const written = slots.filter(s => s.p && s.p.take).length;
  const ok = D.sources.filter(s => s.ok && !s.partial_errors).length;
  const total = all().length;
  return `${topbar(brand)}
  <section class="hero"><div class="eyebrow">${esc(D.week.replace("-W", " · Week "))}</div><h1>Digest</h1>
    <div class="fresh"><span class="dot ${ok < D.sources.length ? "warn" : ""}"></span>Updated ${esc(paris(D.generated_at))} Paris · ${total} on the radar</div></section>
  ${T ? `<div class="read"><div class="h"><b>The week in one read</b><span class="ai">AI summary</span></div><p>${esc(T.text)}</p>
    <details><summary>${esc(T.model)} · ${esc(paris(T.generated_at))} · caveats ›</summary><ul>${T.caveats.map(c => `<li>${esc(c)}</li>`).join("")}</ul></details></div>` : ""}
  <div class="sh"><h2>My 3 picks</h2><span class="pill ${written === 3 ? "done" : "draft"}">${written === 3 ? "Published" : `Draft · ${written}/3 takes`}</span></div>
  ${slots.map(pickCard).join("")}
  <div class="sh"><h2>On the radar today</h2><span class="meta">${total} entries · 5 sections</span></div>
  ${Object.keys(SECTIONS).map(tile).join("")}
  <div class="sh"><h2>Sources</h2><span class="meta">${ok}/${D.sources.length} clean</span></div>
  <div class="srcs">${D.sources.map(s => `<div class="src"><span class="dot ${!s.ok ? "ko" : s.partial_errors ? "warn" : ""}"></span>${esc(SRC_NAME[s.name] || s.name)} <span class="c num">${s.count ?? ""}</span></div>`).join("")}</div>
  ${footer()}`;
}

/* ---------- Section list (Publishing, M&A, Social, Watch) ---------- */
const view = {cat:"all", showDismissed:false};
function card(key, it, dim) {
  const h = headline(it);
  return `<article class="card ${dim ? "dim" : ""}" data-href="${href(key, it)}" style="--acc:${SECTIONS[key].c}">
    <div class="row">${icon(it)}<div class="ttl"><div class="n">${esc(it.name)}</div><div class="o">${esc(it.owner)}</div></div>${ring(it)}</div>
    <div class="meta"><span class="fit num">Fit ${it.voodoo_fit}</span>${h ? `<span><span class="hl num">${h.big}</span> ${h.u} · ${esc(h.short)}</span>` : ""}<span>${esc(it.category)}</span></div>
    <div class="w"><span class="ai">AI</span>${esc(stripLever(it.why_voodoo))}</div>
    <div class="bottom"><div class="chips">${[...facts(it).slice(0, 1).map(x => `<span class="chip">${esc(x)}</span>`), tagChips(it, 2)].join("")}</div>${acts(it)}</div>
  </article>`;
}
function section(key, watch) {
  const s = SECTIONS[key], sec = D.sections[key] || {items:[]};
  const sl = store.get("shortlist"), ds = store.get("dismissed");
  const cats = [...new Set(sec.items.map(i => i.category))];
  if (view.cat !== "all" && view.cat !== "★" && !cats.includes(view.cat)) view.cat = "all";
  const pass = it => view.cat === "all" || (view.cat === "★" ? sl.has(it.id) : it.category === view.cat);
  const shown = sec.items.filter(it => pass(it) && !ds.has(it.id));
  const hidden = sec.items.filter(it => pass(it) && ds.has(it.id));
  const f = (v, label, n) => `<button class="f ${view.cat === v ? "on" : ""}" data-cat="${esc(v)}">${esc(label)}${n != null ? ` <span class="muted">${n}</span>` : ""}</button>`;
  return `${topbar(brand)}
  <section class="hero" style="--acc:${s.c}"><div class="eyebrow" style="color:${s.c}">${watch ? "Watch" : "Section"}</div><h1>${s.label}</h1>
    <p class="lede">${s.sub}</p>
    <div class="fresh"><span class="dot"></span>${sec.items.length}${sec.max ? ` of ${sec.max} max` : ""}${sec.min_score != null ? ` · bar ≥ ${sec.min_score}` : ""} · ${esc(paris(D.generated_at))}</div></section>
  ${watch ? `<nav class="seg"><a href="#/watch/studios_to_watch" class="${key === "studios_to_watch" ? "on" : ""}">Studios to watch</a><a href="#/watch/relationships" class="${key === "relationships" ? "on" : ""}">Relationships</a></nav>` : ""}
  <div class="filters">${f("all", "All", sec.items.length)}${f("★", "★ Shortlist", sec.items.filter(i => sl.has(i.id)).length)}${cats.map(c => f(c, cap(c), sec.items.filter(i => i.category === c).length)).join("")}</div>
  ${shown.length ? shown.map(it => card(key, it)).join("") : `<div class="empty">${sec.items.length ? "Nothing here with this filter." : "Nothing clears the bar today."}</div>`}
  ${hidden.length ? (view.showDismissed ? hidden.map(it => card(key, it, true)).join("") + `<button class="linkbtn" data-toggle-dismissed>Hide dismissed</button>`
                                        : `<button class="linkbtn" data-toggle-dismissed>Show ${hidden.length} dismissed</button>`) : ""}
  ${footer()}`;
}

/* ---------- Detail ---------- */
function detail(key, id) {
  const hit = find(id); if (!hit) return `${topbar(back("#/"))}<div class="empty">This entry is not in today's data.</div>${footer()}`;
  if (!D.sections[key]?.items.some(i => i.id === id)) key = hit[0];
  const it = hit[1], s = SECTIONS[key], h = headline(it), ar = it.auto_review, ts = it.traction_scope;
  const kv = (k, v) => v == null || v === "" ? "" : `<div class="kv"><span>${esc(k)}</span><span>${v}</span></div>`;
  const parts = Object.entries(it.score_parts || {});
  const shares = ts && ts.shares_pct ? Object.entries(ts.shares_pct) : [];
  const local = it.local_ratings ? Object.entries(it.local_ratings).sort((a, b) => b[1] - a[1]) : [];
  const rt = it.rank_trend, pv = it.play_velocity, play = it.play, gn = it.genre_norm, gr = it.global_ready;
  const [vLabel, vCls] = ar ? (VERDICT[ar.verdict] || [ar.verdict, ""]) : [];
  const listBack = s.tab === "watch" ? `#/watch/${key}` : `#/s/${key}`;

  return `${topbar(back(listBack), acts(it))}
  <section class="d-hero" style="--acc:${s.c}">${icon(it)}<h1>${esc(it.name)}</h1><div class="o">${esc(it.owner)}</div>
    ${it.tagline ? `<p class="tagline">${esc(it.tagline)}${it.tagline_is_ai ? ` <span class="ai">AI</span>` : ""}</p>` : ""}
    <div class="chips"><span class="chip hot">${s.label}</span><span class="chip">${esc(it.category)}</span>${tagChips(it, 4)}</div></section>

  <div class="scores" style="--acc:${s.c}">
    <div class="score">${ring(it)}<div><div class="lbl">Section score</div><div class="v num">${it.section_score}</div></div></div>
    <div class="score" style="--acc:var(--tx2)"><div class="ring num" style="--v:${it.voodoo_fit}"><b></b></div><div><div class="lbl">Voodoo Fit</div><div class="v num">${it.voodoo_fit}</div></div></div>
  </div>
  <p class="explain">Section score: how strongly this entry meets the rules of its section, and the order inside it. Voodoo Fit: the overall fit with Voodoo's levers, on one scale for every entry.</p>

  <div class="blk" style="--acc:${s.c}"><h3>Why it matters for Voodoo <span class="ai">AI summary</span></h3><p>${esc(stripLever(it.why_voodoo))}</p></div>

  ${h ? `<div class="blk" style="--acc:${s.c}"><h3>Traction</h3>
    <div class="stat"><div class="big num">${h.big}<span class="u">${h.u}</span></div><div class="sub">${esc(h.sub)}</div></div>
    <div style="margin-top:14px">
    ${kv("Recent pace", it.recent_ratings_per_day != null ? `${n1(it.recent_ratings_per_day)} ratings/day` : null)}
    ${kv("Ratings US + GB + FR", it.ratings_us_gb_fr != null ? n0(it.ratings_us_gb_fr) : null)}
    ${kv("Days since release", it.age_days)}
    ${kv("Google Play installs", play ? esc(play.real_installs ? n0(play.real_installs) : play.installs) : pv ? n0(pv.real_installs) : null)}
    ${kv("Google Play ratings (world)", pv && pv.ratings_worldwide != null ? `${n0(pv.ratings_worldwide)} · ${n1(pv.ratings_per_day)}/day` : null)}
    ${kv("Genre benchmark", gn ? `${esc(gn.genre)} median ${gn.genre_median}/day (n=${gn.n}) · ×${gn.factor}` : null)}
    </div></div>` : ""}

  ${shares.length || local.length ? `<div class="blk bars" style="--acc:${s.c}"><h3>Where the traction is <span class="muted" style="text-transform:none;letter-spacing:0">${ts && ts.ratings ? `${n0(ts.ratings)} ratings` : ""}</span></h3>
    ${shares.length ? shares.map(([c, p]) => `<div class="b"><div class="l"><span>${flag(c)} ${c}</span><span class="num">${p}%</span></div><div class="track"><div class="fill" style="width:${p}%"></div></div></div>`).join("")
                    : local.map(([c, n]) => kv(`${flag(c)} ${c}`, `${n0(n)} ratings`)).join("")}
  </div>` : ""}

  ${rt || it.top_grossing ? `<div class="blk"><h3>Charts</h3>
    ${kv("Top-grossing", it.top_grossing ? esc(it.top_grossing) : null)}
    ${rt ? kv("Best climb", `▲${rt.best_gain} · ${esc(chart(rt.best_chart))}`) + kv("Over", `${rt.interval_days} days`) +
           kv("Up in", rt.countries_up.map(c => `${flag(c)} ${c}`).join("  ") || "—") + kv("Entered", rt.entered.map(chart).join(", ") || null) : ""}
  </div>` : ""}

  ${parts.length ? `<div class="blk bars" style="--acc:${s.c}"><h3>Score breakdown</h3>
    ${parts.map(([k, p]) => `<div class="b"><div class="l"><span>${esc(PART_LABEL[k] || cap(k.replace(/_/g, " ")))}</span><span class="num">${p.value}</span></div>
      <div class="track"><div class="fill" style="width:${p.value}%"></div></div><div class="why2">${esc(p.why)}</div></div>`).join("")}
  </div>` : ""}

  ${it.reason ? `<div class="blk"><h3>Why it is in ${esc(s.label)}</h3><p style="font-size:14px;color:var(--tx2)">${esc(it.reason)}</p></div>` : ""}
  ${gr ? `<div class="blk"><h3>Global-ready <span class="ai">AI</span></h3><p style="font-size:14px"><b>${gr.level === "yes" ? "Yes" : gr.level === "no" ? "No" : esc(cap(gr.level))}.</b> <span style="color:var(--tx2)">${esc(gr.why)}</span></p></div>` : ""}

  <div class="blk"><h3>Owner & funding</h3>
    ${kv("Owner", esc(it.owner))}
    ${kv("Seller account", it.publisher && it.publisher !== it.owner ? esc(it.publisher) : null)}
    ${kv("Type", OWNER_TYPE[it.owner_type] || esc(it.owner_type))}
    ${kv("Scale", it.publisher_scale ? esc(cap(it.publisher_scale)) : null)}
    ${kv("Identified from", it.owner_basis ? esc(it.owner_basis) : null)}
    ${kv("Raised", it.raised_usd ? usd(it.raised_usd) : "Unknown")}
    ${kv("Ticket", it.ticket && it.ticket !== "unknown" ? esc(cap(it.ticket)) : null)}
    ${kv("Key investors", (it.key_investors || []).length ? esc(it.key_investors.join(", ")) : null)}
  </div>

  ${ar ? `<div class="blk"><h3>Analyst review <span class="verdict ${vCls}">${esc(vLabel)}</span></h3><p style="font-size:14px;color:var(--tx2)">${esc(ar.justification)}</p>
    <p class="muted" style="font-size:12px;margin-top:8px"><span class="ai">AI review</span> ${esc(ar.model || "")}</p></div>` : ""}

  <div class="d-actions"><a class="primary" href="${esc(it.url)}" target="_blank" rel="noopener">Open on ${esc(it.data_source)} ↗</a>
    ${play && play.url && it.source !== "googleplay" ? `<a class="ghost" href="${esc(play.url)}" target="_blank" rel="noopener">Google Play ↗</a>` : ""}</div>
  ${footer()}`;
}

function methodology() {
  return `${topbar(back("#/"), "")}<section class="hero"><div class="eyebrow">How it works</div><h1>Methodology</h1>
    <p class="lede">Coming next: what each section measures, the weights, the sources and how reliable each one is.</p></section>${footer()}`;
}

/* ---------- router ---------- */
const scrolls = {};
let current = null;
function render(h) {
  const [a, b, c] = h.split("/");
  let html, tab, title;
  if (a === "s" && SECTIONS[b]) { html = section(b, false); tab = SECTIONS[b].tab; title = SECTIONS[b].label; }
  else if (a === "watch") { const k = SECTIONS[b] && SECTIONS[b].tab === "watch" ? b : "studios_to_watch"; html = section(k, true); tab = "watch"; title = SECTIONS[k].label; }
  else if (a === "item") { const id = decodeURIComponent(c || ""); html = detail(b, id); tab = SECTIONS[b] ? SECTIONS[b].tab : "digest"; title = find(id)?.[1].name; }
  else if (a === "methodology") { html = methodology(); tab = ""; title = "Methodology"; }
  else { html = digest(); tab = "digest"; title = "Digest"; }
  $app.innerHTML = html;
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.dataset.tab === tab));
  document.title = `${title || "Radar"} · Radar`;
}
function route() {
  const h = location.hash.replace(/^#\/?/, "");
  if (current !== null) scrolls[current] = window.scrollY;
  if (current === null || current.split("/").slice(0, 2).join("/") !== h.split("/").slice(0, 2).join("/")) { view.cat = "all"; view.showDismissed = false; }
  current = h;
  render(h);
  window.scrollTo(0, scrolls[h] || 0);
}
function rerender() { const y = window.scrollY; render(current); window.scrollTo(0, y); }

document.addEventListener("click", e => {
  const act = e.target.closest("[data-act]");
  if (act) { e.preventDefault(); e.stopPropagation(); store.toggle(act.dataset.act, act.dataset.id); return rerender(); }
  const cat = e.target.closest("[data-cat]");
  if (cat) { view.cat = cat.dataset.cat; return rerender(); }
  if (e.target.closest("[data-toggle-dismissed]")) { view.showDismissed = !view.showDismissed; return rerender(); }
  if (e.target.closest("a")) return;
  const card = e.target.closest("[data-href]");
  if (card) location.hash = card.dataset.href;
});
window.addEventListener("hashchange", route);
route();
})();
