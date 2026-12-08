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
  studios_to_watch: {label:"Studios to watch", sub:"Real local traction, not ready for a global launch yet", c:"var(--yellow)", tab:"watch"},
  relationships:    {label:"Relationships",    sub:"Studios to buy later: a recent funding round blocks M&A for now", c:"var(--violet)", tab:"watch"},
};
// Section score definitions (PROGRESS.md, "Three sections"; config/scoring.yaml, sections).
const SCORE_RULE = {
  publishing:       "Section score: velocity 50%, chart climb 30%, category fit 20%. Minimum to enter: 50.",
  studios_to_watch: "Section score: velocity 50%, chart climb 30%, category fit 20%, the same score and minimum (50) as Publishing.",
  social:           "Section score: velocity 60%, category fit 40%. Minimum to enter: 50.",
  ma:               "Section score: the Voodoo Fit itself. To enter: Voodoo Fit of at least 70 and a real hit.",
  relationships:    "Section score: the Voodoo Fit itself (an M&A target whose recent funding round blocks M&A).",
};
const FIT_RULE = "Voodoo Fit: momentum 30%, category fit 25%, monetization headroom 20%, growth leverage 15%, acquirability 10%. A missing part counts as n/a and the other weights are scaled up.";
const VERDICT = {"OK":["Passed",""], "à reformuler":["Rewritten after review","rw"], "ko":["Rejected","ko"], "KO":["Rejected","ko"]};
const OWNER_TYPE = {studio:"Studio", independent:"Independent company", label:"Label of a larger company", individual:"Solo developer"};
const SCALE = {indie:"Indie", small:"Small", mid:"Mid-size", giant:"Large"};
const PART_LABEL = {velocity:"Velocity", chart_climb:"Chart climb", category_fit:"Category fit", fit:"Social fit"};
const SRC_NAME = {producthunt:"Product Hunt", hackernews:"Show HN", appstore:"App Store charts", googleplay:"Google Play charts (unofficial)",
                  betalist:"BetaList", appstore_top_grossing:"App Store top-grossing charts"};
const HOT = /fast riser|Local hit|experienced|founder-owned/i;

