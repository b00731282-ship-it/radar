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
  ma:               "Section score: the Voodoo Fit recomputed with the best chart rank of the last 7 days and without the rank-trend bonus, so it can differ from the Voodoo Fit shown, which uses today's rank. To enter: at least 70 and a real hit.",
  relationships:    "Section score: the Voodoo Fit recomputed with the best chart rank of the last 7 days and without the rank-trend bonus (an M&A target whose recent funding round blocks M&A).",
};
const FIT_RULE = "Voodoo Fit: momentum 30%, category fit 25%, monetization headroom 20%, growth leverage 15%, acquirability 10%. A missing part counts as n/a and the other weights are scaled up.";
const VERDICT = {"OK":["Passed",""], "rewrite":["Rewritten after review","rw"], "ko":["Rejected","ko"], "KO":["Rejected","ko"]};
const OWNER_TYPE = {studio:"Studio", independent:"Independent company", label:"Label of a larger company", individual:"Solo developer"};
const SCALE = {indie:"Indie", small:"Small", mid:"Mid-size", giant:"Large"};
const PART_LABEL = {velocity:"Velocity", chart_climb:"Chart climb", category_fit:"Category fit", fit:"Social fit"};
const SRC_NAME = {producthunt:"Product Hunt", hackernews:"Show HN", appstore:"App Store charts", googleplay:"Google Play charts (unofficial)",
                  betalist:"BetaList", appstore_top_grossing:"App Store top-grossing charts"};
const HOT = /fast riser|Local hit|experienced|founder-owned/i;

/* ---------- internal codes -> plain words (chart keys, field names), applied to every text shown ---------- */
const CHART_KIND = {overall:"Top free", games:"Games", social:"Social Networking", photo:"Photo & Video", entertainment:"Entertainment",
                    lifestyle:"Lifestyle", puzzle:"Puzzle", casual:"Casual", board:"Board", word:"Word", simulation:"Simulation"};