/* ---------- format helpers ---------- */
// No long dashes or middle dots on screen: data text is cleaned at display time.
const clean = s => String(s ?? "").replace(/\s*[—–]\s*/g, ", ").replace(/\s*·\s*/g, ", ");
const raw = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const esc = s => raw(clean(s));
const flag = cc => cc && /^[A-Z]{2}$/.test(cc) ? String.fromCodePoint(...[...cc].map(ch => 0x1F1A5 + ch.charCodeAt(0))) : "";
const REGION = new Intl.DisplayNames(["en"], {type:"region"});
const SHORT_REGION = {US:"the US", GB:"the UK"};
const country = cc => SHORT_REGION[cc] || (cc && /^[A-Z]{2}$/.test(cc) ? REGION.of(cc) : cc);
const countryBare = cc => ({US:"US", GB:"UK"})[cc] || country(cc);
const n0 = v => Math.round(v).toLocaleString("en-US");
const n1 = v => v >= 100 ? n0(v) : v.toLocaleString("en-US", {maximumFractionDigits:1});
const usd = v => v >= 1e6 ? "$" + (v/1e6).toLocaleString("en-US", {maximumFractionDigits:1}) + "M" : "$" + n0(v);
const when = iso => {   // "Tue 8 Dec 17:02", Paris time
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {timeZone:"Europe/Paris", weekday:"short", day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", hour12:false})
    .formatToParts(new Date(iso)).map(x => [x.type, x.value]));
  return `${p.weekday} ${p.day} ${p.month} ${p.hour}:${p.minute}`;
};
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const why = s => cap(String(s || "").replace(/^(Publishing|M&A|Social|Studios to watch|Relationships)\s*:\s*/, "").trim());
const chartName = c => {  // "gb-games" -> "UK Games chart", "ph-pub-simulation" -> "Philippines Simulation chart"
  const [cc, ...rest] = String(c || "").split("-");
  const words = rest.filter(w => !["pub", "soc"].includes(w)).map(cap).join(" ");
  return `${cc.length === 2 ? countryBare(cc.toUpperCase()) : cap(cc)} ${words} chart`.replace(/\s+/g, " ");
};
const grossing = tg => { const m = String(tg).match(/^#(\d+)\s+(\w{2})$/); return m ? `#${m[1]} top-grossing in ${country(m[2])}` : `${tg} top-grossing`; };
const shortOwner = o => String(o || "").replace(/\s*\((seller account|self-publishing)[^)]*\)\s*$/, "");
// Display name: the US/GB store name when data/ proves it (build.py), else the local name; the store subtitle after " - " is dropped.
const nameOf = it => { const n = it.store_name || it.name; const head = n.split(" - ")[0].trim(); return head.length >= 2 ? head : n; };
// M&A and Relationships are about the studio: it is the title, the game is the proof.
const STUDIO_FIRST = new Set(["ma", "relationships"]);
const titleOf = (key, it) => STUDIO_FIRST.has(key) ? shortOwner(it.owner) : nameOf(it);
const ago = d => d <= 90 ? `${d} days ago` : d < 730 ? `${Math.round(d / 30.4)} months ago` : `${+(d / 365).toFixed(1)} years ago`;
const href = (key, it) => `#/item/${key}/${encodeURIComponent(it.id)}`;

function tagLabel(t, key) {
  let m = t.match(/^hit local \((\w{2})\)$/); if (m) return `${flag(m[1])} Local hit in ${country(m[1])}`;
  if (/^portée de traction : inconnue/.test(t)) return "Countries unknown (Google Play)";
  if (/^en train de s'exporter$/.test(t)) return "Spreading abroad";
  if (t === "source: Google Play") return "Google Play only";
  if (t === "international") return "🌍 International";
  if (/^pre-funding/.test(t)) return key === "ma" ? "No outside funding found" : "No funding yet: sign before VCs arrive";
  if (/^bootstrapped/.test(t)) return "No funding found, founder-owned";
  return t;
}

/* ---------- local state (shortlist / dismiss) ---------- */
const store = {
  get(k) { try { return new Set(JSON.parse(localStorage.getItem("radar." + k) || "[]")); } catch { return new Set(); } },
  toggle(k, id) { const s = this.get(k); s.has(id) ? s.delete(id) : s.add(id); localStorage.setItem("radar." + k, JSON.stringify([...s])); },
};

/* ---------- data lookups ---------- */
const all = () => Object.entries(D.sections).flatMap(([k, s]) => s.items.map(it => [k, it]));
const find = id => all().find(([, it]) => it.id === id);

// "Coin Bounce!, released 14 days ago, 155 ratings a day"
function proof(it) {
  const h = headline(it), p = [nameOf(it)];
  if (it.age_days != null) p.push(`released ${ago(it.age_days)}`);
  if (h) p.push(`${h.big} ${h.u}`);
  return p.join(", ");
}
// Headline number: always a field from data/, only formatted.
function headline(it) {
  const pv = it.play_velocity, lv = it.local_velocity, sc = it.traction_scope;
  if (pv && pv.installs_per_day != null)
    return {big:n0(pv.installs_per_day), u:"installs a day", where:"on Google Play",
            sub:`Google Play installs per day: ${n0(pv.real_installs)} in ${pv.days_since_release} days since release`};
  if (lv && sc && sc.scope === "local")
    return {big:n1(lv.ratings_per_day), u:"ratings a day", where:`in ${flag(lv.country)} ${country(lv.country)}`,
            sub:`App Store ratings per day in ${country(lv.country)}, ${lv.basis}`};
  if (it.ratings_per_day != null)
    return {big:n1(it.ratings_per_day), u:"ratings a day", where:"in the US, UK and France",
            sub:`App Store ratings per day in the US, UK and France, averaged over the ${it.age_days} days since release`};
  return null;
}
function facts(it) {
  const f = [];
  if (it.age_days != null && it.age_days <= 120) f.push(`Released ${it.age_days} days ago`);
  if (it.raised_usd) f.push(`${usd(it.raised_usd)} raised`);
  if (it.top_grossing) f.push(grossing(it.top_grossing));
  if (it.rank_trend && it.rank_trend.best_gain > 0) f.push(`Up ${it.rank_trend.best_gain} places, ${chartName(it.rank_trend.best_chart)}`);
  return f;
}
const GAME_SVG = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8h12a4 4 0 0 1 3.9 4.9l-1 4.3a2.3 2.3 0 0 1-4 .9L15 16H9l-1.9 2.1a2.3 2.3 0 0 1-4-.9l-1-4.3A4 4 0 0 1 6 8z"/><path d="M7.5 11v3M6 12.5h3"/><circle cx="15.5" cy="11.5" r=".6" fill="currentColor"/><circle cx="17.5" cy="13.5" r=".6" fill="currentColor"/></svg>`;
const APP_SVG = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="4" y="4" width="7" height="7" rx="2"/><rect x="13" y="4" width="7" height="7" rx="2"/><rect x="4" y="13" width="7" height="7" rx="2"/><rect x="13" y="13" width="7" height="7" rx="2"/></svg>`;
const icon = it => it.icon_url
  ? `<img class="ic" src="${raw(it.icon_url)}" alt="" loading="lazy">`
  : `<div class="ic blank" title="No icon in the data">${/game/.test(it.category || "") ? GAME_SVG : APP_SVG}</div>`;
const ring = it => `<div class="ring num" style="--v:${it.section_score}"><b>${it.section_score}</b></div>`;
const tagChips = (it, key, n) => (it.tags || []).slice(0, n).map(t => cap(tagLabel(t, key)))
  .map(x => `<span class="chip ${HOT.test(x) ? "hot" : ""}">${esc(x)}</span>`).join("");
const acts = it => { const sl = store.get("shortlist").has(it.id), ds = store.get("dismissed").has(it.id);
  return `<div class="acts"><button data-act="shortlist" data-id="${raw(it.id)}" class="${sl ? "on" : ""}" title="${sl ? "Remove from shortlist" : "Add to shortlist"}">${sl ? "★" : "☆"}</button><button data-act="dismissed" data-id="${raw(it.id)}" class="${ds ? "off" : ""}" title="${ds ? "Restore" : "Dismiss"}">${ds ? "↺" : "✕"}</button></div>`; };

const topbar = (left, right = `<a class="round" href="#/methodology" title="How it works">ⓘ</a>`) => `<div class="top">${left}${right}</div>`;
const brand = `<div class="brand"><div class="mark"></div>Radar</div>`;
const back = to => `<a class="round" href="${to}" title="Back">‹</a>`;
const footer = () => `<footer><a href="#/methodology">Sources and method</a></footer>`;

/* ---------- Digest ---------- */
function weeklyBlock() {
  if (D.weekly) return `<div class="read"><div class="h"><b>The week in one read</b></div><p class="mine">${raw(D.weekly)}</p></div>`;
  const T = D.trend;
  if (T && T.current) return `<div class="read"><div class="h"><b>The week in one read</b><span class="ai">AI summary</span></div><p>${esc(T.text)}</p>
    <details><summary>Written by the LLM (${esc(T.model)}) on ${esc(when(T.generated_at))}. Caveats ›</summary><ul>${T.caveats.map(c => `<li>${esc(cap(c))}</li>`).join("")}</ul></details></div>`;
  return `<div class="read empty-read"><div class="h"><b>The week in one read</b></div><p>Weekly read not written yet.</p></div>`;
}
function pickCard(p, i) {
  if (!p.id) return `<article class="pick unchosen"><div class="lev"><span>Pick ${i + 1}</span></div><p>Pick not chosen yet.</p></article>`;
  const hit = find(p.id);
  if (!hit) return `<div class="missing">Pick ${i + 1} (${raw(p.id)}) is not in any section today.</div>`;
  const [key, it] = hit, s = SECTIONS[key], h = headline(it);
  const chips = [...facts(it).map(x => `<span class="chip">${esc(x)}</span>`), tagChips(it, key, 3)].join("");
  const bbn = `<div class="bbn"><div><b>Bull case</b>${raw(p.bull || "Not written yet")}</div><div><b>Bear case</b>${raw(p.bear || "Not written yet")}</div><div><b>Next step</b>${raw(p.next || "Not written yet")}</div></div>`;
  const take = p.take
    ? `<div class="take written"><div class="k">My take</div><p>${raw(p.take)}</p>${bbn}</div>`
    : `<div class="take"><div class="k">✍︎ My take</div><p>Not written yet. Nothing is published without my own words.</p>${bbn}</div>`;
  return `<article class="pick" data-href="${href(key, it)}" style="--acc:${s.c}">
    <div class="lev"><span>${s.label}</span><span>${esc(cap(it.category))}</span></div>
    <div class="row">${icon(it)}<div class="ttl"><div class="n">${esc(titleOf(key, it))}</div>${STUDIO_FIRST.has(key) ? `<div class="o proof">${esc(proof(it))}</div>` : `<div class="o">${esc(shortOwner(it.owner))}</div>`}</div>${ring(it)}</div>
    <div class="stat">${h ? `<div><div class="big num">${h.big}<span class="u">${h.u}</span></div><div class="sub">${esc(h.sub)}</div></div>` : "<div></div>"}<span class="fit num">Fit ${it.voodoo_fit}</span></div>
    <div class="chips">${chips}</div>
    <div class="why"><div class="k">Why it matters for Voodoo <span class="ai">AI summary</span></div><p>${esc(why(it.why_voodoo))}</p></div>
    ${take}
    <div class="foot-row">${acts(it)}<a class="src-btn" href="${raw(it.url)}" target="_blank" rel="noopener">See on ${esc(it.data_source)} ↗</a></div>
  </article>`;
}
function tile(key) {
  const s = SECTIONS[key], sec = D.sections[key]; if (!sec) return "";
  const top = sec.items[0], to = s.tab === "watch" ? `#/watch/${key}` : `#/s/${key}`;
  return `<a class="tile" href="${to}" style="--acc:${s.c}"><div class="bar"></div>
    <div class="t"><b>${s.label}</b><div class="s">${s.sub}</div>
      <div class="lead">${top ? `Top: ${esc(titleOf(key, top))} <em class="num">${top.section_score}</em>` : "No app reaches the minimum score today"}</div></div>
    <div class="stack">${sec.items.slice(0, 3).map(icon).join("")}</div>
    <div class="cnt num">${sec.items.length}</div><div class="chev">›</div></a>`;
}
function digest() {
  const picks = [0, 1, 2].map(i => (D.picks || [])[i] || {});
  const chosen = picks.filter(p => p.id).length, written = picks.filter(p => p.id && p.take).length;
  const clean_ = D.sources.filter(s => s.ok && !s.partial_errors).length;
  const total = all().length;
  const [y, w] = D.week.split("-W");
  const status = written === 3 ? ["done", "Published"] : chosen === 0 ? ["draft", "Not chosen yet"] : ["draft", `Draft: ${written} of 3 takes written`];
  return `${topbar(brand)}
  <section class="hero"><div class="eyebrow">Week ${+w}, ${y}</div><h1>Digest</h1>
    <div class="fresh"><span class="dot ${clean_ < D.sources.length ? "warn" : ""}"></span>${total} apps on the radar, updated ${esc(when(D.generated_at))}</div></section>
  ${weeklyBlock()}
  <div class="sh"><h2>My 3 picks</h2><span class="pill ${status[0]}">${status[1]}</span></div>
  ${picks.map(pickCard).join("")}
  <div class="sh"><h2>On the radar today</h2><span class="meta">${total} apps in 5 sections</span></div>
  ${Object.keys(SECTIONS).map(tile).join("")}
  <div class="sh"><h2>Sources</h2><span class="meta">${clean_} of ${D.sources.length} read in full today</span></div>
  <div class="srcs">${D.sources.map(s => `<div class="src"><span class="dot ${!s.ok ? "ko" : s.partial_errors ? "warn" : ""}"></span>${esc(SRC_NAME[s.name] || s.name)}${s.count != null ? `<span class="c num">${n0(s.count)} apps</span>` : ""}${!s.ok ? `<span class="c">failed</span>` : s.partial_errors ? `<span class="c">some charts failed</span>` : ""}</div>`).join("")}</div>
  ${footer()}`;
}

/* ---------- Section list (Publishing, M&A, Social, Watch) ---------- */
const view = {cat:"all", showDismissed:false};
function card(key, it, dim) {
  const h = headline(it);
  return `<article class="card ${dim ? "dim" : ""}" data-href="${href(key, it)}" style="--acc:${SECTIONS[key].c}">
    ${STUDIO_FIRST.has(key)
      ? `<div class="row">${icon(it)}<div class="ttl"><div class="n">${esc(titleOf(key, it))}</div><div class="o proof">${esc(proof(it))}</div></div>${ring(it)}</div>
    <div class="meta"><span class="fit num">Fit ${it.voodoo_fit}</span></div>`
      : `<div class="row">${icon(it)}<div class="ttl"><div class="n">${esc(nameOf(it))}</div><div class="o">${esc(shortOwner(it.owner))}</div></div>${ring(it)}</div>
    <div class="meta"><span class="fit num">Fit ${it.voodoo_fit}</span>${h ? `<span><span class="hl num">${h.big}</span> ${h.u} ${esc(h.where)}</span>` : ""}</div>`}
    <div class="meta2">${esc(cap(it.category))}</div>
    <div class="w"><span class="ai">AI</span>${esc(why(it.why_voodoo))}</div>
    <div class="bottom"><div class="chips">${[...facts(it).slice(0, 1).map(x => `<span class="chip">${esc(x)}</span>`), tagChips(it, key, 2)].join("")}</div>${acts(it)}</div>
  </article>`;
}
function sectionStatus(sec) {
  return sec.min_score != null ? `Minimum score ${sec.min_score}, updated ${when(D.generated_at)}` : `Updated ${when(D.generated_at)}`;
}
function section(key, watch) {
  const s = SECTIONS[key], sec = D.sections[key] || {items:[]};
  const sl = store.get("shortlist"), ds = store.get("dismissed");
  const cats = [...new Set(sec.items.map(i => i.category))];
  if (view.cat !== "all" && view.cat !== "★" && !cats.includes(view.cat)) view.cat = "all";
  const pass = it => view.cat === "all" || (view.cat === "★" ? sl.has(it.id) : it.category === view.cat);
  const shown = sec.items.filter(it => pass(it) && !ds.has(it.id));
  const hidden = sec.items.filter(it => pass(it) && ds.has(it.id));
  const f = (v, label, n) => `<button class="f ${view.cat === v ? "on" : ""}" data-cat="${raw(v)}">${esc(label)}${n != null ? ` <span class="muted">${n}</span>` : ""}</button>`;
  return `${topbar(brand)}
  <section class="hero"><div class="eyebrow" style="color:${s.c}">${watch ? "Watch" : "Section"}</div><h1>${s.label}</h1>
    <p class="lede">${s.sub}</p>
    <div class="fresh"><span class="dot"></span>${esc(sectionStatus(sec))}</div></section>
  ${watch ? `<nav class="seg"><a href="#/watch/studios_to_watch" class="${key === "studios_to_watch" ? "on" : ""}">Studios to watch</a><a href="#/watch/relationships" class="${key === "relationships" ? "on" : ""}">Relationships</a></nav>` : ""}
  <div class="filters">${f("all", "All", sec.items.length)}${f("★", "★ Shortlist", sec.items.filter(i => sl.has(i.id)).length)}${cats.map(c => f(c, cap(c), sec.items.filter(i => i.category === c).length)).join("")}</div>
  ${shown.length ? shown.map(it => card(key, it)).join("") : `<div class="empty">${sec.items.length ? "Nothing here with this filter." : "No app reaches the minimum score today."}</div>`}
  ${hidden.length ? (view.showDismissed ? hidden.map(it => card(key, it, true)).join("") + `<button class="linkbtn" data-toggle-dismissed>Hide dismissed</button>`
                                        : `<button class="linkbtn" data-toggle-dismissed>Show ${hidden.length} dismissed</button>`) : ""}
  ${footer()}`;
}

/* ---------- Detail ---------- */
function detail(key, id) {
  const hit = find(id); if (!hit) return `${topbar(back("#/"))}<div class="empty">This app is not in today's data.</div>${footer()}`;
  if (!D.sections[key]?.items.some(i => i.id === id)) key = hit[0];
  const it = hit[1], s = SECTIONS[key], h = headline(it), ar = it.auto_review, ts = it.traction_scope;
  const kv = (k, v) => v == null || v === "" ? "" : `<div class="kv"><span>${esc(k)}</span><span>${v}</span></div>`;
  const parts = Object.entries(it.score_parts || {});
  const shares = ts && ts.shares_pct ? Object.entries(ts.shares_pct) : [];
  const local = it.local_ratings ? Object.entries(it.local_ratings).sort((a, b) => b[1] - a[1]) : [];
  const rt = it.rank_trend, pv = it.play_velocity, play = it.play, gn = it.genre_norm, gr = it.global_ready;
  const [vLabel, vCls] = ar ? (VERDICT[ar.verdict] || [ar.verdict, ""]) : [];
  const listBack = s.tab === "watch" ? `#/watch/${key}` : `#/s/${key}`;
  const full = it.store_name || it.name, shown = nameOf(it), studio = STUDIO_FIRST.has(key);
  const noun = /game/.test(it.category || "") ? "game" : "app";
  const alt = [full !== shown ? full : null, it.store_name && it.store_name !== it.name ? `Local name: ${it.name}` : null].filter(Boolean);

  return `${topbar(back(listBack), acts(it))}
  <section class="d-hero" style="--acc:${s.c}">${icon(it)}<h1>${esc(studio ? titleOf(key, it) : shown)}</h1>
    ${studio ? `<div class="o">${esc(proof(it))}</div>` : ""}
    ${alt.length ? `<div class="alt">${alt.map(esc).join("<br>")}</div>` : ""}
    ${studio ? "" : `<div class="o">${esc(it.owner)}</div>`}
    ${it.tagline ? `<p class="tagline">${esc(cap(it.tagline))}${it.tagline_is_ai ? ` <span class="ai">AI</span>` : ""}</p>` : ""}
    <div class="chips"><span class="chip hot">${s.label}</span><span class="chip">${esc(cap(it.category))}</span>${tagChips(it, key, 4)}</div></section>

  <div class="scores" style="--acc:${s.c}">
    <div class="score">${ring(it)}<div><div class="lbl">Section score</div><div class="v num">${it.section_score}</div></div></div>
    <div class="score" style="--acc:var(--tx2)"><div class="ring num" style="--v:${it.voodoo_fit}"><b></b></div><div><div class="lbl">Voodoo Fit</div><div class="v num">${it.voodoo_fit}</div></div></div>
  </div>
  <p class="explain">${esc(SCORE_RULE[key])}<br>${esc(FIT_RULE)}</p>

  <div class="blk"><h3>Why it matters for Voodoo <span class="ai">AI summary</span></h3><p>${esc(why(it.why_voodoo))}</p></div>

  ${h ? `<div class="blk"><h3>Traction</h3>
    <div class="stat"><div class="big num">${h.big}<span class="u">${h.u}</span></div><div class="sub">${esc(h.sub)}</div></div>
    <div style="margin-top:14px">
    ${kv("Pace over the last few days", it.recent_ratings_per_day != null ? `${n1(it.recent_ratings_per_day)} ratings a day` : null)}
    ${kv("Ratings in the US, UK and France", it.ratings_us_gb_fr != null ? n0(it.ratings_us_gb_fr) : null)}
    ${kv("Released", it.age_days != null ? `${it.age_days} days ago` : null)}
    ${kv("Google Play installs", play ? esc(play.real_installs ? n0(play.real_installs) : play.installs) : pv ? n0(pv.real_installs) : null)}
    ${kv("Google Play ratings, worldwide", pv && pv.ratings_worldwide != null ? `${n0(pv.ratings_worldwide)}, ${n1(pv.ratings_per_day)} a day` : null)}
    ${gn ? `<div class="kv wide"><span>Typical young ${esc(gn.genre)} ${noun}</span><span>${gn.genre_median} ratings a day (median of ${gn.n} young ${esc(gn.genre)} ${noun}s); this ${noun}'s pace counts ×${gn.factor} in the score</span></div>` : ""}
    </div></div>` : ""}

  ${shares.length || local.length ? `<div class="blk bars" style="--acc:${s.c}"><h3>Where the ratings come from <span class="muted" style="text-transform:none;letter-spacing:0">${ts && ts.ratings ? `${n0(ts.ratings)} in total` : ""}</span></h3>
    ${shares.length ? shares.map(([c, p]) => `<div class="b"><div class="l"><span>${flag(c)} ${esc(cap(country(c).replace(/^the /, "")))}</span><span class="num">${p}%</span></div><div class="track"><div class="fill" style="width:${p}%"></div></div></div>`).join("")
                    : local.map(([c, n]) => kv(`${flag(c)} ${cap(country(c).replace(/^the /, ""))}`, `${n0(n)} ratings`)).join("")}
  </div>` : ""}

  ${rt || it.top_grossing ? `<div class="blk"><h3>Charts</h3>
    ${kv("Top-grossing", it.top_grossing ? esc(grossing(it.top_grossing)) : null)}
    ${rt ? kv("Biggest climb", `Up ${rt.best_gain} places in the ${esc(chartName(rt.best_chart))}, over ${rt.interval_days} days`) +
           kv("Climbing in", rt.countries_up.map(c => `${flag(c)} ${esc(countryBare(c))}`).join(", ") || null) +
           kv("New entry in", rt.entered.length ? esc(rt.entered.map(chartName).join(", ")) : null) : ""}
  </div>` : ""}

  ${parts.length ? `<div class="blk bars" style="--acc:${s.c}"><h3>How the section score is made</h3>
    ${parts.map(([k, p]) => `<div class="b"><div class="l"><span>${esc(PART_LABEL[k] || cap(k.replace(/_/g, " ")))}</span><span class="num">${p.value}</span></div>
      <div class="track"><div class="fill" style="width:${p.value}%"></div></div><div class="why2">${esc(cap(p.why))}</div></div>`).join("")}
  </div>` : ""}

  ${it.reason ? `<div class="blk"><h3>Why it is in ${esc(s.label)}</h3><p style="font-size:14px;color:var(--tx2)">${esc(cap(it.reason))}</p></div>` : ""}
  ${gr ? `<div class="blk"><h3>Ready for a global launch? <span class="ai">AI</span></h3><p style="font-size:14px"><b>${gr.level === "yes" ? "Yes" : gr.level === "no" ? "No" : esc(cap(gr.level))}.</b> <span style="color:var(--tx2)">${esc(cap(gr.why))}</span></p></div>` : ""}

  <div class="blk"><h3>Owner and funding</h3>
    ${kv("Owner", esc(it.owner))}
    ${kv("App Store seller account", it.publisher && it.publisher !== it.owner ? esc(it.publisher) : null)}
    ${kv("Type", esc(OWNER_TYPE[it.owner_type] || it.owner_type))}
    ${kv("Size", it.publisher_scale ? esc(SCALE[it.publisher_scale] || cap(it.publisher_scale)) : null)}
    ${kv("Owner identified from", it.owner_basis ? esc(it.owner_basis) : null)}
    ${kv("Money raised", it.raised_usd ? usd(it.raised_usd) : "Unknown")}
    ${kv("Deal size", it.ticket && it.ticket !== "unknown" ? esc(cap(it.ticket)) : null)}
    ${kv("Main investors", (it.key_investors || []).length ? esc(it.key_investors.join(", ")) : null)}
  </div>

  ${ar ? `<div class="blk"><h3>Automatic review <span class="verdict ${vCls}">${esc(vLabel)}</span></h3><p style="font-size:14px;color:var(--tx2)">${esc(cap(ar.justification))}</p>
    <p class="muted" style="font-size:12px;margin-top:8px"><span class="ai">AI review</span> by the LLM (${esc(ar.model || "")})</p></div>` : ""}

  <div class="d-actions"><a class="primary" href="${raw(it.url)}" target="_blank" rel="noopener">See on ${esc(it.data_source)} ↗</a>
    ${play && play.url && it.source !== "googleplay" ? `<a class="ghost" href="${raw(play.url)}" target="_blank" rel="noopener">Google Play ↗</a>` : ""}</div>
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
  else if (a === "item") { const id = decodeURIComponent(c || ""); const hit = find(id); html = detail(b, id); tab = SECTIONS[b] ? SECTIONS[b].tab : "digest"; title = hit && titleOf(SECTIONS[b] ? b : hit[0], hit[1]); }
  else if (a === "methodology") { html = methodology(); tab = ""; title = "How it works"; }
  else { html = digest(); tab = "digest"; title = "Digest"; }
  $app.innerHTML = html;
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.dataset.tab === tab));
  document.title = `${title || "Radar"}, Radar`;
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