const PLAY_CAT = c => c === "GAME" ? "Games" : c === "SOCIAL" ? "Social" : c === "DATING" ? "Dating" : cap(c.replace(/^GAME_/, "").toLowerCase());
// "gp:vn:topselling_free:GAME_ARCADE" -> "Vietnam, Google Play, Top free Arcade"; "ph-pub-simulation" -> "Philippines, App Store, Simulation"
function chartLabel(k) {
  const g = String(k).match(/^gp:([a-z]{2}):(\w+?):([A-Z_]+)$/);
  if (g) return `${countryBare(g[1].toUpperCase())}, Google Play, ${g[2] === "topgrossing" ? "Top grossing" : "Top free"} ${PLAY_CAT(g[3])}`;
  const a = String(k).match(/^([a-z]{2})-(?:pub-|soc-)?([a-z]+)$/);
  return a && CHART_KIND[a[2]] ? `${countryBare(a[1].toUpperCase())}, App Store, ${CHART_KIND[a[2]]}` : k;
}
const CHART_KEY = /\bgp:[a-z]{2}:\w+?:[A-Z_]+\b|\b(?:us|gb|fr|tr|vn|kr|ca|au|ph)-(?:pub-|soc-)?(?:overall|games|social|photo|entertainment|lifestyle|puzzle|casual|board|word|simulation)\b/g;
const FIELD_TEXT = [
  [/\bglobal_ready\s*(?:is\s+|=\s*|:\s*)?["']?(yes|no|unknown)["']?/g, "ready for a global launch: $1"],
  [/\bpaid_traction\s*(?:is\s+|=\s*|:\s*)?["']?false["']?/g, "no paid traction"],
  [/\bpaid_traction\s*(?:is\s+|=\s*|:\s*)?["']?true["']?/g, "paid traction"],
  [/\bglobal_ready\b/g, "readiness for a global launch"], [/\bpaid_traction\b/g, "paid traction"],
  [/\bsection_reason\b/g, "the section rule"], [/\bpublisher_measured\b/g, "the measured publisher data"],
  [/\btraction_measured\b/g, "the measured traction"], [/\bfunding_verified\b/g, "verified funding"],
  [/\bstudios_to_watch\b/g, "Studios to watch"],
  [/\b[a-z]+(?:_[a-z]+)+\b/g, m => m.replace(/_/g, " ")],   // any other field name: plain words
];
// Numbers in data text: a per-day average follows n1; a count written "12.0" loses its ".0".
const RATE_NUM = /(\d[\d,]*(?:\.\d+)?)(?=\s*(?:(?:equivalent\s+)?(?:App Store\s+)?(?:ratings|installs)\s*)?(?:\/day\b|\/d\b|\s+a day\b|\s+per day\b))/g;
const COUNT_DOT0 = /\b(\d[\d,]*)\.0+\b(?!\d)(?=\s+(?:days?|ratings|installs|games|apps|reviews|places)\b)|(#\d+)\.0+\b/g;
const numbers = t => t.replace(RATE_NUM, m => n1(parseFloat(m.replace(/,/g, "")))).replace(COUNT_DOT0, (m, a, b) => a || b);
// Countries as the text measures them, never more: "US+GB+FR" (and variants) -> "US, UK and France";
// "US+GB" -> "US and UK"; "GB" alone -> "UK".
const UGF = String.raw`US\s*[+/,]\s*(?:GB|UK)\s*[+/,]\s*FR`;
const COUNTRY_TEXT = [
  [new RegExp(String.raw`(\d[\d,]*)\s+${UGF}\s+ratings`, "g"), "$1 ratings in the US, UK and France"],
  [new RegExp(String.raw`\b(?:on|in)\s+(?:the\s+)?${UGF}\b`, "g"), "in the US, UK and France"],
  [new RegExp(String.raw`ratings\s+${UGF}\b`, "g"), "ratings in the US, UK and France"],
  [new RegExp(String.raw`\b${UGF}\b`, "g"), "US, UK and France"],
  [/\bthe US, GB and FR\b/g, "the US, UK and France"],
  // Only two countries measured: say only those two.
  [/(\d[\d,]*)\s+US\s*[+\/]\s*(?:GB|UK)\s+ratings/g, "$1 ratings in the US and UK"],
  [/\b(?:on|in)\s+(?:the\s+)?US\s*[+\/]\s*(?:GB|UK)\b/g, "in the US and UK"],
  [/\bUS\s*[+\/]\s*(?:GB|UK)\b/g, "US and UK"],
  [/\bGB\b/g, "UK"],   // always UK, never GB
];
// Every other country code in a text, written out in English ("TR ratings" -> "ratings in Türkiye").
// CC_ALL is used where the context says it is a country; CC_BARE (no ID / IN / IT / NO, which are also words) before a figure.
const CC_ALL = "US|UK|FR|TR|VN|KR|CA|AU|PH|JP|IN|ID|DE|BR|CN|SG|HK|TW|TH|MY|CH|LU|BE|ES|IT|MX|RU|NL|PL|SE|FI|DK|NO|IL|AE|SA|EG|NG|ZA|AR|CL|CO|PE|NZ|IE|AT|PT|GR|CZ|RO|HU|UA|PK|BD";
const CC_BARE = CC_ALL.split("|").filter(c => !["US", "UK", "IN", "ID", "IT", "NO"].includes(c)).join("|");
const ccName = cc => countryBare(cc === "UK" ? "GB" : cc);            // "Türkiye", "US", "UK"
const ccIn = cc => country(cc === "UK" ? "GB" : cc);                  // "in Türkiye", "in the US", "in the Philippines"
const CODE_TEXT = [
  [new RegExp(String.raw`\b(?:${CC_ALL})(?:/(?:${CC_ALL}))+\b`, "g"), m => listJoin(m.split("/").map(ccName))],
  [new RegExp(String.raw`(\d[\d,]*)\s+(${CC_ALL})\s+(ratings|installs)\b`, "g"), (m, n, cc, w) => `${n} ${w} in ${ccIn(cc)}`],
  [new RegExp(String.raw`\blocal (${CC_ALL}) traction\b`, "g"), (m, cc) => `local traction in ${ccIn(cc)}`],
  [new RegExp(String.raw`\b(in|on) (${CC_ALL})\b`, "g"), (m, p, cc) => `in ${ccIn(cc)}`],
  [new RegExp(String.raw`(#\d+) (${CC_ALL})(?=[,.;)]|$)`, "g"), (m, r, cc) => `${r} in ${ccIn(cc)}`],
  [new RegExp(String.raw`(#\d+) (${CC_ALL}) `, "g"), (m, r, cc) => `${r} ${ccName(cc)} `],
  [new RegExp(String.raw`\((${CC_ALL})\)`, "g"), (m, cc) => `(${ccName(cc)})`],
  // A bare code only before a figure ("PH 5,708", "CA 0.3/day"), so capitalised app or studio names are left alone.
  [new RegExp(String.raw`\b(${CC_BARE}) (?=\d)`, "g"), (m, cc) => `${ccName(cc)} `],
];
const countries = t => CODE_TEXT.reduce((acc, [re, to]) => acc.replace(re, to), COUNTRY_TEXT.reduce((acc, [re, to]) => acc.replace(re, to), t));
const decode = t => numbers(countries(FIELD_TEXT.reduce((acc, [re, to]) => acc.replace(re, to), t.replace(CHART_KEY, chartLabel))));

/* ---------- format helpers ---------- */
// No long dashes or middle dots on screen: data text is cleaned at display time.
const clean = s => decode(String(s ?? "")).replace(/\s*[—–]\s*/g, ", ").replace(/\s*·\s*/g, ", ");
const raw = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const esc = s => raw(clean(s));
const flag = cc => cc && /^[A-Z]{2}$/.test(cc) ? String.fromCodePoint(...[...cc].map(ch => 0x1F1A5 + ch.charCodeAt(0))) : "";
const REGION = new Intl.DisplayNames(["en"], {type:"region"});
const SHORT_REGION = {US:"the US", GB:"the UK", PH:"the Philippines", NL:"the Netherlands", AE:"the UAE"};
const country = cc => SHORT_REGION[cc] || (cc && /^[A-Z]{2}$/.test(cc) ? REGION.of(cc) : cc);
const countryBare = cc => ({US:"US", GB:"UK", PH:"Philippines", NL:"Netherlands", AE:"UAE"})[cc] || country(cc);
const n0 = v => Math.round(v).toLocaleString("en-US");
// An average keeps one decimal, except ".0" which shows the whole number (12.0 -> "12", 8.7 -> "8.7"). Counts always use n0.
const n1 = v => (+v).toLocaleString("en-US", {maximumFractionDigits:1});
const usd = v => v >= 1e6 ? "$" + (v/1e6).toLocaleString("en-US", {maximumFractionDigits:1}) + "M" : "$" + n0(v);
const when = iso => {   // "Tue 8 Dec 17:02", Paris time
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {timeZone:"Europe/Paris", weekday:"short", day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", hour12:false})
    .formatToParts(new Date(iso)).map(x => [x.type, x.value]));
  return `${p.weekday} ${p.day} ${p.month} ${p.hour}:${p.minute}`;
};
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const why = (s, it) => {
  const t = String(s || "").replace(/^(Publishing|M&A|Social|Studios to watch|Relationships)( candidate)?\s*:\s*/, "").trim();
  const first = (t.match(/^[^\s,;:]+/) || [""])[0].replace(/'s$/, "");
  const brands = it ? [it.owner, it.name, it.store_name].filter(Boolean).map(x => String(x).split(/[\s(]/)[0]) : [];
  return brands.includes(first) && first !== cap(first) ? t : cap(t);
};
const chartName = c => {  // "gb-games" -> "UK Games chart", "ph-pub-simulation" -> "Philippines Simulation chart"
  if (/^gp:/.test(c || "")) return `${chartLabel(c).replace(/,/g, "")} chart`;
  const [cc, ...rest] = String(c || "").split("-");
  const words = rest.filter(w => !["pub", "soc"].includes(w)).map(cap).join(" ");
  return `${cc.length === 2 ? countryBare(cc.toUpperCase()) : cap(cc)} ${words} chart`.replace(/\s+/g, " ");
};
const grossing = tg => { const m = String(tg).match(/^#(\d+)\s+(\w{2})$/); return m ? `#${m[1]} top-grossing in ${country(m[2])}` : `${tg} top-grossing`; };
const KEY_TEXT = {ma:"M&A", publishing:"Publishing", social:"Social", studios_to_watch:"Studios to watch", relationships:"Relationships"};
const keysToLabels = t => String(t || "").replace(/\b(studios_to_watch|relationships|publishing|social|ma)\b(?=[\s,.;:)]|$)/g, (w, k, i, all) =>
  k === "ma" || k === "studios_to_watch" || /\b(in|to|for|section)\s$/.test(all.slice(Math.max(0, i - 8), i)) ? KEY_TEXT[k] : w);
const shortOwner = o => String(o || "").replace(/\s*\((seller account|self-publishing)[^)]*\)\s*$/, "");
// Display name: the US/GB store name when data/ proves it (build.py), else the local name; the store subtitle after " - " is dropped.
const nameOf = it => { const n = it.store_name || it.name; const head = n.split(" - ")[0].trim(); return head.length >= 2 ? head : n; };
// M&A and Relationships are about the studio: it is the title, the game is the proof.
const STUDIO_FIRST = new Set(["ma", "relationships"]);
const titleOf = (key, it) => STUDIO_FIRST.has(key) ? shortOwner(it.owner) : nameOf(it);
const ago = d => d <= 90 ? `${d} days ago` : d < 730 ? `${Math.round(d / 30.4)} months ago` : `${+(d / 365).toFixed(1)} years ago`;
const storeLabel = it => it.source === "googleplay" ? "Google Play" : "App Store";
const gameLink = (it, text) => it.url ? `<a class="ext" href="${raw(it.url)}" target="_blank" rel="noopener" title="Open on ${storeLabel(it)}">${esc(text)}</a>` : esc(text);
const siteDomain = u => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return u; } };
const studioLink = (it, text) => it.studio_site ? `<a class="ext" href="${raw(it.studio_site)}" target="_blank" rel="noopener" title="${raw(it.studio_site)}">${esc(text)}</a>` : esc(text);
const href = (key, it) => `#/item/${key}/${encodeURIComponent(it.id)}`;

const listJoin = xs => xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
function tagLabel(t, key, it) {
  let m = t.match(/^local hit \((\w{2})\)$/i); if (m) return `${flag(m[1])} Local hit in ${country(m[1])}`;
  if (/^traction scope: unknown/.test(t)) {
    const cs = (it && it.play_chart_countries) || [];
    return cs.length ? `Charting in ${listJoin(cs.slice(0, 3).map(country))}${cs.length > 3 ? ` and ${cs.length - 3} more` : ""}` : "Countries unknown (Google Play)";
  }
  if (t === "source: Google Play") return "Google Play only";
  if (t === "international") return "🌍 International";
  if (/^pre-funding/.test(t)) return "Sign before VCs arrive";
  if (/^bootstrapped/.test(t)) return "Founder-owned";
  m = t.match(/^contact on another company's domain \(([^)]+)\)$/);
  if (m) return `Contact email is at ${m[1]}, not the seller's own site`;
  if (t === "why cites unmeasured ratings") return "Check: the summary cites a rating count not measured";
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

// "Coin Bounce!, released 14 days ago, 155 ratings a day" (HTML: the game name links to its store page)
function proof(it) {
  const h = headline(it), p = [gameLink(it, nameOf(it))];
  if (it.age_days != null) p.push(`released ${ago(it.age_days)}`);
  if (h) p.push(esc(`${h.big} ${h.u}`));
  return p.join(", ");
}
const titleHtml = (key, it) => STUDIO_FIRST.has(key) ? studioLink(it, titleOf(key, it)) : gameLink(it, nameOf(it));
// Headline number: always a field from data/, only formatted.
function headline(it) {
  const pv = it.play_velocity, lv = it.local_velocity, sc = it.traction_scope;
  if (pv && pv.installs_per_day != null)
    return {big:n0(pv.installs_per_day), u:"installs a day", where:"on Google Play",
            sub:`Google Play installs per day: ${n0(pv.real_installs)} in ${pv.days_since_release} days since release`};
  if (lv && sc && sc.scope === "local")
    return {big:n1(lv.ratings_per_day), u:"ratings a day", where:`in ${/^the /.test(country(lv.country)) ? "the " : ""}${flag(lv.country)} ${countryBare(lv.country)}`,
            sub:`App Store ratings per day in ${country(lv.country)}, ${lv.basis}`};
  if (it.ratings_per_day != null)
    return {big:n1(it.ratings_per_day), u:"ratings a day", where:"in the US, UK and France",
            sub:`App Store ratings per day in the US, UK and France, averaged over the ${it.age_days} days since release`};
  return null;
}
function facts(it) {
  const f = [];
  if (it.age_days != null && it.age_days <= 120) f.push(`Released ${it.age_days} days ago`);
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
const NO_FUNDING_TAG = /^no outside funding found$/i;  // said by the funding chip
// funding_status is only "verified", "no_rounds" or "unknown" (ui/build.py maps anything else to unknown).
const fundText = it => it.funding_status === "verified" && (it.raised_usd || it.raised_text)
  ? (it.raised_usd ? `${usd(it.raised_usd)} raised` : /undisclosed/i.test(it.raised_text) ? "Raised, amount undisclosed" : `${it.raised_text} raised`)
  : it.funding_status === "no_rounds" ? "No funding found" : "Funding unknown";
const fundChip = it => `<span class="chip">${esc(fundText(it))}</span>`;
const studioCountry = it => it.studio_country ? `<span class="ctry">${flag(it.studio_country)} ${esc(countryBare(it.studio_country))}</span>` : "";
const tagChips = (it, key, n) => (it.tags || []).filter(t => !NO_FUNDING_TAG.test(t)).slice(0, n).map(t => cap(tagLabel(t, key, it)))
  .map(x => `<span class="chip ${HOT.test(x) ? "hot" : ""}">${esc(x)}</span>`).join("");
const acts = it => { const sl = store.get("shortlist").has(it.id), ds = store.get("dismissed").has(it.id);
  return `<div class="acts"><button data-act="shortlist" data-id="${raw(it.id)}" class="${sl ? "on" : ""}" title="${sl ? "Remove from shortlist" : "Add to shortlist"}">${sl ? "★" : "☆"}</button><button data-act="dismissed" data-id="${raw(it.id)}" class="${ds ? "off" : ""}" title="${ds ? "Restore" : "Dismiss"}">${ds ? "↺" : "✕"}</button></div>`; };

const topbar = (left, right = `<a class="round" href="#/methodology" title="How it works">ⓘ</a>`) => `<div class="top">${left}${right}</div>`;
const brand = `<div class="brand"><div class="mark"></div>Radar</div>`;
const back = to => `<a class="round" href="${to}" title="Back">‹</a>`;
const footer = () => `<footer><a href="#/methodology">Sources and method</a></footer>`;

/* ---------- Digest ---------- */
function weeklyBlock() {
  if (D.weekly) return `<div class="read"><div class="h"><b>The week in a nutshell</b></div><p class="mine">${raw(D.weekly)}</p></div>`;
  const T = D.trend;
  if (T && T.current) return `<div class="read"><div class="h"><b>The week in a nutshell</b><span class="ai">AI summary</span></div><p>${esc(T.text)}</p>
    <details><summary>Written by AI on ${esc(when(T.generated_at))}. Caveats ›</summary><ul>${T.caveats.map(c => `<li>${esc(cap(c))}</li>`).join("")}</ul></details></div>`;
  return `<div class="read empty-read"><div class="h"><b>The week in a nutshell</b></div><p>Weekly read not written yet.</p></div>`;
}
function pickCard(p, i) {
  if (!p.id) return `<article class="pick unchosen"><div class="lev"><span>Pick ${i + 1}</span></div><p>Pick not chosen yet.</p></article>`;
  const hit = find(p.id);
  if (!hit) return `<div class="missing">Pick ${i + 1} (${raw(p.id)}) is not in any section today.</div>`;
  const [key, it] = hit, s = SECTIONS[key], h = headline(it);
  const chips = [fundChip(it), ...facts(it).map(x => `<span class="chip">${esc(x)}</span>`), tagChips(it, key, 3)].join("");
  const bbn = `<div class="bbn"><div><b>Bull case</b>${raw(p.bull || "Not written yet")}</div><div><b>Bear case</b>${raw(p.bear || "Not written yet")}</div><div><b>Next step</b>${raw(p.next || "Not written yet")}</div></div>`;
  const take = p.take
    ? `<div class="take written"><div class="k">My take</div><p>${raw(p.take)}</p>${bbn}</div>`
    : `<div class="take"><div class="k">✍︎ My take</div><p>Not written yet. Nothing is published without my own words.</p>${bbn}</div>`;
  return `<article class="pick" data-href="${href(key, it)}" style="--acc:${s.c}">
    <div class="lev"><span>${s.label}</span><span>${esc(cap(it.category))}</span></div>
    <div class="row">${icon(it)}<div class="ttl"><div class="n">${titleHtml(key, it)}</div>${STUDIO_FIRST.has(key) ? `<div class="o proof">${proof(it)}</div>` : `<div class="o">${studioLink(it, shortOwner(it.owner))}</div>`}</div>${ring(it)}</div>
    <div class="stat">${h ? `<div><div class="big num">${h.big}<span class="u">${h.u}</span></div><div class="sub">${esc(h.sub)}</div></div>` : "<div></div>"}<span class="fit num">Fit ${it.voodoo_fit}</span></div>
    <div class="chips">${chips}</div>
    <div class="why"><div class="k">Why it matters for Voodoo <span class="ai">AI summary</span></div><p>${esc(why(it.why_voodoo, it))}</p></div>
    ${take}
    <div class="foot-row">${acts(it)}<a class="src-btn" href="${raw(it.url)}" target="_blank" rel="noopener">See on ${esc(it.data_source)} ↗</a></div>
  </article>`;
}
function tile(key) {
  const s = SECTIONS[key], sec = D.sections[key]; if (!sec) return "";
  const top = sec.items[0], to = s.tab === "watch" ? `#/watch/${key}` : `#/s/${key}`;
  return `<a class="tile" href="${to}" style="--acc:${s.c}"><div class="bar"></div>
    <div class="t"><b>${s.label}</b><div class="s">${s.sub}</div>
      <div class="lead">${top ? `Top: ${esc(titleOf(key, top))}` : "No app reaches the minimum score today"}</div></div>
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
  <div class="picks">${picks.map(pickCard).join("")}</div>
  <div class="sh"><h2>On the radar today</h2><span class="meta">${total} apps in 5 sections</span></div>
  <div class="tiles">${Object.keys(SECTIONS).map(tile).join("")}</div>
  <div class="sh"><h2>Sources</h2><span class="meta">${clean_} of ${D.sources.length} read in full today</span></div>
  <div class="srcs">${D.sources.map(s => `<div class="src"><span class="dot ${!s.ok ? "ko" : s.partial_errors ? "warn" : ""}"></span>${esc(SRC_NAME[s.name] || s.name)}${s.count != null ? `<span class="c num">${n0(s.count)} apps</span>` : ""}${!s.ok ? `<span class="c">failed</span>` : s.partial_errors ? `<span class="c">some charts failed</span>` : ""}</div>`).join("")}</div>
  ${footer()}`;
}

/* ---------- Section list (Publishing, M&A, Social, Watch) ---------- */
const view = {cat:"all", showDismissed:false};
function card(key, it, dim, sel) {
  const h = headline(it);
  return `<article class="card ${dim ? "dim" : ""} ${sel ? "sel" : ""}" data-href="${href(key, it)}" style="--acc:${SECTIONS[key].c}">
    ${STUDIO_FIRST.has(key)
      ? `<div class="row">${icon(it)}<div class="ttl"><div class="n">${titleHtml(key, it)}</div><div class="o proof">${proof(it)}</div></div>${ring(it)}</div>
    <div class="meta"><span class="fit num">Fit ${it.voodoo_fit}</span></div>`
      : `<div class="row">${icon(it)}<div class="ttl"><div class="n">${titleHtml(key, it)}</div><div class="o">${studioLink(it, shortOwner(it.owner))}</div></div>${ring(it)}</div>
    <div class="meta"><span class="fit num">Fit ${it.voodoo_fit}</span>${h ? `<span><span class="hl num">${h.big}</span> ${h.u} ${esc(h.where)}</span>` : ""}</div>`}
    <div class="meta2">${esc(cap(it.category))}${it.studio_country ? `, ${studioCountry(it)}` : ""}</div>
    <div class="w">${esc(why(it.why_voodoo, it))}</div>
    <div class="bottom"><div class="chips">${[fundChip(it), ...facts(it).slice(0, 1).map(x => `<span class="chip">${esc(x)}</span>`), tagChips(it, key, 2)].join("")}</div>${acts(it)}</div>
  </article>`;
}
function sectionStatus(sec) {
  return `Updated ${when(D.generated_at)}`;
}
function section(key, watch, selected) {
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
  ${shown.length ? `<div class="grid">${shown.map(it => card(key, it, false, it.id === selected)).join("")}</div>` : `<div class="empty">${sec.items.length ? "Nothing here with this filter." : "No app reaches the minimum score today."}</div>`}
  ${hidden.length ? (view.showDismissed ? `<div class="grid">${hidden.map(it => card(key, it, true, it.id === selected)).join("")}</div>` + `<button class="linkbtn" data-toggle-dismissed>Hide dismissed</button>`
                                        : `<button class="linkbtn" data-toggle-dismissed>Show ${hidden.length} dismissed</button>`) : ""}
  ${footer()}`;
}

/* ---------- Detail ---------- */
function detail(key, id, inPanel) {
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

  return `${inPanel ? topbar(acts(it), `<a class="close-btn" href="${listBack}">Close</a>`) : topbar(back(listBack), acts(it))}
  <section class="d-hero" style="--acc:${s.c}">${icon(it)}<h1>${titleHtml(key, it)}</h1>
    ${studio ? `<div class="o">${proof(it)}</div>` : ""}
    ${alt.length ? `<div class="alt">${alt.map(esc).join("<br>")}</div>` : ""}
    ${studio ? "" : `<div class="o">${studioLink(it, it.owner)}</div>`}
    ${it.tagline ? `<p class="tagline">${esc(cap(it.tagline))}${it.tagline_is_ai ? ` <span class="ai">AI</span>` : ""}</p>` : ""}
    <div class="chips"><span class="chip hot">${s.label}</span><span class="chip">${esc(cap(it.category))}</span>${fundChip(it)}${tagChips(it, key, 4)}</div></section>

  <div class="scores" style="--acc:${s.c}">
    <div class="score">${ring(it)}<div><div class="lbl">Section score</div><div class="v num">${it.section_score}</div></div></div>
    <div class="score" style="--acc:var(--tx2)"><div class="ring num" style="--v:${it.voodoo_fit}"><b></b></div><div><div class="lbl">Voodoo Fit</div><div class="v num">${it.voodoo_fit}</div></div></div>
  </div>
  <p class="explain">${esc(SCORE_RULE[key])}<br>${esc(FIT_RULE)}</p>

  <div class="blk"><h3>Why it matters for Voodoo <span class="ai">AI summary</span></h3><p>${esc(why(it.why_voodoo, it))}</p></div>

  ${h ? `<div class="blk"><h3>Traction</h3>
    <div class="stat"><div class="big num">${h.big}<span class="u">${h.u}</span></div><div class="sub">${esc(h.sub)}</div></div>
    <div style="margin-top:14px">
    ${kv("Pace over the last few days", it.recent_ratings_per_day != null ? `${n1(it.recent_ratings_per_day)} ratings a day` : null)}
    ${kv("Ratings in the US, UK and France", it.ratings_us_gb_fr != null ? n0(it.ratings_us_gb_fr) : null)}
    ${kv("Released", it.age_days != null ? `${n0(it.age_days)} days ago` : null)}
    ${kv("Google Play installs", play ? esc(play.real_installs ? n0(play.real_installs) : play.installs) : pv ? n0(pv.real_installs) : null)}
    ${kv("Google Play ratings, worldwide", pv && pv.ratings_worldwide != null ? `${n0(pv.ratings_worldwide)}, ${n1(pv.ratings_per_day)} a day` : null)}
    ${gn ? `<div class="kv wide"><span>Typical young ${esc(gn.genre)} ${noun}</span><span>${n1(gn.genre_median)} ratings a day (median of ${gn.n} young ${esc(gn.genre)} ${noun}s); this ${noun}'s pace counts ×${gn.factor} in the score</span></div>` : ""}
    </div></div>` : ""}

  ${shares.length || local.length ? `<div class="blk bars" style="--acc:${s.c}"><h3>Where the ratings come from <span class="muted" style="text-transform:none;letter-spacing:0">${ts && ts.ratings ? `${n0(ts.ratings)} in total` : ""}</span></h3>
    ${shares.length ? shares.map(([c, p]) => `<div class="b"><div class="l"><span>${flag(c)} ${esc(cap(country(c).replace(/^the /, "")))}</span><span class="num">${p}%</span></div><div class="track"><div class="fill" style="width:${p}%"></div></div></div>`).join("")
                    : local.map(([c, n]) => kv(`${flag(c)} ${cap(country(c).replace(/^the /, ""))}`, `${n0(n)} ratings`)).join("")}
  </div>` : ""}

  ${rt || it.top_grossing ? `<div class="blk"><h3>Charts</h3>
    ${kv("Top-grossing", it.top_grossing ? esc(grossing(it.top_grossing)) : null)}
    ${rt ? kv("Biggest climb", `Up ${rt.best_gain} places in the ${esc(chartName(rt.best_chart))}, over ${n0(rt.interval_days)} days`) +
           kv("Climbing in", rt.countries_up.map(c => `${flag(c)} ${esc(countryBare(c))}`).join(", ") || null) +
           kv("New entry in", rt.entered.length ? esc(rt.entered.map(chartName).join(", ")) : null) : ""}
  </div>` : ""}

  ${parts.length ? `<div class="blk bars" style="--acc:${s.c}"><h3>How the section score is made</h3>
    ${parts.map(([k, p]) => `<div class="b"><div class="l"><span>${esc(PART_LABEL[k] || cap(k.replace(/_/g, " ")))}</span><span class="num">${p.value}</span></div>
      <div class="track"><div class="fill" style="width:${p.value}%"></div></div><div class="why2">${esc(cap(p.why))}</div></div>`).join("")}
  </div>` : ""}

  ${it.reason ? `<div class="blk"><h3>Why it is in ${esc(s.label)}</h3><p style="font-size:14px;color:var(--tx2)">${esc(cap(keysToLabels(it.reason)))}</p></div>` : ""}
  ${gr ? `<div class="blk"><h3>Ready for a global launch? <span class="ai">AI</span></h3><p style="font-size:14px"><b>${gr.level === "yes" ? "Yes" : gr.level === "no" ? "No" : esc(cap(gr.level))}.</b> <span style="color:var(--tx2)">${esc(cap(gr.why))}</span></p></div>` : ""}

  <div class="blk"><h3>Owner and funding</h3>
    ${kv("Owner", studioLink(it, it.owner))}
    ${kv("Website", it.studio_site ? `<a class="ext" href="${raw(it.studio_site)}" target="_blank" rel="noopener">${esc(siteDomain(it.studio_site))} ↗</a>` : null)}
    ${kv("App Store seller account", it.publisher && it.publisher !== it.owner ? esc(it.publisher) : null)}
    ${kv("Type", esc(OWNER_TYPE[it.owner_type] || it.owner_type))}
    ${kv("Size", it.publisher_scale ? esc(SCALE[it.publisher_scale] || cap(it.publisher_scale)) : null)}
    ${kv("Owner identified from", it.owner_basis ? esc(it.owner_basis) : null)}
    ${kv("Money raised", esc(fundText(it)))}
    ${kv("Deal size", it.ticket && it.ticket !== "unknown" ? esc(cap(it.ticket)) : null)}
    ${kv("Main investors", (it.key_investors || []).length ? esc(it.key_investors.join(", ")) : null)}
  </div>

  ${ar ? `<div class="blk"><h3>Automatic review <span class="verdict ${vCls}">${esc(vLabel)}</span></h3><p style="font-size:14px;color:var(--tx2)">${esc(cap(keysToLabels(ar.justification)))}</p>
    <p class="muted" style="font-size:12px;margin-top:8px"><span class="ai">AI review</span></p></div>` : ""}

  <div class="d-actions"><a class="primary" href="${raw(it.url)}" target="_blank" rel="noopener">See on ${esc(it.data_source)} ↗</a>
    ${play && play.url && it.source !== "googleplay" ? `<a class="ghost" href="${raw(play.url)}" target="_blank" rel="noopener">Google Play ↗</a>` : ""}</div>
  ${footer()}`;
}

/* ---------- Methodology: every figure below is from RELIABILITY.md and PROGRESS.md (8 Dec 2026) ---------- */
const M = {
  sources: [
    ["App Store charts", "Ranks in the top free and Games sub-genre charts, plus Social Networking, Photo & Video, Entertainment and Lifestyle, in 9 countries: US, UK, France, Türkiye, Vietnam, South Korea, Canada, Australia, Philippines. Top-grossing Games charts in 6 of them: US, UK, France, South Korea, Türkiye, Vietnam.", "Good, but Apple shows at most 100 apps per chart and has no Arcade sub-genre. Ranks are used as measured."],
    ["App Store data (public lookup)", "Ratings per country, release date, seller, the publisher's other apps.", "Good, with jitter: the same app showed 638 then 559 US ratings minutes apart. Pace is therefore measured on snapshots at least 2 days apart."],
    ["App Store product page", "Developer site, privacy policy, copyright line.", "Good. Used as evidence only: a company found there is marked as inferred, with the page as its source."],
    ["Google Play charts (unofficial)", "Ranks in top free games and 6 game sub-genres, Social, Dating and top-grossing games, in the same 9 countries.", "Repeatable: the same chart read twice gave the same order, 0 errors on 4 runs. An undocumented endpoint, so a failed chart is reported, never filled in."],
    ["Google Play listings", "Installs (public bucket and exact count), developer, release date.", "Kept with conditions: used only when the Play developer is linked to the App Store seller. Play ratings are worldwide, so the countries behind a Play-only game are unknown."],
    ["App Store reviews", "The latest customer reviews, to spot paid traction or cash-out complaints.", "Weak: often throttled. An empty read means unknown, never zero reviews."],
    ["Product Hunt, Show HN, BetaList", "Launch posts written by the makers.", "Good for what they are."],
    ["Funding rounds", "Rounds, amounts, dates and lead investors from a funding database for every section entrant, re-checked every 7 days. When the database has no matching company, the trade press (PocketGamer.biz, Mobilegamer.biz, GamesIndustry.biz) and the studio's own website are searched; an amount is kept only when the sentence stating it is found on the page, with the page's link and publication date. A hand-checked list (the funding database and the trade press) stays the reference where it exists.", "GamesIndustry.biz is read through its investment archive (since 2019) only. A studio's own site rarely mentions its investors, so \"found on its own site, no round\" is weaker evidence than a database profile without rounds. Amounts in euros or pounds are not converted."],
    ["AI", "One model classifies each app (category, lever). A larger model writes the \"why\" of section entrants and reviews it.", "The AI never produces a number. Rating counts cited in a \"why\" are checked against the exact input it was given (±6 % for rounding); a count not found is flagged on the card. Ranks, installs, amounts and dates are not checked automatically."],
  ],
  sections: [
    ["publishing", "Young games (released within 180 days) from an indie or small studio or a solo developer, with no real hit yet and less than $5M raised (or none known), judged ready for a global launch. Out: games with 10M+ Google Play installs (already scaled), paid traction or cash-out complaints. At most 2 Google Play-only games while their countries are unknown. Up to 5.", "Velocity 50%, chart climb 30%, category fit 20%. Minimum 50."],
    ["studios_to_watch", "Games that would qualify for Publishing but are not ready for a global launch (local language, culture or economy): real local execution worth following. Up to 10.", "Same score and minimum as Publishing."],
    ["ma", "An identified company (not a person) with a real hit: an app in a top-grossing Games chart (US, UK, France, South Korea, Türkiye, Vietnam), or more than 100,000 ratings on one game in the US, UK and France, or a self-publisher with a sourced hit of 10M+ installs and 3+ years of self-publishing. Up to 5.", "The Voodoo Fit recomputed with the best chart rank of the last 7 days and without the rank-trend bonus, so a studio does not enter or leave for a few chart places. It can differ from the Voodoo Fit shown next to it, which uses today's rank. Minimum 70."],
    ["relationships", "M&A targets that raised more than $50M in one round, or whose round was led by a strategic investor, in the last 12 months: to approach later.", "The Voodoo Fit recomputed with the best chart rank of the last 7 days and without the rank-trend bonus, so a studio does not enter or leave for a few chart places. It can differ from the Voodoo Fit shown next to it, which uses today's rank."],
    ["social", "Social and dating apps released within 3 years, from an identified owner, with a mobile app. Up to 3.", "Velocity 60%, category fit 40%. Minimum 50."],
  ],
  rules: [
    "An app lands in one section at most, and a section is never padded to reach its maximum.",
    "The owner must be identified (researched by hand, a solo developer, or a maker posting their own launch). Unidentified owners and entities in Singapore or Hong Kong stay out.",
    "Large known groups are market signals, never targets.",
    "Velocity is the pace of new ratings: the best of the US, UK and France combined or of a local App Store where the game charts. The US, UK and France pace is adjusted for the genre's typical pace; a local pace is not. For a Google Play-only game it is an estimate from installs a day, calibrated on games present on both stores, and labelled as such.",
    "Every entrant gets an automatic review by the AI. A rejection removes it; a hand review always wins. A rejection made by hand applies to every version of the same game (App Store and Google Play).",
    "Funding has three outcomes. Verified: an amount with its source (the funding database, or the article / page with its date). No round found: the company was found (in the funding database, in the trade press or on its own website) and no round was found anywhere. Unknown: nothing was found, a search failed, or the studio was not searched. Only \"no round found\" gives a funding tag: \"pre-funding, sign before VCs arrive\" (Publishing), \"no outside funding found\" (other sections), \"bootstrapped\" (mid-size publishers). Unknown is never read as unfunded. A round verified by hand always wins over the automatic search (a round with an undisclosed amount is shown as such, never as no funding).",
  ],
  fit: [["Momentum", "30%"], ["Category fit", "25%"], ["Monetization headroom", "20%"], ["Growth leverage", "15%"], ["Acquirability", "10%"]],
  limits: [
    "Ratings are counted in the US, UK and France, plus the local App Store of the charts where a game was found. A hit in another market can look small.",
    "Google Play ratings are worldwide: for a Google Play-only game, the countries behind its traction are unknown and its pace is an estimate.",
    "The owner of a Google Play-only game is its developer account, not researched by hand.",
    "The AI judgement \"ready for a global launch\" was wrong twice out of 7 checked, both times towards yes. Every entrant is reviewed for that reason.",
    "Fast rating growth can be bought with misleading ads (one game had 28 of 50 reviews about cash-out promises). Reviews are read before any outreach.",
    "Chart climbs need a snapshot at least 3 days old; until then the trend is unknown, not zero.",
    "Google Play is read through undocumented pages: if Google changes them, lookups fail and nothing is filled in.",
    "Velocity is not compared with each country's normal: a local pace (ratings a day on one local App Store) is used as measured, while the US, UK and France pace is adjusted for the genre. One local store usually has a higher median than the US, UK and France together (young games, 9 Dec: Canada 1.9, South Korea 1.1, Australia 1.1, Vietnam 1, Türkiye 0.8, Philippines 0.6 ratings a day, against 0.5), so local hits are favoured. France is part of the reference base (US, UK and France combined): an app rated almost only in France gets its full pace counted in that base, with no local comparison; a game charted in France can carry the tag \"local hit (FR)\" (only the US never can), but social apps get no such tag (Ghosted, 98 % of its ratings in France). Japan and India are not read (no chart, no storefront).",
  ],
  roadmap: [
    ["Ad activity", "Number of active ads per studio in a public ad library and how it changes, as a sign of user-acquisition growth.", "Measured counts only, with the date of each read. A studio with no ad library page is unknown, not 0."],
    ["Market estimates", "Download and revenue estimates from a market-intelligence provider.", "Only for the section entrants, always labelled as an estimate with the provider, never mixed unlabelled with store figures in a score."],
    ["Recall over the daily history", "A reference title counts as found if any daily snapshot since the start had it; add India to the countries read.", "Same two reference lists."],
    ["Cloud run", "The daily run no longer depends on a Mac being awake (hosted scheduler).", "API key in the host's secret store only; caches and snapshots kept between runs."],
  ],
};
// Recall and stability: every figure is read from data/recall.json and data/stability.json (ui/build.py).
const pct = v => v == null ? "n/a" : `${Math.round(v * 100)}%`;
const RECALL_GOAL = 0.6;   // objective set in PROGRESS.md
const LIST_LABEL = n => /press/.test(n) ? "trade press list" : /analytics/.test(n) ? "analytics list" : n;
function recallBlock() {
  const R = D.recall, fig = (v, l) => `<div class="m-fig"><div class="v num">${v}</div><div class="l">${esc(l)}</div></div>`;
  if (!R) return `<div class="sh"><h2>Recall</h2></div><div class="blk"><p>No recall measure in the last run.</p></div>`;
  const rate = R.n ? R.found / R.n : null, m = R.missed;
  const notes = [
    m.age ? `Age rule, applied on purpose (${m.age}): in a chart the radar reads, but older than its window (games 180 days, social apps 3 years).` : null,
    m.not_charting ? `Not in any chart the radar reads on the day of the run (${m.not_charting}): the lists cover June to December while the radar reads that day's charts, so earlier hits have left the top 100; others chart only in markets or charts it does not read (India, the top-paid chart, China).` : null,
    m.no_store ? `Not verifiable (${m.no_store}): no verified store link, left out of the measure.` : null,
    m.other ? `Other reasons (${m.other}).` : null,
  ].filter(Boolean);
  return `<div class="sh"><h2>Recall: ${pct(rate)}</h2></div>
  <p class="m-lead">${pct(rate)} of the reference titles on a store were found by the last run (${R.found} of ${R.n}), against an objective of ${pct(RECALL_GOAL)}. The radar reads one day's charts in 9 countries, while the reference lists cover six months and more markets.</p>
  <div class="m-figs">${fig(pct(rate), `of ${R.n} reference titles found (${R.found})`)}${R.lists.map(l => fig(pct(l.n ? l.found / l.n : null), `${LIST_LABEL(l.name)} (${l.found} of ${l.n})`)).join("")}</div>
  <div class="blk"><h3>How it is measured</h3>
    <p>Two reference lists were built by a research agent that never saw the radar's data, from sources the radar never uses to find apps: ${R.lists.map(l => `${l.total} titles from ${/press/.test(l.name) ? "the trade press" : /analytics/.test(l.name) ? "market-intelligence blogs" : esc(l.name)} (${l.n} on a store)`).join(" and ")}. A title is found when the radar read it on the day of the run. Measured ${esc(when(R.generated_at))}.</p></div>
  <div class="blk"><h3>Why the others are missed</h3>${notes.length ? `<ul class="m-list">${notes.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : "<p>None missed.</p>"}
    <p class="m-rel">"Placed in the section the press expected" measures agreement with the press, not errors, and is not independent: some hand reviews cite the same articles as the reference lists.</p></div>`;
}
function stabilityBlock() {
  const S = D.stability, fig = (v, l) => `<div class="m-fig"><div class="v num">${v}</div><div class="l">${esc(l)}</div></div>`;
  if (!S) return `<div class="sh"><h2>Stability</h2></div><div class="blk"><p>No stability measure yet.</p></div>`;
  const secs = Object.keys(SECTIONS).filter(k => S.sections[k]);
  return `<div class="sh"><h2>Stability</h2></div>
  <div class="m-figs">${fig(pct(S.mean_overlap), `average overlap of each section between consecutive runs (${S.runs} runs)`)}${secs.map(k => fig(pct(S.sections[k].mean), `${SECTIONS[k].label}, over ${S.sections[k].pairs} pairs of runs`)).join("")}</div>
  <div class="blk"><p>Every run is saved and compared with the previous one. Changes come from a rule change, a hand review, or an AI judgement that flipped; the AI result is now reused for 7 days while the app is unchanged. Target: at least 80% per section after a week of daily runs.</p></div>`;
}
function methodology() {
  const li = xs => `<ul class="m-list">${xs.map(x => `<li>${esc(x)}</li>`).join("")}</ul>`;
  const fig = (v, l) => `<div class="m-fig"><div class="v num">${v}</div><div class="l">${esc(l)}</div></div>`;
  return `${topbar(back("#/"), "")}
  <section class="hero"><div class="eyebrow">How it works</div><h1>Sources and method</h1>
    <p class="lede">What the radar reads, how an app gets into a section, how well it works and what it cannot see. Figures as of ${esc(when(D.generated_at))} (Paris time).</p></section>

  <div class="m-guard">
    <div><b>No made-up data.</b> Unknown stays unknown; nothing is estimated silently.</div>
    <div><b>Scores are computed in code.</b> The AI only classifies and writes sentences, and every AI sentence is labelled.</div>
    <div><b>My picks and takes are my own words.</b> Nothing is published without them.</div>
  </div>

  <div class="sh"><h2>What it reads</h2></div>
  <p class="m-note">To find apps, the radar reads only store charts and makers' launch posts. To check the funding of section entrants it also reads the trade press (PocketGamer.biz, Mobilegamer.biz, GamesIndustry.biz) and the studios' own websites; this does not find new apps, so it does not change the recall.</p>
  ${M.sources.map(([n, what, rel]) => `<details class="m-acc"><summary><span>${esc(n)}</span><span class="chev">›</span></summary>
    <p>${esc(what)}</p><p class="m-rel"><b>Reliability.</b> ${esc(rel)}</p></details>`).join("")}

  <div class="sh"><h2>How an app gets in</h2></div>
  ${M.sections.map(([k, rule, score]) => `<div class="blk m-sec" style="--acc:${SECTIONS[k].c}"><h3><span style="color:${SECTIONS[k].c}">${SECTIONS[k].label}</span></h3>
    <p>${esc(rule)}</p><p class="m-rel"><b>Section score.</b> ${esc(score)}</p></div>`).join("")}
  <div class="blk"><h3>For every section</h3>${li(M.rules)}</div>
  <div class="blk bars" style="--acc:var(--blue)"><h3>Voodoo Fit, 0 to 100</h3>
    ${M.fit.map(([l, w]) => `<div class="b"><div class="l"><span>${esc(l)}</span><span class="num">${w}</span></div><div class="track"><div class="fill" style="width:${parseInt(w) * 100 / 30}%"></div></div></div>`).join("")}
    <p class="m-rel" style="margin-top:12px">A missing part counts as n/a and the other weights are scaled up.</p></div>

  ${recallBlock()}
  ${stabilityBlock()}

  <div class="sh"><h2>Cost and speed</h2></div>
  ${(() => { const r = D.run || {};
    const day = when(r.finished_at || D.generated_at).split(" ");
    return `<div class="m-figs">${fig(r.seconds != null ? `${(r.seconds / 60).toFixed(1)} min` : "n/a", "duration of the last run")}${fig(r.llm_cost_usd != null ? `$${r.llm_cost_usd.toFixed(2)}` : "n/a", "AI cost of the last run")}${fig(`${day.slice(0, 3).join(" ")}<br>${day[3]}`, "last run finished, Paris time")}</div>`; })()}
  <div class="blk"><p>Read from the last run's own log, not typed in. The radar runs daily at 08:00. The AI classifies only new or changed apps, and writes a "why" only for a new entrant or after 7 days, so a day with few new apps costs much less than a day when many apps are classified again.</p></div>

  <div class="sh"><h2>Limits</h2></div>
  <div class="blk">${li(M.limits)}</div>

  <div class="sh"><h2>Roadmap v2</h2></div>
  ${M.roadmap.map(([n, what, rule]) => `<div class="blk"><h3>${esc(n)}</h3><p>${esc(what)}</p><p class="m-rel"><b>Rule.</b> ${esc(rule)}</p></div>`).join("")}
  <footer>Last updated ${esc(when(D.generated_at))} (Paris time).</footer>`;
}

/* ---------- router ---------- */
const scrolls = {};
let current = null;
const DESKTOP = window.matchMedia("(min-width: 1280px)");
const $panel = document.getElementById("panel");
function render(h) {
  const [a, b, c] = h.split("/");
  let html, tab, title, panel = "";
  if (a === "s" && SECTIONS[b]) { html = section(b, false); tab = SECTIONS[b].tab; title = SECTIONS[b].label; }
  else if (a === "watch") { const k = SECTIONS[b] && SECTIONS[b].tab === "watch" ? b : "studios_to_watch"; html = section(k, true); tab = "watch"; title = SECTIONS[k].label; }
  else if (a === "item") {
    const id = decodeURIComponent(c || ""), hit = find(id), k = hit ? (D.sections[b]?.items.some(i => i.id === id) ? b : hit[0]) : b;
    tab = SECTIONS[k] ? SECTIONS[k].tab : "digest"; title = hit && titleOf(k, hit[1]);
    if (DESKTOP.matches && hit) { html = section(k, SECTIONS[k].tab === "watch", id); panel = detail(k, id, true); }
    else html = detail(b, id);
  }
  else if (a === "methodology") { html = methodology(); tab = ""; title = "Sources and method"; }
  else { html = digest(); tab = "digest"; title = "Digest"; }
  $app.innerHTML = html;
  $app.className = "app" + (a === "methodology" ? " narrow" : "");
  const was = $panel.dataset.item;
  $panel.innerHTML = panel;
  document.body.classList.toggle("has-panel", !!panel);
  $panel.dataset.item = panel ? c : "";
  if (panel && was !== c) $panel.scrollTop = 0;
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
  if (card) { if (DESKTOP.matches) scrolls[card.dataset.href.slice(2)] = window.scrollY; location.hash = card.dataset.href; }
});
window.addEventListener("hashchange", route);
DESKTOP.addEventListener("change", () => rerender());
route();
})();
