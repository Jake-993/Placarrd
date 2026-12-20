/* Placarrd — overlay designer for Silo. No framework, no build step. */
"use strict";

// Same test as the phone @media blocks in app.css: narrow, or a touch screen held upright.
const PHONE_QUERY = "(max-width: 820px), (pointer: coarse) and (orientation: portrait) and (max-width: 1180px)";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k != null) el.append(k.nodeType ? k : document.createTextNode(k));
  return el;
};
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const uid = () => Math.random().toString(36).slice(2, 8);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const round = (v, d = 1) => Math.round(v * 10 ** d) / 10 ** d;

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body });
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.blob();
}

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast on" + (bad ? " bad" : "");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (t.className = "toast"), 2600);
}

/* ------------------------------------------------------------------ state */
const S = {
  cfg: null, meta: null, ovId: null, sel: null,
  source: "sample:series", mode: "edit", side: "rules", view: "designer", setSec: null,
  undo: [], dirty: false, library: null, libErrors: {}, libSel: null, override: {},
  tv: (() => { try { return localStorage.getItem("placarrd.tvPreview") === "1"; } catch { return false; } })(),
  autoSwitch: (() => { try { return localStorage.getItem("placarrd.autoSwitch") !== "0"; } catch { return true; } })(),
};
const cur = () => S.cfg.overlays.find((o) => o.id === S.ovId) || S.cfg.overlays[0];
const layers = () => cur().layers;
const selLayer = () => layers().find((l) => l.id === S.sel);
const fieldMeta = (k) => S.meta.fields.find((f) => f.key === k);
const srcRow = () => (S.library || []).find((r) => r.content_id === S.source);

function markDirty() { S.dirty = true; $("#dirty").classList.add("on"); }
function snapshot() {
  S.undo.push({ ov: S.ovId, overlays: JSON.stringify(S.cfg.overlays) });
  if (S.undo.length > 80) S.undo.shift();
}
function undo() {
  const last = S.undo.pop();
  if (!last) return;
  S.cfg.overlays = JSON.parse(last.overlays);
  S.ovId = last.ov;
  if (!selLayer()) S.sel = null;
  markDirty(); drawAll();
}

/* ------------------------------------------------------------- templating
   Mirrors app/templating.py so the editor and the server agree. */
const MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"];
const WD = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
const num = (v) => (v === null || v === undefined || v === "" || typeof v === "boolean" || typeof v === "object" || isNaN(Number(v)) ? null : Number(v));
function plain(v) {
  if (v === true) return "yes";
  if (v === false) return "no";
  if (Array.isArray(v)) return v.join(", ");
  return v == null ? "" : String(v);
}
function fmtValue(v, name, args, kind) {
  if (name === "default") return v !== null && v !== undefined && v !== "" && !(Array.isArray(v) && !v.length) ? plain(v) : args[0] || "";
  if (v === null || v === undefined || v === "") return "";
  const n = num(v);
  if (name === "when") {
    if (n === null) return "";
    const d = kind === "days_ago" ? -Math.trunc(n) : Math.trunc(n);
    return d === 0 ? "today" : d === 1 ? "tomorrow" : d === -1 ? "yesterday" : d > 0 ? `in ${d} days` : `${-d} days ago`;
  }
  if (name === "recent") {
    if (n === null) return "";
    const d = kind === "days_ago" ? -Math.trunc(n) : Math.trunc(n), a = Math.abs(d);
    return d === 0 ? "today" : a === 1 ? (d > 0 ? "tomorrow" : "yesterday") : a <= 7 ? "this week" : a <= 31 ? "this month" : d > 0 ? `in ${d} days` : `${a} days ago`;
  }
  if (["date", "date_long", "month", "weekday", "day"].includes(name)) {
    if (n === null) return "";
    const dt = new Date();
    dt.setDate(dt.getDate() + (kind === "days_ago" ? -Math.trunc(n) : Math.trunc(n)));
    return { date: `${WD[dt.getDay()]} ${dt.getDate()} ${MONTHS[dt.getMonth()].slice(0, 3)}`, date_long: `${dt.getDate()} ${MONTHS[dt.getMonth()]}`,
      month: `${MONTHS[dt.getMonth()]} ${dt.getFullYear()}`, weekday: WD[dt.getDay()], day: String(dt.getDate()) }[name];
  }
  if (name === "plural") {
    const [one, many] = args.length >= 2 ? args : ["", args[0] || "s"];
    return n === 1 ? one : many;
  }
  if (name === "ordinal" && n !== null) {
    const i = Math.trunc(n), m = i % 100;
    return i + (m >= 10 && m <= 20 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[i % 10] || "th");
  }
  if (name === "pad" && n !== null) return String(Math.trunc(n)).padStart(Number(args[0] || 2), "0");
  if (name === "join" && Array.isArray(v)) return v.join(args.length ? args.join(":") : ", ");
  if (name === "first" && Array.isArray(v)) return v.length ? String(v[0]) : "";
  return plain(v);
}
function fill(text, fields) {
  return (text || "").replace(/\{([a-z0-9_.]+)((?:\|[^}|]*)*)\}/g, (m, key, chain) => {
    if (!(key in fields) && !(key in S.meta.types)) return m; // unknown name: leave visible
    let out = fields[key] ?? null;
    if (!chain) return plain(out);
    for (const part of chain.split("|").slice(1)) {
      const [name, ...args] = part.split(":");
      out = fmtValue(out, name.trim(), args, S.meta.types[key] || "");
    }
    return out;
  });
}

/* ----------------------------------------------------------- conditions */
const norm = (v) => plain(v).trim().toLowerCase();
function check(c, f) {
  const v = f[c.field], t = c.value ?? "";
  const empty = v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length);
  if (c.op === "exists") return !empty;
  if (c.op === "missing") return empty;
  if (c.op === "true") return v === true || ["true", "yes", "1"].includes(norm(v));
  if (c.op === "false") return !(v === true || ["true", "yes", "1"].includes(norm(v)));
  if (v === null || v === undefined || v === "") return c.op === "not_contains" || c.op === "ne";
  if (c.op === "contains" || c.op === "not_contains") {
    const hay = Array.isArray(v) ? v.map(norm) : [norm(v)];
    const needles = String(t).split(",").map(norm).filter(Boolean);
    const hit = needles.some((n) => hay.some((h) => (Array.isArray(v) ? n === h : h.includes(n))));
    return c.op === "contains" ? hit : !hit;
  }
  if (c.op === "one_of") {
    const opts = String(t).split(",").map(norm);
    return (Array.isArray(v) ? v.map(norm) : [norm(v)]).some((x) => opts.includes(x));
  }
  const a = num(v), b = num(t);
  if (c.op === "between") { const lo = num(t), hi = num(c.value2); return a !== null && lo !== null && hi !== null && a >= lo && a <= hi; }
  if (a !== null && b !== null) return { lte: a <= b, gte: a >= b, lt: a < b, gt: a > b, eq: a === b, ne: a !== b }[c.op] || false;
  return { eq: norm(v) === norm(t), ne: norm(v) !== norm(t) }[c.op] || false;
}
/* ---- active dates: part of the year, mirrors templating.py (in_season) */
const DAY_RE = /^\s*(?:(\d{1,2})-(\d{1,2})|easter\s*(?:([+-])\s*(\d{1,2}))?)\s*$/i;
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function easter(y) { // Western Easter Sunday as [month, day]
  const a = y % 19, b = Math.floor(y / 100), c = y % 100, d = Math.floor(b / 4), e = b % 4;
  const g = Math.floor((b - Math.floor((b + 8) / 25) + 1) / 3), hh = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4), k = c % 4, l = (32 + 2 * e + 2 * i - hh - k) % 7, m = Math.floor((a + 11 * hh + 22 * l) / 451);
  const n = hh + l - 7 * m + 114;
  return [Math.floor(n / 31), (n % 31) + 1];
}
function parseDay(t) {
  const m = DAY_RE.exec(String(t ?? ""));
  if (!m) return null;
  if (m[1]) {
    const mo = +m[1], d = +m[2], max = mo === 2 ? 29 : [4, 6, 9, 11].includes(mo) ? 30 : 31;
    return mo >= 1 && mo <= 12 && d >= 1 && d <= max ? `${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}` : null;
  }
  const n = +(m[4] || 0);
  return n > 60 ? null : n ? `easter${m[3]}${n}` : "easter";
}
function dayMD(day, y) {
  if (day.startsWith("easter")) {
    const [mo, d] = easter(y), t = new Date(Date.UTC(y, mo - 1, d + Number(day.slice(6) || 0)));
    return [t.getUTCMonth() + 1, t.getUTCDate()];
  }
  return day.split("-").map(Number);
}
/* today in the server's time zone, as [year, month, day] */
function todayParts() {
  let tz = (typeof S !== "undefined" && S.cfg && S.cfg.timezone) || undefined;
  try { new Intl.DateTimeFormat("en-CA", { timeZone: tz }); } catch { tz = undefined; }
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()).split("-").map(Number);
}
function inSeason(w, today) {
  if (!w || (typeof w === "object" && !Object.keys(w).length)) return true;
  if (typeof w !== "object") return false;
  const a0 = parseDay(w.from), b0 = parseDay(w.to);
  if (!a0 || !b0) return false;
  const [y, mo, d] = today || todayParts();
  const key = ([m, dd]) => m * 100 + dd, t = mo * 100 + d, a = key(dayMD(a0, y)), b = key(dayMD(b0, y));
  return a <= b ? a <= t && t <= b : t >= a || t <= b;
}
const hasActive = (ov) => !!ov.active && (typeof ov.active !== "object" || Object.keys(ov.active).length > 0);
function dayLabel(day) {
  const p = parseDay(day);
  if (!p) return "?";
  if (p.startsWith("easter")) {
    const n = Number(p.slice(6) || 0);
    return { 0: "Easter Sunday", "-2": "Good Friday", "-1": "Holy Saturday", 1: "Easter Monday" }[n]
      || `${Math.abs(n)} days ${n > 0 ? "after" : "before"} Easter`;
  }
  const [mo, d] = p.split("-").map(Number);
  return `${d} ${MON[mo - 1]}`;
}
const activeLabel = (w) => `${dayLabel(w.from)} – ${dayLabel(w.to)}`;
function matches(ov, f, kind, today) {
  if (ov.applies !== "both" && ov.applies !== kind) return false;
  if (hasActive(ov) && !inSeason(ov.active, today)) return false;
  const cs = (ov.conditions || []).filter((c) => c.field);
  if (!cs.length) return hasActive(ov); // dates alone are enough; with neither, a new blank overlay stays off
  const r = cs.map((c) => check(c, f));
  return ov.match === "any" ? r.some(Boolean) : r.every(Boolean);
}
/* set to show together, even in the same slot (either side can list the other) */
const paired = (a, b) => (a.show_with || []).includes(b.id) || (b.show_with || []).includes(a.id);
function choose(f, kind) {
  const taken = new Map(), out = [];
  for (const ov of S.cfg.overlays) {
    if (!ov.enabled) continue;
    const slot = (ov.slot || "Main").trim().toLowerCase();
    const there = taken.get(slot) || [];
    if (there.length && !paired(ov, there[0])) continue; // joins only if linked to the slot's winner
    if (matches(ov, f, kind)) { taken.set(slot, [...there, ov]); out.push(ov); }
  }
  return out;
}

/* fields this overlay refers to, in text or rules */
function usedFields(ov) {
  const keys = new Set();
  for (const l of ov.layers) if (l.type === "text") for (const m of (l.text || "").matchAll(/\{([a-z0-9_.]+)/g)) keys.add(m[1]);
  for (const c of ov.conditions || []) if (c.field) keys.add(c.field);
  return [...keys].filter((k) => S.meta.types[k]);
}
/* values used to preview: real data for a library title, else samples */
function previewFields() {
  const ov = cur();
  const row = srcRow();
  let base;
  if (row) base = { ...row.fields };
  else {
    // samples only carry the values this overlay uses, so unrelated overlays don't pile on
    base = { "silo.title": S.source === "sample:movie" ? "Saltwater" : "Descent", "silo.type": previewKind() };
    for (const k of usedFields(ov)) base[k] = S.meta.samples[k];
    for (const c of ov.conditions || []) if (c.field) base[c.field] = satisfying(c, base[c.field]);
    Object.assign(base, ov.sample || {});
  }
  return { ...base, ...(S.override[S.source] || {}) };
}
/* a sample value that passes this condition, so sample previews show the overlay as it will look */
function satisfying(c, fallback) {
  const n = num(c.value), t = S.meta.types[c.field];
  const first = String(c.value ?? "").split(",")[0].trim();
  switch (c.op) {
    case "lte": return n ?? fallback;
    case "lt": return n !== null ? n - 1 : fallback;
    case "gte": return n ?? fallback;
    case "gt": return n !== null ? n + 1 : fallback;
    case "between": return n ?? fallback;
    case "eq": return t === "number" || t?.startsWith("days") ? n ?? fallback : c.value;
    case "one_of": return t === "list" ? [first] : first;
    case "contains": return t === "list" ? [first] : first || fallback;
    case "not_contains": return t === "list" ? [] : "";
    case "missing": return null;
    case "true": return true;
    case "false": return false;
    default: return fallback;
  }
}
const previewKind = () => (srcRow() ? srcRow().kind : S.source === "sample:movie" ? "movie" : "series");
/* ---------------------------------------------------- text measurement */
const CAP = { inter: 0.727, narrow: 0.716 };
const mctx = document.createElement("canvas").getContext("2d");
function fontCss(l, size) {
  return l.font === "narrow" ? `700 ${size}px PNarrow` : `${l.font_weight || 800} ${size}px PInter`;
}
function measure(text, l, size) {
  mctx.font = fontCss(l, size);
  let w = 0;
  for (const ch of text) w += mctx.measureText(ch).width;
  const tr = ((l.letter_spacing || 0) * size) / 1000;
  return w + tr * Math.max(0, [...text].length - 1);
}
function textLayout(l, v) {
  let text = l.prefilled ? String(l.text || "") : fill(l.text, v);
  if (l.uppercase !== false) text = text.toUpperCase();
  let size = Number(l.font_size) || 60;
  if (l.fit !== false) {
    const avail = Math.max(10, l.w - 2 * (l.padding || 0));
    for (let i = 0; i < 40; i++) {
      const w = measure(text, l, size);
      if (w <= avail || size <= 8) break;
      size *= Math.max(0.6, (avail / w) * 0.995);
    }
  }
  const tw = measure(text, l, size);
  const pad = l.padding || 0;
  const x = l.align === "left" ? l.x + pad : l.align === "right" ? l.x + l.w - pad - tw : l.x + (l.w - tw) / 2;
  const base = l.y + l.h / 2 + ((CAP[l.font] || 0.72) * size) / 2;
  return { text, size, x, base, tracking: ((l.letter_spacing || 0) * size) / 1000 };
}

/* ------------------------------------------------------------- rendering */
const N = (x, d = 0) => (Number.isFinite(Number(x)) ? Number(x) : d);
const COLOR = (c) => (/^#[0-9a-fA-F]{3,8}$/.test(String(c || "")) ? c : "#000000");
/* everything here can come from a shared file, so numbers are forced to numbers and colours to hex */
function safeLayer(l) {
  return { ...l, id: String(l.id || "").replace(/[^A-Za-z0-9_-]/g, ""), x: N(l.x), y: N(l.y), w: Math.max(0, N(l.w, 100)), h: Math.max(0, N(l.h, 100)),
    rotation: N(l.rotation), opacity: Math.min(1, Math.max(0, N(l.opacity, 1))), radius: Math.max(0, N(l.radius)), stroke_width: Math.max(0, N(l.stroke_width)),
    from_opacity: N(l.from_opacity), to_opacity: N(l.to_opacity, 0.85), font_size: Math.max(1, N(l.font_size, 60)), letter_spacing: N(l.letter_spacing),
    padding: N(l.padding), font_weight: N(l.font_weight, 800), fill: COLOR(l.fill), stroke: COLOR(l.stroke), color: COLOR(l.color),
    _src: /^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(String(l._src || "")) ? l._src : undefined };
}
function layerSVG(raw, v, live = true) {
  if (raw.visible === false || raw.type === "border") return ""; // drawn by borderSVG, under everything
  const l = safeLayer(raw);
  const cx = l.x + l.w / 2, cy = l.y + l.h / 2;
  const tf = l.rotation ? ` transform="rotate(${l.rotation} ${cx} ${cy})"` : "";
  const op = l.opacity ?? 1;
  let body = "", defs = "";
  if (l.type === "rect") {
    const r = Math.min(l.radius || 0, l.w / 2, l.h / 2);
    const st = l.stroke_width > 0 ? ` stroke="${l.stroke}" stroke-width="${l.stroke_width}"` : "";
    body = `<rect x="${l.x}" y="${l.y}" width="${l.w}" height="${l.h}" rx="${r}" fill="${l.fill_enabled === false ? "none" : l.fill}"${st}/>`;
  } else if (l.type === "ellipse") {
    const st = l.stroke_width > 0 ? ` stroke="${l.stroke}" stroke-width="${l.stroke_width}"` : "";
    body = `<ellipse cx="${cx}" cy="${cy}" rx="${l.w / 2}" ry="${l.h / 2}" fill="${l.fill_enabled === false ? "none" : l.fill}"${st}/>`;
  } else if (l.type === "image") {
    if (!l.asset) body = `<rect x="${l.x}" y="${l.y}" width="${l.w}" height="${l.h}" fill="none" stroke="#e3a33c" stroke-dasharray="8 6" stroke-width="2"/>`;
    else body = `<image href="${l._src ? esc(l._src) : "/api/assets/" + encodeURIComponent(l.asset)}" x="${l.x}" y="${l.y}" width="${l.w}" height="${l.h}" preserveAspectRatio="${l.fit_mode === "stretch" ? "none" : "xMidYMid meet"}"/>`;
  } else if (l.type === "gradient") {
    const hz = l.direction === "horizontal";
    defs = `<linearGradient id="g${l.id}" x1="0" y1="0" x2="${hz ? 1 : 0}" y2="${hz ? 0 : 1}"><stop offset="0" stop-color="${l.fill}" stop-opacity="${l.from_opacity ?? 0}"/><stop offset="1" stop-color="${l.fill}" stop-opacity="${l.to_opacity ?? 0.85}"/></linearGradient>`;
    body = `<rect x="${l.x}" y="${l.y}" width="${l.w}" height="${l.h}" fill="url(#g${l.id})"/>`;
  } else if (l.type === "text") {
    const t = textLayout(l, v);
    const fam = l.font === "narrow" ? "PNarrow" : "PInter";
    const wt = l.font === "narrow" ? 700 : l.font_weight || 800;
    body = `<text x="${t.x}" y="${t.base}" font-family="${fam}" font-weight="${wt}" font-size="${t.size}" letter-spacing="${t.tracking}" fill="${l.color}" style="font-kerning:none;white-space:pre">${esc(t.text)}</text>`;
  }
  if (!live) return { defs, g: `<g opacity="${op}"${tf} style="pointer-events:none">${body}</g>` };
  return { defs, g: `<g data-id="${l.id}" opacity="${op}"${tf}><rect class="hit" x="${l.x}" y="${l.y}" width="${l.w}" height="${l.h}" fill="transparent"/>${body}</g>` };
}

/* ---------------------------------------------------------------- border
   A frame round a smaller poster with a text box above and below it; mirrors the border code in render.py */
const BORDER_TEXT = { font: "narrow", font_weight: 700, font_size: 100, color: "#F2EDE4", align: "center", uppercase: true, letter_spacing: 10, line_gap: 0.3, padding: 36 };
const HEX6 = (c, d) => (/^#[0-9a-fA-F]{6}$/.test(String(c || "")) ? String(c).toUpperCase() : d);
const clampN = (v, lo, hi, d) => Math.min(hi, Math.max(lo, N(v, d)));
function borderSection(raw) {
  raw = raw && typeof raw === "object" ? raw : {};
  const sec = { ...BORDER_TEXT };
  for (const k of Object.keys(BORDER_TEXT)) if (k in raw) sec[k] = raw[k];
  sec.text = String(raw.text || "");
  sec.font = ["inter", "narrow"].includes(sec.font) ? sec.font : "narrow";
  sec.font_weight = N(sec.font_weight, 700);
  sec.font_size = clampN(sec.font_size, 8, 400, 100);
  sec.color = HEX6(sec.color, "#F2EDE4");
  sec.align = ["left", "center", "right"].includes(sec.align) ? sec.align : "center";
  sec.uppercase = sec.uppercase !== false;
  sec.letter_spacing = N(sec.letter_spacing, 10);
  sec.line_gap = clampN(sec.line_gap, 0, 3, 0.3);
  sec.padding = clampN(sec.padding, 0, 300, 36);
  sec.lines = (Array.isArray(raw.lines) ? raw.lines : []).map((ln) => (ln && typeof ln === "object"
    ? { color: HEX6(ln.color, sec.color), size: clampN(ln.size, 8, 400, sec.font_size) } : { color: sec.color, size: sec.font_size }));
  return sec;
}
function mergeBorders(ls) {
  const bs = ls.filter((l) => l && l.type === "border" && l.visible !== false);
  if (!bs.length) return null;
  const top = bs[bs.length - 1];
  const out = { id: top.id, fill: HEX6(top.fill, "#0E0D0C"), thickness: clampN(top.thickness, 0, 200, 30), radius: clampN(top.radius, 0, 200, 0) };
  for (const side of ["top", "bottom"]) {
    const have = bs.filter((b) => b[side] && typeof b[side] === "object" && String(b[side].text || "").trim());
    out[side] = borderSection((have.length ? have[have.length - 1] : top)[side]);
  }
  return out;
}
function borderLayout(b, v) {
  const t = b.thickness, texts = {}, heights = {};
  for (const side of ["top", "bottom"]) {
    const sec = b[side];
    const filled = fill(sec.text, v).replace(/\r/g, "");
    if (!filled.trim()) { texts[side] = []; heights[side] = t; continue; }
    const lines = filled.split("\n");
    while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    const cap = CAP[sec.font] || 0.72;
    const rows = lines.map((text, i) => {
      const st = sec.lines[i] || { color: sec.color, size: sec.font_size };
      return [text.replace(/[\x00-\x1f]/g, " "), st.size, st.color];
    });
    const body = rows.reduce((a, r) => a + cap * r[1], 0) + rows.slice(1).reduce((a, r) => a + sec.line_gap * r[1], 0);
    texts[side] = rows; heights[side] = Math.max(t, body + 2 * sec.padding);
  }
  let scale = 1;
  if (heights.top + heights.bottom > 750) scale = 750 / (heights.top + heights.bottom);
  const topH = heights.top * scale, botH = heights.bottom * scale;
  const winW = 1000 - 2 * t, winH = 1500 - topH - botH;
  const pw = Math.max(1, Math.min(winW, (winH * 2) / 3)), ph = pw * 1.5;
  const px = (1000 - pw) / 2, py = topH + (winH - ph) / 2;
  const out = [];
  for (const [side, y0, y1] of [["top", 0, py], ["bottom", py + ph, 1500]]) {
    const rows = texts[side], sec = b[side];
    if (!rows.length) continue;
    const cap = CAP[sec.font] || 0.72;
    const body = rows.reduce((a, r) => a + cap * r[1] * scale, 0) + rows.slice(1).reduce((a, r) => a + sec.line_gap * r[1] * scale, 0);
    let y = y0 + (y1 - y0 - body) / 2;
    const inset = Math.max(t, 30);
    rows.forEach(([text, size0, colour], i) => {
      const size = size0 * scale;
      if (i) y += sec.line_gap * size;
      if (text.trim()) out.push({ id: `${b.id}-${side}-${i}`, type: "text", x: inset, y, w: 1000 - 2 * inset, h: cap * size, text, font: sec.font,
        font_weight: sec.font_weight, font_size: size, letter_spacing: sec.letter_spacing, color: colour, align: sec.align,
        uppercase: sec.uppercase, fit: true, padding: 0, rotation: 0, opacity: 1, visible: true, prefilled: true });
      y += cap * size;
    });
  }
  return { poster: [px, py, pw, ph], texts: out };
}
/* the frame, the poster inside it and its text, drawn under every other layer. liveId: the border layer
   that a click on the frame selects (one of the overlay being edited), or null */
function borderSVG(ls, v, href, liveId) {
  const b = mergeBorders(ls);
  if (!b) return null;
  const lay = borderLayout(b, v);
  const [px, py, pw, ph] = lay.poster;
  const r = Math.min(b.radius, pw / 2, ph / 2);
  const cid = "bclip" + (liveId || "m") + Math.random().toString(36).slice(2, 7);
  const defs = `<clipPath id="${cid}"><rect x="${px}" y="${py}" width="${pw}" height="${ph}" rx="${r}"/></clipPath>`;
  const texts = lay.texts.map((l) => layerSVG(l, v, false)).filter(Boolean);
  const hit = liveId ? ` data-id="${esc(liveId)}"` : ` style="pointer-events:none"`;
  const g = `<g${hit}><rect x="0" y="0" width="1000" height="1500" fill="${b.fill}"/>` +
    `<image href="${esc(href)}" x="${px}" y="${py}" width="${pw}" height="${ph}" preserveAspectRatio="xMidYMid slice" clip-path="url(#${cid})" style="pointer-events:none"/>` +
    `${texts.map((p) => p.g).join("")}</g>`;
  return { defs: defs + texts.map((p) => p.defs).join(""), g };
}

/* shapes set to hug a label shrink to that label's text; mirrors hug_layers in render.py */
function hugged(ls, v) {
  const texts = Object.fromEntries(ls.filter((l) => l.type === "text").map((l) => [l.id, l]));
  const box = {};
  return ls.map((raw) => {
    const t = (raw.type === "rect" || raw.type === "ellipse") && raw.hug && texts[raw.hug];
    if (!t) return raw;
    const tl = textLayout(safeLayer(t), v);
    if (!tl.text.trim()) return { ...raw, visible: false };
    const st = safeLayer(t), r = safeLayer(raw);
    const w = Math.min(r.w, measure(tl.text, st, tl.size) + 2 * (st.padding || 0));
    const x = st.align === "left" ? st.x : st.align === "right" ? st.x + st.w - w : st.x + (st.w - w) / 2;
    box[t.id] = { x, w: w + 0.5 }; // the label's own box (and click area) shrinks with it; it draws the same
    return { ...raw, x, w };
  }).map((l) => (box[l.id] && l.type === "text" ? { ...l, ...box[l.id] } : l));
}
/* the overlays drawn together for this preview, bottom first: this one and the ones ticked under Shows with */
const sameSlot = (a, b) => (a.slot || "Main").trim().toLowerCase() === (b.slot || "Main").trim().toLowerCase();
function stackFor() {
  const me = cur();
  const all = [...S.cfg.overlays.filter((o) => o.id !== me.id && o.enabled !== false && paired(o, me)), me];
  all.sort((a, b) => S.cfg.overlays.indexOf(b) - S.cfg.overlays.indexOf(a));
  return all;
}
function drawCanvas() {
  const v = previewFields();
  const me = cur();
  const stack = stackFor(v);
  const parts = stack.flatMap((o) => hugged(o.layers, v).map((l) => layerSVG(l, v, o.id === me.id))).filter(Boolean);
  const mine = (me.layers || []).filter((l) => l.type === "border" && l.visible !== false);
  const frame = borderSVG(stack.flatMap((o) => o.layers || []), v, `/api/poster/${encodeURIComponent(S.source)}`, mine.length ? mine[mine.length - 1].id : null);
  if (frame) parts.unshift(frame);
  $("#svg").innerHTML = `<defs>${parts.map((p) => p.defs).join("")}</defs>${parts.map((p) => p.g).join("")}`;
  drawUI();
  drawMatch();
  drawTV();
  if (S.mode === "exact") queueExact();
}

/* ------------------------------------------------------------ TV preview
   A poster on a TV home screen sits in a row of six or seven, about 240 px wide on a 1080p screen, seen from
   across the room. From a desk that looks about as big as a 120 px card here. Text under ~50 canvas units
   (~12 px on the TV) is too small to read there; mirrors readability() in render.py. */
const TV_MIN_FONT = 50, TV_CARD_PX = 240;
function tvReadability() {
  const v = previewFields();
  const ls = cur().layers || [];
  const texts = [];
  const b = mergeBorders(ls);
  if (b) texts.push(...borderLayout(b, v).texts.map((t) => ({ ...t, pick: b.id })));
  texts.push(...ls.filter((l) => l.type === "text" && l.visible !== false));
  return texts.map((raw) => {
    const l = safeLayer(raw);
    if (l.w <= 0 || l.h <= 0) return null;
    const t = textLayout(l, v);
    if (!t.text.trim()) return null;
    return { id: raw.pick || raw.id, text: t.text.trim(), size: t.size, ok: t.size >= TV_MIN_FONT };
  }).filter(Boolean);
}
function tvNeighbours() {
  const lib = (S.library || []).filter((r) => r.content_id !== S.source);
  const ids = lib.length ? lib.slice(0, 6).map((r) => r.content_id) : ["sample:movie", "sample:series"].filter((x) => x !== S.source);
  return Array.from({ length: 4 }, (_, i) => ids[i % ids.length]);
}
let tvNbKey = "";
function drawTV() {
  const small = tvReadability().filter((t) => !t.ok);
  const dot = $("#tvDot");
  dot.classList.toggle("on", small.length > 0);
  $("#tvToggle").title = small.length ? `Some text is too small to read on a TV: ${small.map((t) => t.text).join(", ")}`
    : "See the poster at the size it shows on a TV across the room, and check its text is readable there";
  $("#tvStrip").hidden = !S.tv;
  if (!S.tv) return;
  const row = $("#tvRow");
  const nb = tvNeighbours();
  if (tvNbKey !== nb.join("|") + S.source || !row.children.length) {
    tvNbKey = nb.join("|") + S.source;
    const card = (id) => h("div", { class: "tv-card" }, h("img", { alt: "", loading: "lazy", src: `/api/poster/${encodeURIComponent(id)}?w=300` }));
    const focus = h("div", { class: "tv-card focus", id: "tvFocus" });
    row.replaceChildren(card(nb[0]), card(nb[1]), focus, card(nb[2]), card(nb[3]));
  }
  const focus = $("#tvFocus");
  if (S.mode === "exact" && $("#exactImg").getAttribute("src")) {
    focus.replaceChildren(h("img", { alt: "", src: $("#exactImg").src }));
  } else {
    // the same drawing as the big canvas, with its gradient and clip ids renamed so the two don't share them
    const svg = $("#svg").innerHTML.replace(/\bid="/g, 'id="tv-').replace(/url\(#/g, "url(#tv-").replace(/ data-id="[^"]*"/g, "");
    focus.innerHTML = `<img alt="" src="${esc($("#posterImg").getAttribute("src") || "")}"><svg viewBox="0 0 1000 1500" preserveAspectRatio="none">${svg}</svg>`;
  }
  const note = $("#tvNote");
  const px = (n) => Math.round((n * TV_CARD_PX) / 1000);
  if (!small.length) {
    note.className = "tv-note ok";
    note.replaceChildren(h("b", {}, "Readable on a TV."), h("span", {}, tvReadability().length ? " All text is big enough to read from across the room." : " This overlay has no text to check."));
    return;
  }
  note.className = "tv-note warn";
  note.replaceChildren(h("b", {}, "Too small to read on a TV:"),
    h("ul", {}, small.map((t) => h("li", {}, h("button", { type: "button", class: "linkish", title: "Select this layer",
      onclick: () => { S.sel = t.id; setSide("design"); drawAll(); } }, t.text), ` ${Math.round(t.size)} (about ${px(t.size)} px on the TV)`))),
    h("span", {}, `Aim for ${TV_MIN_FONT} or more; headlines read best around 100. Shorten the text or widen its box if it's shrinking to fit.`));
}

let guides = [];
function drawUI() {
  const ui = $("#ui");
  const l = selLayer() && safeLayer(selLayer());
  const k = 1000 / ($("#svg").getBoundingClientRect().width || 1000); // canvas units per screen px
  let out = guides.map((g) => g.axis === "x"
    ? `<line x1="${g.at}" y1="-2000" x2="${g.at}" y2="3500" stroke="#e3a33c" stroke-width="${k}" stroke-dasharray="${4 * k} ${3 * k}"/>`
    : `<line x1="-2000" y1="${g.at}" x2="3000" y2="${g.at}" stroke="#e3a33c" stroke-width="${k}" stroke-dasharray="${4 * k} ${3 * k}"/>`).join("");
  if (l && l.visible !== false && l.type === "border") {
    out += `<rect x="${k}" y="${k}" width="${1000 - 2 * k}" height="${1500 - 2 * k}" fill="none" stroke="#e3a33c" stroke-width="${1.5 * k}"/>`;
  } else if (l && l.visible !== false) {
    const cx = l.x + l.w / 2, cy = l.y + l.h / 2;
    const hs = 7 * k;
    const handles = [[-1, -1], [0, -1], [1, -1], [1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0]]
      .map(([a, b]) => `<rect class="hd" data-h="${a},${b}" x="${cx + (a * l.w) / 2 - hs / 2}" y="${cy + (b * l.h) / 2 - hs / 2}" width="${hs}" height="${hs}" fill="#0f0e0d" stroke="#e3a33c" stroke-width="${1.5 * k}" style="cursor:${cursorFor(a, b, l.rotation)};pointer-events:all"/>`).join("");
    const ry = l.y - 34 * k;
    out += `<g transform="rotate(${l.rotation || 0} ${cx} ${cy})">
      <rect x="${l.x}" y="${l.y}" width="${l.w}" height="${l.h}" fill="none" stroke="#e3a33c" stroke-width="${1.5 * k}"/>
      <line x1="${cx}" y1="${l.y}" x2="${cx}" y2="${ry}" stroke="#e3a33c" stroke-width="${1.5 * k}"/>
      <circle class="hd" data-h="rot" cx="${cx}" cy="${ry}" r="${5 * k}" fill="#e3a33c" style="cursor:grab;pointer-events:all"/>
      ${handles}</g>`;
  }
  ui.innerHTML = out;
}
function cursorFor(a, b, rot = 0) {
  if (!a && !b) return "move";
  const ang = (Math.atan2(b, a) * 180) / Math.PI + (rot || 0);
  const n = ((Math.round(ang / 45) % 4) + 4) % 4;
  return ["ew-resize", "nwse-resize", "ns-resize", "nesw-resize"][n];
}

let exactTimer, exactUrl, exactSeq = 0;
function queueExact() {
  clearTimeout(exactTimer);
  $("#poster").classList.add("loading");
  exactTimer = setTimeout(async () => {
    const seq = ++exactSeq;
    try {
      const f = previewFields();
      const blob = await api("/api/render", { method: "POST", body: { source: S.source, layers: stackFor(f).flatMap((o) => o.layers), vars: f } });
      if (seq !== exactSeq) return; // a newer render is on its way
      if (exactUrl) URL.revokeObjectURL(exactUrl);
      exactUrl = URL.createObjectURL(blob);
      $("#exactImg").src = exactUrl;
    } catch (e) { if (seq === exactSeq) toast("Render failed: " + e.message, true); }
    if (seq === exactSeq) $("#poster").classList.remove("loading");
  }, 250);
}

/* -------------------------------------------------------- canvas input */
function toCanvas(e) {
  const r = $("#svg").getBoundingClientRect();
  return { x: ((e.clientX - r.left) / r.width) * 1000, y: ((e.clientY - r.top) / r.height) * 1500 };
}
function rot(p, deg) {
  const a = (deg * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a);
  return { x: p.x * c - p.y * s, y: p.x * s + p.y * c };
}

function snapMove(l, nx, ny) {
  const k = 1000 / $("#svg").getBoundingClientRect().width;
  const th = 6 * k;
  guides = [];
  const cx = nx + l.w / 2, cy = ny + l.h / 2;
  if (Math.abs(cx - 500) < th) { nx = 500 - l.w / 2; guides.push({ axis: "x", at: 500 }); }
  if (Math.abs(cy - 750) < th) { ny = 750 - l.h / 2; guides.push({ axis: "y", at: 750 }); }
  if (!l.rotation) {
    for (const edge of [0, 1000]) {
      if (Math.abs(nx - edge) < th) { nx = edge; guides.push({ axis: "x", at: edge }); }
      if (Math.abs(nx + l.w - edge) < th) { nx = edge - l.w; guides.push({ axis: "x", at: edge }); }
    }
    for (const edge of [0, 1500]) {
      if (Math.abs(ny - edge) < th) { ny = edge; guides.push({ axis: "y", at: edge }); }
      if (Math.abs(ny + l.h - edge) < th) { ny = edge - l.h; guides.push({ axis: "y", at: edge }); }
    }
  }
  return [nx, ny];
}

function onPointerDown(e) {
  if (S.mode !== "edit" || e.button !== 0) return;
  const hd = e.target.closest(".hd");
  const g = e.target.closest("#svg g[data-id]");
  let l = selLayer();
  let kind;
  if (hd && l) kind = hd.dataset.h === "rot" ? "rot" : "size";
  else if (g) {
    S.sel = g.dataset.id; l = selLayer(); kind = "move"; drawUI(); drawLayers(); drawInspector();
    if (l && l.type === "border") return; // fills the poster: sized from its inspector, not dragged
  }
  else { S.sel = null; drawUI(); drawLayers(); drawInspector(); return; }
  e.preventDefault();
  snapshot();
  const p0 = toCanvas(e);
  const L0 = { ...l };
  const [ha, hb] = kind === "size" ? hd.dataset.h.split(",").map(Number) : [0, 0];
  let moved = false;
  const move = (ev) => {
    const p = toCanvas(ev);
    const d = { x: p.x - p0.x, y: p.y - p0.y };
    if (!moved && Math.hypot(d.x, d.y) < 1) return;
    moved = true;
    if (kind === "move") {
      let nx = L0.x + d.x, ny = L0.y + d.y;
      if (!ev.altKey) [nx, ny] = snapMove(l, nx, ny);
      l.x = round(nx); l.y = round(ny);
    } else if (kind === "size") {
      const dl = rot(d, -(L0.rotation || 0));
      let w = Math.max(4, L0.w + ha * dl.x), hh = Math.max(4, L0.h + hb * dl.y);
      if (ev.shiftKey && ha && hb) { const s = Math.max(w / L0.w, hh / L0.h); w = L0.w * s; hh = L0.h * s; }
      const shift = rot({ x: (ha * (w - L0.w)) / 2, y: (hb * (hh - L0.h)) / 2 }, L0.rotation || 0);
      const cx = L0.x + L0.w / 2 + shift.x, cy = L0.y + L0.h / 2 + shift.y;
      l.w = round(w); l.h = round(hh); l.x = round(cx - w / 2); l.y = round(cy - hh / 2);
    } else {
      const cx = L0.x + L0.w / 2, cy = L0.y + L0.h / 2;
      let a = (Math.atan2(p.y - cy, p.x - cx) * 180) / Math.PI + 90;
      a = ((a + 540) % 360) - 180;
      if (ev.shiftKey) a = Math.round(a / 15) * 15;
      else for (const s of [-90, -45, 0, 45, 90, 180, -180]) if (Math.abs(a - s) < 2.5) a = s;
      l.rotation = round(a);
    }
    markDirty(); drawCanvas(); syncInspector();
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    guides = []; drawUI();
    if (!moved) S.undo.pop();
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
}

/* ------------------------------------------------------------- presets */
function preset(kind) {
  const pal = S.cfg.palette;
  const base = { id: uid(), rotation: 0, opacity: 1, visible: true };
  const text = (o) => ({ ...base, id: uid(), type: "text", name: "Text", text: "New label", font: "inter", font_weight: 800,
    font_size: 48, letter_spacing: 80, color: "#F2EDE4", align: "center", uppercase: true, fit: true, padding: 0, ...o });
  switch (kind) {
    case "text": return [text({ x: 200, y: 700, w: 600, h: 100 })];
    case "rect": return [{ ...base, type: "rect", name: "Rectangle", x: 350, y: 650, w: 300, h: 200, fill: pal[0], radius: 0, stroke: "#000000", stroke_width: 0 }];
    case "pill": {
      const t = text({ name: "Pill label", x: 30, y: 420, w: 940, h: 150, font: "narrow", font_size: 100, letter_spacing: 20, color: "#111111", padding: 56 });
      return [{ ...base, type: "rect", name: "Pill", x: 30, y: 420, w: 940, h: 150, fill: pal[0], radius: 75, stroke: "#000000", stroke_width: 0, hug: t.id }, t];
    }
    case "ellipse": return [{ ...base, type: "ellipse", name: "Circle", x: 400, y: 650, w: 200, h: 200, fill: pal[0], stroke: "#000000", stroke_width: 0 }];
    case "ribbon": {
      const geo = { x: 280, y: 185, w: 920, h: 150, rotation: 45 };
      return [{ ...base, ...geo, type: "rect", name: "Ribbon", fill: pal[0], radius: 0, stroke: "#000000", stroke_width: 0 },
        text({ ...geo, name: "Ribbon label", text: "Label", font: "narrow", font_size: 92, letter_spacing: 30, color: "#111111", padding: 185 })];
    }
    case "band": return [{ ...base, type: "rect", name: "Band", x: 0, y: 1320, w: 1000, h: 180, fill: "#0E0D0C", radius: 0, stroke: "#000000", stroke_width: 0, opacity: 0.94 },
      text({ name: "Band label", x: 30, y: 1320, w: 940, h: 180, font: "narrow", font_size: 120, letter_spacing: 10 })];
    case "gradient": return [{ ...base, type: "gradient", name: "Fade", x: 0, y: 1000, w: 1000, h: 500, fill: "#000000", from_opacity: 0, to_opacity: 0.85, direction: "vertical" }];
    case "image": return [{ ...base, type: "image", name: "Image", x: 380, y: 680, w: 240, h: 140, asset: "", fit_mode: "contain" }];
    case "border": return [{ ...base, type: "border", name: "Border", x: 0, y: 0, w: 1000, h: 1500, fill: "#0E0D0C", thickness: 30, radius: 12,
      top: { ...BORDER_TEXT, text: "", lines: [] },
      bottom: { ...BORDER_TEXT, text: "New on Silo\nAdded {silo.added_ago|recent}", lines: [{ color: "#F2EDE4", size: 110 }, { color: pal[0] || "#E3A33C", size: 56 }] } }];
  }
}
function addLayers(kind) {
  snapshot();
  const ls = preset(kind);
  layers().push(...ls);
  S.sel = ls[ls.length - 1].id;
  markDirty(); drawAll();
  if (kind === "image") pickImage(ls[0]);
}
let assetList = [];
async function loadAssets() { assetList = await api("/api/assets").catch(() => []); }
function pickImage(l) {
  const f = h("input", { type: "file", accept: "image/png,image/webp,image/jpeg,image/gif" });
  f.onchange = async () => {
    if (!f.files[0]) return;
    const fd = new FormData();
    fd.append("file", f.files[0]);
    try {
      const r = await fetch("/api/assets", { method: "POST", body: fd });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || r.status);
      await loadAssets();
      snapshot();
      l.asset = j.name;
      l.name = j.name.replace(/\.png$/, "");
      const ratio = j.height / j.width;                 // keep the image's shape
      l.h = Math.round(l.w * ratio);
      markDirty(); drawAll();
    } catch (e) { toast("Upload failed: " + e.message, true); }
  };
  f.click();
}

/* -------------------------------------------------------------- layers */
function drawLayers() {
  const ul = $("#layers");
  ul.innerHTML = "";
  [...layers()].reverse().forEach((l) => {
    const glyph = l.type === "rect" ? (l.radius >= l.h / 2 - 1 ? "pill" : l.rotation % 90 ? "ribbon" : "rect") : l.type;
    const sw = l.type === "text" ? l.color : l.type === "image" ? "transparent" : l.fill;
    const li = h("li", { class: (l.id === S.sel ? "on" : "") + (l.visible === false ? " hidden" : ""),
      onclick: () => { S.sel = l.id; drawUI(); drawLayers(); drawInspector(); } },
      h("i", { class: "g g-" + glyph }),
      h("span", { class: "ln", ondblclick: (e) => rename(e, l) }, l.name || l.type),
      h("span", { class: "sw", style: `background:${sw}` }),
      h("button", { class: "eye", title: "Show / hide", onclick: (e) => { e.stopPropagation(); snapshot(); l.visible = l.visible === false; markDirty(); drawAll(); } },
        l.visible === false ? "Hidden" : "Hide"));
    ul.append(li);
  });
  if (!layers().length) ul.append(h("li", { class: "hidden" }, h("span", { class: "ln" }, "No layers — add one above.")));
}
function rename(e, l) {
  e.stopPropagation();
  const span = e.currentTarget;
  const inp = h("input", { type: "text", value: l.name || "" });
  const done = () => { l.name = inp.value.trim() || l.name; markDirty(); drawLayers(); };
  inp.addEventListener("keydown", (k) => { if (k.key === "Enter") inp.blur(); if (k.key === "Escape") drawLayers(); });
  inp.addEventListener("blur", done);
  span.replaceChildren(inp); inp.focus(); inp.select();
}

function layerAction(act) {
  const ls = layers(), i = ls.findIndex((l) => l.id === S.sel);
  if (i < 0) return;
  snapshot();
  if (act === "up" && i < ls.length - 1) [ls[i], ls[i + 1]] = [ls[i + 1], ls[i]];
  else if (act === "down" && i > 0) [ls[i], ls[i - 1]] = [ls[i - 1], ls[i]];
  else if (act === "dup") { const c = { ...ls[i], id: uid(), name: (ls[i].name || "") + " copy", x: ls[i].x + 20, y: ls[i].y + 20 }; ls.splice(i + 1, 0, c); S.sel = c.id; }
  else if (act === "del") { ls.splice(i, 1); S.sel = null; }
  markDirty(); drawAll();
}

/* ------------------------------------------------------------ copy to
   Copy a layer or rules into another overlay, or start a new overlay from them. */
const clone = (x) => JSON.parse(JSON.stringify(x));
function copyMenu(btnLabel, title, apply, cls = "") {
  const menu = h("div", { class: "menu " + cls });
  const btn = h("button", { class: "tool", type: "button", title }, btnLabel);
  btn.onclick = (e) => {
    e.stopPropagation();
    const open = !menu.classList.contains("open");
    $$(".menu").forEach((x) => x.classList.remove("open"));
    if (!open) return;
    menu.replaceChildren(
      h("button", { type: "button", onclick: () => { menu.classList.remove("open"); apply(null); } }, "+ A new overlay"),
      h("div", { class: "menu-sep" }, "Add to"),
      ...S.cfg.overlays.filter((o) => o.id !== S.ovId).map((o) => h("button", { type: "button", onclick: () => { menu.classList.remove("open"); apply(o); } },
        h("span", { class: "mn" }, o.name), h("span", { class: "ms" }, o.slot || "Main"))));
    menu.classList.add("open");
  };
  menu.addEventListener("click", (e) => e.stopPropagation());
  return h("div", { class: "menu-wrap copy-to" }, btn, menu);
}
/* a new overlay next to the current one, opened in the editor */
function newOverlayFrom(parts, side) {
  const me = cur();
  const ov = { name: `${me.name} copy`, enabled: true, slot: me.slot || "Main", applies: me.applies || "both", match: me.match || "all",
    conditions: [{ field: "", op: "lte", value: "" }], layers: preset("pill"), sample: {}, ...clone(parts) };
  ov.id = uid(); ov.layers.forEach((l) => (l.id = uid()));
  const i = S.cfg.overlays.findIndex((o) => o.id === S.ovId);
  S.cfg.overlays.splice(i + 1, 0, ov);
  S.ovId = ov.id; S.sel = null; S.side = side;
  return ov;
}
/* copy layers: null target makes a new overlay with just these layers */
function copyLayers(ls, target) {
  if (!ls.length) return toast("This overlay has no layers to copy", true);
  snapshot();
  const copies = clone(ls).map((l) => ({ ...l, id: uid() }));
  let to = target;
  if (!to) to = newOverlayFrom({ layers: copies, sample: clone(cur().sample || {}) }, "rules");
  else { to.layers.push(...copies); S.ovId = to.id; S.side = "design"; }
  S.sel = copies.length === 1 ? copies[0].id : null;
  markDirty(); drawAll();
  toast(target ? `Added ${copies.length === 1 ? copies[0].name || "the layer" : `${copies.length} layers`} to ${to.name}, in the same place. Ctrl Z to undo.`
    : "New overlay made from the design. Give it its own rules. Ctrl Z to undo.");
}
/* copy rules (conditions): null target makes a new overlay with these rules and a blank design */
function copyRules(cs, target) {
  const good = cs.filter((c) => c.field);
  if (!good.length) return toast("Pick a value for the rule first", true);
  snapshot();
  const me = cur();
  let to = target;
  if (!to) to = newOverlayFrom({ conditions: clone(good), match: me.match || "all", applies: me.applies || "both" }, "design");
  else {
    to.conditions = (to.conditions || []).filter((c) => c.field).concat(clone(good));
    S.ovId = to.id; S.side = "rules";
  }
  markDirty(); drawAll();
  toast(target ? `Added ${good.length === 1 ? "the rule" : `${good.length} rules`} to ${to.name}. Ctrl Z to undo.`
    : "New overlay made with these rules. Design it here. Ctrl Z to undo.");
}

/* ------------------------------------------------------------ inspector */
const bound = []; // [input, layerKey, formatter]
function numF(l, key, label, step = 1, title) {
  const inp = h("input", { type: "text", value: round(l[key] ?? 0, 1), inputmode: "decimal" });
  const lab = h("span", { title: title || "Drag to adjust" }, label);
  const set = (v) => { l[key] = v; markDirty(); drawCanvas(); drawLayers(); };
  inp.addEventListener("focus", snapshot, { once: false });
  inp.addEventListener("input", () => { const v = parseFloat(inp.value); if (!isNaN(v)) set(v); });
  inp.addEventListener("keydown", (e) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const v = (parseFloat(inp.value) || 0) + (e.key === "ArrowUp" ? 1 : -1) * step * (e.shiftKey ? 10 : 1);
      inp.value = round(v, 2); set(round(v, 2));
    }
    if (e.key === "Enter") inp.blur();
  });
  lab.addEventListener("pointerdown", (e) => {
    snapshot();
    const x0 = e.clientX, v0 = parseFloat(inp.value) || 0;
    const mv = (ev) => { const v = round(v0 + (ev.clientX - x0) * step * (ev.shiftKey ? 10 : 1), 2); inp.value = v; set(v); };
    const up = () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); };
    window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up);
  });
  bound.push([inp, key, l]);
  return h("div", { class: "num" }, lab, inp);
}
function colorF(l, key, label) {
  const hex = h("input", { type: "text", value: (l[key] || "#000000").toUpperCase(), maxlength: 7 });
  const pick = h("input", { type: "color", value: (l[key] || "#000000").slice(0, 7) });
  const chip = h("label", { class: "chip", style: `background:${l[key]}` }, pick);
  const set = (v) => { l[key] = v; chip.style.background = v; markDirty(); drawCanvas(); drawLayers(); };
  pick.addEventListener("pointerdown", snapshot);
  pick.addEventListener("input", () => { hex.value = pick.value.toUpperCase(); set(pick.value.toUpperCase()); });
  hex.addEventListener("focus", snapshot);
  hex.addEventListener("input", () => { if (/^#[0-9a-f]{6}$/i.test(hex.value)) { pick.value = hex.value; set(hex.value.toUpperCase()); } });
  const pal = h("div", { class: "palette" },
    S.cfg.palette.map((c) => h("button", { style: `background:${c}`, title: c,
      onclick: () => { snapshot(); hex.value = c.toUpperCase(); pick.value = c.slice(0, 7); set(c.toUpperCase()); } })),
    h("button", { class: "add", title: "Add this colour to the palette",
      onclick: () => { if (!S.cfg.palette.includes(l[key])) { S.cfg.palette.push(l[key]); markDirty(); drawInspector(); } } }, "+"));
  return [h("div", { class: "row" }, h("label", {}, label), h("div", { class: "color" }, chip, hex)), pal];
}
function rangeF(l, key, label, min, max, step, fmt = (v) => v) {
  const out = h("span", { class: "rangev" }, fmt(l[key] ?? max));
  const r = h("input", { type: "range", min, max, step, value: l[key] ?? max });
  r.addEventListener("pointerdown", snapshot);
  r.addEventListener("input", () => { l[key] = Number(r.value); out.textContent = fmt(l[key]); markDirty(); drawCanvas(); });
  return h("div", { class: "row" }, h("label", {}, label), r, out);
}
function selectF(l, key, label, opts, after) {
  const sel = h("select", { onchange: (e) => { snapshot(); l[key] = isNaN(e.target.value) ? e.target.value : Number(e.target.value); markDirty(); drawCanvas(); if (after) after(); } },
    opts.map(([v, t]) => h("option", { value: v, selected: String(l[key]) === String(v) }, t)));
  return h("div", { class: "row" }, h("label", {}, label), sel);
}
function segF(l, key, label, opts) {
  const seg = h("div", { class: "seg" }, opts.map(([v, t]) => h("button", { class: (l[key] ?? opts[0][0]) === v ? "on" : "",
    onclick: () => { snapshot(); l[key] = v; markDirty(); drawCanvas(); drawInspector(); } }, t)));
  return h("div", { class: "row" }, h("label", {}, label), seg);
}
function checkF(l, key, label, dflt = true) {
  const c = h("input", { type: "checkbox", checked: (l[key] ?? dflt) !== false });
  c.addEventListener("change", () => { snapshot(); l[key] = c.checked; markDirty(); drawCanvas(); });
  return h("label", { class: "check" }, c, label);
}
function sec(title, ...kids) { return h("div", { class: "insp-sec" }, h("div", { class: "insp-title" }, title), ...kids); }

function drawInspector() {
  const box = $("#inspector");
  bound.length = 0;
  box.innerHTML = "";
  const l = selLayer();
  if (!l) {
    box.append(h("div", { class: "insp-empty" },
      h("p", {}, "Select a layer on the poster or in the list to edit it."),
      h("p", {}, "Text layers can show any value from your sources, like ", h("span", { class: "mono" }, "{tracearr.viewers}"),
        " or ", h("span", { class: "mono" }, "{sonarr.premiere_in|when}"), ".")));
    return;
  }
  if (l.type === "border") { box.append(...borderInspector(l)); return; }
  box.append(sec("Position & size",
    h("div", { class: "grid2" }, numF(l, "x", "X"), numF(l, "y", "Y"), numF(l, "w", "W"), numF(l, "h", "H")),
    h("div", { class: "grid2", style: "margin-top:6px" }, numF(l, "rotation", "°", 1, "Rotation"), h("div"))),
  );
  if (l.type === "text") {
    const ta = h("textarea", { rows: 2 }, l.text);
    ta.addEventListener("focus", snapshot);
    ta.addEventListener("input", () => { l.text = ta.value; markDirty(); drawCanvas(); drawOverlays(); drawPreviewData(); });
    box.append(sec("Text", ta, insertUI(ta)));
    box.append(sec("Type",
      selectF(l, "font", "Font", [["inter", "Inter"], ["narrow", "Narrow"]], drawInspector),
      l.font !== "narrow" ? selectF(l, "font_weight", "Weight", [[600, "Semibold"], [800, "Extra bold"], [900, "Black"]]) : null,
      h("div", { class: "grid2", style: "margin-top:6px" }, numF(l, "font_size", "Size"), numF(l, "letter_spacing", "Trk", 5, "Letter spacing, thousandths of an em")),
      segF(l, "align", "Align", [["left", "Left"], ["center", "Centre"], ["right", "Right"]]),
      h("div", { class: "row" }, h("label", {}, ""), checkF(l, "uppercase", "Capitals"), checkF(l, "fit", "Shrink to fit")),
      h("div", { class: "grid2", style: "margin-top:6px" }, numF(l, "padding", "Pad", 1, "Inner padding used for fitting"), h("div")),
      ...colorF(l, "color", "Colour"),
      rangeF(l, "opacity", "Opacity", 0, 1, 0.01, (v) => Math.round(v * 100) + "%")));
  } else if (l.type === "image") {
    const pick = h("select", {}, h("option", { value: "" }, assetList.length ? "Choose an image…" : "No images yet"),
      assetList.map((a) => h("option", { value: a, selected: a === l.asset }, a.replace(/\.png$/, ""))));
    pick.onchange = () => { snapshot(); l.asset = pick.value; markDirty(); drawCanvas(); drawLayers(); };
    const del = h("button", { class: "tool danger", title: "Delete this image file for every overlay", onclick: async () => {
      if (!l.asset || !confirm(`Delete ${l.asset}? Overlays using it will show nothing in its place.`)) return;
      await api(`/api/assets/${encodeURIComponent(l.asset)}`, { method: "DELETE" }).catch((e) => toast(e.message, true));
      await loadAssets(); drawInspector(); drawCanvas();
    } }, "Delete file");
    box.append(sec("Image",
      h("div", { class: "row" }, h("label", {}, "File"), pick),
      h("div", { class: "row" }, h("label", {}, ""), h("button", { class: "btn ghost", onclick: () => pickImage(l) }, "Upload…"), del),
      segF(l, "fit_mode", "Shape", [["contain", "Keep shape"], ["stretch", "Stretch"]]),
      rangeF(l, "opacity", "Opacity", 0, 1, 0.01, (v) => Math.round(v * 100) + "%"),
      h("p", { class: "helptext" }, "PNG with transparency works best, e.g. network logos or quality badges.")));
  } else if (l.type === "gradient") {
    box.append(sec("Fade", segF(l, "direction", "Direction", [["vertical", "Top to bottom"], ["horizontal", "Left to right"]]), ...colorF(l, "fill", "Colour"),
      rangeF(l, "from_opacity", l.direction === "horizontal" ? "Left" : "Top", 0, 1, 0.01, (v) => Math.round(v * 100) + "%"),
      rangeF(l, "to_opacity", l.direction === "horizontal" ? "Right" : "Bottom", 0, 1, 0.01, (v) => Math.round(v * 100) + "%")));
  } else {
    const texts = layers().filter((x) => x.type === "text");
    const hug = h("select", {}, h("option", { value: "" }, "Fixed width"),
      texts.map((t) => h("option", { value: t.id, selected: t.id === l.hug }, `Fit to “${t.name || t.text || "text"}”`)));
    hug.onchange = () => { snapshot(); l.hug = hug.value || undefined; markDirty(); drawCanvas(); drawInspector(); };
    box.append(sec("Fill", ...colorF(l, "fill", "Colour"),
      rangeF(l, "opacity", "Opacity", 0, 1, 0.01, (v) => Math.round(v * 100) + "%")));
    if (texts.length) box.append(sec("Width", h("div", { class: "row" }, h("label", {}, "Size"), hug),
      l.hug ? h("p", { class: "helptext" }, "Shrinks to the text, anchored the way the text is aligned. W is the widest it gets before the text shrinks.") : null));
    box.append(sec(l.type === "rect" ? "Shape" : "Outline",
      l.type === "rect" ? h("div", { class: "grid2" }, numF(l, "radius", "R", 1, "Corner radius"),
        h("button", { class: "tool", onclick: () => { snapshot(); l.radius = Math.min(l.w, l.h) / 2; markDirty(); drawAll(); } }, "Make pill")) : null,
      h("div", { class: "grid2", style: "margin-top:6px" }, numF(l, "stroke_width", "Line", 1, "Outline width"), h("div")),
      (l.stroke_width > 0) ? colorF(l, "stroke", "Outline") : []));
  }
}
/* a border: its frame, then a text box for the top and one for the bottom, each line with its own colour and size */
function borderInspector(l) {
  const out = [sec("Frame", ...colorF(l, "fill", "Colour"),
    h("div", { class: "grid2", style: "margin-top:6px" }, numF(l, "thickness", "Edge", 1, "Frame width at the sides (and top or bottom when there's no text there)"),
      numF(l, "radius", "R", 1, "Poster corner radius")),
    h("p", { class: "helptext" }, "The poster shrinks to fit inside the frame, whole and uncropped. Text above or below it makes that edge grow to fit."))];
  for (const side of ["top", "bottom"]) {
    const t = (l[side] ||= { text: "", lines: [] });
    for (const [k, d] of Object.entries(BORDER_TEXT)) if (!(k in t)) t[k] = d; // older or hand-made borders
    t.lines ||= [];
    const rows = h("div", { class: "border-lines" });
    const drawRows = () => {
      rows.innerHTML = "";
      const n = t.text ? t.text.split("\n").length : 0;
      while (t.lines.length < n) { const last = t.lines[t.lines.length - 1]; t.lines.push({ color: last?.color || t.color || "#F2EDE4", size: last?.size || t.font_size || 100 }); }
      t.text.split("\n").slice(0, n).forEach((txt, i) => {
        const ln = t.lines[i];
        if (!txt.trim()) return; // a blank line is just space
        const [row, pal] = colorF(ln, "color", `Line ${i + 1}`);
        rows.append(h("div", { class: "border-line" }, h("div", { class: "bl-text", title: txt }, txt),
          row, pal, h("div", { class: "grid2", style: "margin-top:4px" }, numF(ln, "size", "Size", 1, "Text size for this line"), h("div"))));
      });
    };
    const ta = h("textarea", { rows: 3, placeholder: side === "top" ? "Text above the poster (optional)" : "Text below the poster (optional)" }, t.text || "");
    ta.addEventListener("focus", snapshot);
    ta.addEventListener("input", () => { t.text = ta.value; markDirty(); drawCanvas(); drawOverlays(); drawPreviewData(); drawRows(); });
    drawRows();
    out.push(sec(side === "top" ? "Top text" : "Bottom text", ta, insertUI(ta),
      h("p", { class: "helptext" }, "Enter starts a new line. Each line has its own colour and size; a blank line adds a gap."),
      rows,
      selectF(t, "font", "Font", [["inter", "Inter"], ["narrow", "Narrow"]], drawInspector),
      t.font === "inter" ? selectF(t, "font_weight", "Weight", [[600, "Semibold"], [800, "Extra bold"], [900, "Black"]]) : null,
      segF(t, "align", "Align", [["left", "Left"], ["center", "Centre"], ["right", "Right"]]),
      h("div", { class: "grid2", style: "margin-top:6px" }, numF(t, "letter_spacing", "Trk", 5, "Letter spacing, thousandths of an em"),
        numF(t, "line_gap", "Gap", 0.05, "Space between lines, as a share of the text size")),
      h("div", { class: "grid2", style: "margin-top:6px" }, numF(t, "padding", "Pad", 1, "Space above and below the text"), h("div")),
      h("div", { class: "row" }, h("label", {}, ""), checkF(t, "uppercase", "Capitals"))));
  }
  return out;
}
function syncInspector() {
  for (const [inp, key, obj] of bound) {
    if (document.activeElement === inp) continue;
    const l = obj && !obj.type ? obj : selLayer(); // a border's text box or line, or the layer itself
    if (l) inp.value = round(l[key] ?? 0, 1);
  }
}

/* ---------------------------------------------------------------- overlays */
const KIND = { movie: "Movies", series: "Shows", both: "Movies & shows" };
function summary(ov) {
  const when = hasActive(ov) ? `${activeLabel(ov.active)}${inSeason(ov.active) ? "" : " (not now)"}` : "";
  const rules = ruleSummary(ov);
  return when ? (rules ? `${when} · ${rules}` : `${when}: every title`) : rules || "No rules yet — it won't show anywhere";
}
function ruleSummary(ov) {
  const cs = (ov.conditions || []).filter((c) => c.field);
  if (!cs.length) return "";
  const op = Object.fromEntries(S.meta.ops);
  const one = (c) => {
    const f = fieldMeta(c.field);
    const name = f ? f.label.replace(/\s*\((Tracearr|Tautulli)\)$/, "") : c.field;
    const v = (x) => (x === "" || x == null ? "…" : x);
    const val = ["exists", "missing", "true", "false"].includes(c.op) ? "" : c.op === "between" ? ` ${v(c.value)}–${v(c.value2)}` : ` ${v(c.value)}`;
    const lower = /^[A-Z][a-z]/.test(name) ? name.charAt(0).toLowerCase() + name.slice(1) : name;
    return `${lower} ${op[c.op] || c.op}${val}`;
  };
  const srcs = [...new Set(cs.map((c) => fieldMeta(c.field)?.source_name).filter(Boolean))].join(" + ");
  return `${srcs}: ` + [...new Set(cs.map(one))].join(ov.match === "any" ? " or " : " and ");
}
function drawOverlays() {
  const ol = $("#overlays");
  ol.innerHTML = "";
  for (const ov of S.cfg.overlays) {
    const sw = h("button", { class: "switch" + (ov.enabled ? " on" : ""), title: ov.enabled ? "On" : "Off",
      onclick: (e) => { e.stopPropagation(); snapshot(); ov.enabled = !ov.enabled; markDirty(); drawOverlays(); drawCanvas(); } });
    ol.append(h("li", { class: (ov.id === S.ovId ? "on" : "") + (ov.enabled ? "" : " off"), title: summary(ov), onclick: () => selectOverlay(ov.id) },
      h("span", { class: "nmrow" }, h("span", { class: "nm" }, ov.name), h("span", { class: "slot" }, ov.slot || "Main")), sw,
      h("span", { class: "eg" }, summary(ov))));
  }
  syncUrl(false); // a rename, new or deleted overlay changes the address
}
function selectOverlay(id, force = false) {
  S.ovId = id; S.sel = null;
  syncUrl(true);
  const row = S.autoSwitch || force ? titleFor(cur()) : null;
  if (row && row.content_id !== S.source) {
    $("#source").value = row.content_id;
    setSource(row.content_id);
    S.ovId = id; // setSource may favour the title's own top overlay
  }
  drawAll();
}
/* when the poster in view doesn't get this overlay, a library title that does (or at least matches its rules) */
function titleFor(ov) {
  const lib = S.library || [];
  if (!lib.length || !ov.enabled) return null;
  const fields = (r) => ({ ...r.fields, ...(S.override[r.content_id] || {}) });
  const gets = (r) => choose(fields(r), r.kind).includes(ov);
  const now = srcRow();
  if (now && gets(now)) return null;
  return lib.find(gets) || (now && matches(ov, fields(now), now.kind) ? null : lib.find((r) => matches(ov, fields(r), r.kind))) || null;
}
/* ------------------------------------------------------------ sharing
   Share: pick a set of overlays and copy it as a share code or download it as a file.
   Import: paste a code or a link, or pick or drop a file, look at what's inside, tick what to add. */
function modal(title, ...kids) {
  const back = h("div", { class: "modal-back", onclick: (e) => { if (e.target === back) back.remove(); } });
  const box = h("div", { class: "modal share-modal", role: "dialog", "aria-modal": "true", "aria-label": title }, h("h3", {}, title), ...kids);
  back.append(box);
  back.addEventListener("keydown", (e) => { if (e.key === "Escape") back.remove(); });
  document.body.append(back);
  return { back, box, close: () => back.remove() };
}
function copyText(ta) {
  ta.focus(); ta.select();
  // the Clipboard API only works on https or localhost; most self-hosted installs are plain http on the LAN
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(ta.value).then(() => true, () => document.execCommand("copy"));
  return Promise.resolve(document.execCommand("copy"));
}
async function shareDialog() {
  if (S.dirty) await save();
  const ovs = S.cfg.overlays;
  const picked = new Set([S.ovId]);
  const name = h("input", { type: "text", maxlength: "80", placeholder: "Name for the set", value: cur().name || "" });
  const list = h("div", { class: "share-list" });
  const count = h("span", { class: "helptext" });
  const out = h("div", { class: "share-out" });
  const pickedIds = () => ovs.filter((o) => picked.has(o.id)).map((o) => o.id);
  const sync = () => {
    const n = picked.size;
    count.textContent = `${n} of ${ovs.length} picked`;
    $$("button[data-need]", m.box).forEach((b) => (b.disabled = !n));
    if (n === 1 && !name.dataset.touched) name.value = ovs.find((o) => picked.has(o.id)).name || "";
    else if (n > 1 && !name.dataset.touched) name.value = "My Placarrd overlays";
    out.innerHTML = "";
  };
  name.oninput = () => (name.dataset.touched = "1");
  for (const o of ovs) {
    const cb = h("input", { type: "checkbox", checked: picked.has(o.id) });
    cb.onchange = () => { cb.checked ? picked.add(o.id) : picked.delete(o.id); sync(); };
    list.append(h("label", { class: "share-row" }, cb, h("span", { class: "share-name" }, o.name || "Overlay"),
      h("span", { class: "share-slot" }, o.slot || "Main"), o.enabled === false ? h("span", { class: "share-off" }, "off") : null));
  }
  const all = (on) => { $$("input", list).forEach((cb, i) => { cb.checked = on; on ? picked.add(ovs[i].id) : picked.delete(ovs[i].id); }); sync(); };
  const q = () => `ids=${encodeURIComponent(pickedIds().join(","))}&name=${encodeURIComponent(name.value.trim())}`;
  const code = async () => {
    try {
      const r = await api(`/api/export?${q()}&format=code`);
      const ta = h("textarea", { class: "share-code", readonly: true, rows: "4", spellcheck: "false" });
      ta.value = r.code;
      const kb = r.length > 1024 ? `${Math.round(r.length / 1024)} KB` : `${r.length} characters`;
      out.innerHTML = "";
      out.append(ta, h("p", { class: "helptext" }, `${r.overlays} overlay${r.overlays === 1 ? "" : "s"}, ${kb}. ` +
        (r.images ? `It carries ${r.images} image${r.images === 1 ? "" : "s"}, which makes it long, so a file may be easier to send. ` : "") +
        "Paste it into Share → Import in any Placarrd."));
      toast((await copyText(ta)) ? "Share code copied" : "Select the code and copy it");
    } catch (e) { toast(e.message, true); }
  };
  const file = () => {
    const a = h("a", { href: `/api/export?${q()}`, download: "" });
    document.body.append(a); a.click(); a.remove();
  };
  const m = modal("Share overlays",
    h("p", { class: "helptext" }, "Pick the overlays to share. Their rules, designs and images go with them; your settings, keys and library don't."),
    h("label", { class: "field" }, h("span", {}, "Name"), name),
    h("div", { class: "share-bar" }, count, h("span", {}, h("button", { class: "linkish", type: "button", onclick: () => all(true) }, "All"), " · ",
      h("button", { class: "linkish", type: "button", onclick: () => all(false) }, "None"))),
    list, out,
    h("div", { class: "modal-actions" },
      h("button", { class: "btn", "data-need": "1", onclick: code }, "Copy share code"),
      h("button", { class: "btn", "data-need": "1", onclick: file }, "Download file"),
      h("button", { class: "btn ghost", onclick: () => m.close() }, "Close")));
  sync();
  list.querySelector("input:checked")?.scrollIntoView({ block: "nearest" });
  name.focus();
}
function importDialog() {
  let src = null, got = null;
  const keep = new Set();
  const ta = h("textarea", { class: "share-code", rows: "3", spellcheck: "false", placeholder: "Paste a share code (placarrd1:…) or a link to a .placarrd.json file" });
  const pickF = h("input", { type: "file", accept: ".json,application/json", hidden: true });
  const shown = h("div", { class: "share-preview" });
  const go = h("button", { class: "btn", disabled: true }, "Import");
  const look = async (body) => {
    src = body; got = null; keep.clear(); go.disabled = true;
    shown.innerHTML = ""; shown.append(h("p", { class: "helptext" }, "Reading…"));
    try { got = await api("/api/import/preview", { method: "POST", body }); }
    catch (e) { shown.innerHTML = ""; shown.append(h("p", { class: "share-err" }, e.message)); return; }
    got.overlays.forEach((o) => keep.add(o.index));
    drawShown();
  };
  const drawShown = () => {
    shown.innerHTML = "";
    const n = got.overlays.length;
    shown.append(h("p", { class: "share-set" }, h("b", {}, got.name || "Shared overlays"), ` · ${n} overlay${n === 1 ? "" : "s"}`));
    const grid = h("div", { class: "share-grid" });
    for (const raw of got.overlays) {
      // a preview copy whose images come from the file itself; nothing is saved until Import
      const o = { ...raw, layers: raw.layers.map((l) => (l.type === "image" && got.images[l.asset] ? { ...l, _src: got.images[l.asset] } : l)) };
      const need = needs(o);
      const cb = h("input", { type: "checkbox", checked: keep.has(o.index) });
      cb.onchange = () => { cb.checked ? keep.add(o.index) : keep.delete(o.index); label(); };
      grid.append(h("label", { class: "share-card" }, miniPoster(o),
        h("span", { class: "share-cap" }, cb, h("span", {}, h("b", {}, o.name || "Overlay"), h("i", {}, o.slot || "Main"),
          need.ok ? null : h("em", {}, `Needs ${need.missing.join(need.any ? " or " : " and ")}`)))));
    }
    shown.append(grid);
    label();
  };
  const label = () => { const n = keep.size; go.disabled = !n; go.textContent = n ? `Import ${n} overlay${n === 1 ? "" : "s"}` : "Import"; };
  const readFile = async (f) => {
    if (!f) return;
    try { await look({ file: JSON.parse(await f.text()) }); }
    catch { shown.innerHTML = ""; shown.append(h("p", { class: "share-err" }, "That file isn't a Placarrd export")); }
  };
  let t;
  ta.oninput = () => { clearTimeout(t); const v = ta.value.trim(); if (v) t = setTimeout(() => look({ code: v }), 350); };
  pickF.onchange = () => readFile(pickF.files[0]);
  go.onclick = async () => {
    go.disabled = true;
    try {
      const r = await api("/api/import", { method: "POST", body: { ...src, pick: [...keep] } });
      snapshot();
      const i = S.cfg.overlays.findIndex((o) => o.id === S.ovId);
      S.cfg.overlays.splice(i + 1, 0, ...r.overlays);
      S.ovId = r.overlays[0].id; S.sel = null;
      await loadAssets();
      markDirty(); drawAll();
      m.close();
      toast(`Imported ${r.overlays.length} overlay${r.overlays.length === 1 ? "" : "s"}. Save to keep them.`);
    } catch (e) { toast("Import failed: " + e.message, true); label(); }
  };
  const m = modal("Import overlays", ta,
    h("p", { class: "helptext" }, "Or ", h("button", { class: "linkish", type: "button", onclick: () => pickF.click() }, "choose a file"), " (you can drop one here too)."),
    pickF, shown,
    h("div", { class: "modal-actions" }, go, h("button", { class: "btn ghost", onclick: () => m.close() }, "Cancel")));
  m.box.addEventListener("dragover", (e) => { e.preventDefault(); m.box.classList.add("drop"); });
  m.box.addEventListener("dragleave", () => m.box.classList.remove("drop"));
  m.box.addEventListener("drop", (e) => { e.preventDefault(); m.box.classList.remove("drop"); readFile(e.dataTransfer.files[0]); });
  ta.focus();
}
function share(what) { what === "import" ? importDialog() : shareDialog(); }
function overlayAction(act) {
  const list = S.cfg.overlays, i = list.findIndex((o) => o.id === S.ovId);
  if (i < 0) return;
  snapshot();
  if (act === "up" && i > 0) [list[i - 1], list[i]] = [list[i], list[i - 1]];
  else if (act === "down" && i < list.length - 1) [list[i + 1], list[i]] = [list[i], list[i + 1]];
  else if (act === "dup") {
    const c = JSON.parse(JSON.stringify(list[i]));
    c.id = uid(); c.name += " copy"; c.layers.forEach((l) => (l.id = uid()));
    list.splice(i + 1, 0, c); S.ovId = c.id;
  } else if (act === "del") {
    if (list.length === 1) return toast("Keep at least one overlay", true);
    list.splice(i, 1); S.ovId = list[Math.max(0, i - 1)].id;
    toast("Overlay deleted. Ctrl Z to undo.");
  }
  S.sel = null; markDirty(); drawAll();
}
async function drawNewMenu() {
  const m = $("#newOvMenu");
  const presets = S.presets ||= await api("/api/presets");
  m.innerHTML = "";
  m.append(h("button", { onclick: () => addOverlay({ name: "New overlay", slot: "Top", applies: "both", match: "all", conditions: [{ field: "", op: "lte", value: "" }], layers: preset("pill"), sample: {} }) }, "Blank overlay"));
  m.append(h("button", { onclick: () => addOverlay({ name: "Border", slot: "Border", applies: "both", match: "all", conditions: [{ field: "", op: "lte", value: "" }], layers: preset("border"), sample: {} }) }, "Border overlay"));
  const me = cur();
  m.append(h("div", { class: "menu-sep" }, `From ${me.name}`));
  m.append(h("button", { onclick: () => { snapshot(); newOverlayFrom({ layers: clone(me.layers), sample: clone(me.sample || {}) }, "rules"); markDirty(); drawAll(); } }, "Its design, new rules"));
  m.append(h("button", { onclick: () => { snapshot(); newOverlayFrom({ conditions: clone(me.conditions || []), match: me.match, applies: me.applies }, "design"); markDirty(); drawAll(); } }, "Its rules, new design"));
  m.append(h("button", { onclick: () => overlayAction("dup") }, "Both (duplicate)"));
  m.append(h("div", { class: "menu-sep" }, "From a starter"));
  for (const p of presets.filter((p) => !hasActive(p))) m.append(h("button", { onclick: () => addOverlay(p) }, p.name));
  const pack = presets.filter(hasActive);
  if (pack.length) {
    m.append(h("div", { class: "menu-sep" }, "Seasonal pack"));
    m.append(h("button", { title: "Adds every seasonal frame below, at the bottom of the list. Each one only shows between its dates.", onclick: () => addOverlays(pack, true) }, "Add the whole pack"));
    for (const p of pack) m.append(h("button", { onclick: () => addOverlays([p], true) }, p.name, h("span", { class: "menu-dim" }, activeLabel(p.active))));
  }
}
function addOverlay(p) { addOverlays([p]); }
/* atBottom: seasonal frames go last, so every other overlay draws on top of them */
function addOverlays(ps, atBottom = false) {
  snapshot();
  const added = ps.map((p) => { const ov = JSON.parse(JSON.stringify(p)); ov.id = uid(); ov.enabled = true; ov.layers.forEach((l) => (l.id = uid())); return ov; });
  const i = atBottom ? S.cfg.overlays.length - 1 : S.cfg.overlays.findIndex((o) => o.id === S.ovId);
  S.cfg.overlays.splice(i + 1, 0, ...added);
  S.ovId = added[0].id; S.sel = null; S.side = "rules";
  if (added.length > 1) toast(`Added ${added.length} seasonal frames at the bottom of the list. Each shows only between its dates.`);
  markDirty(); drawAll();
}

/* ------------------------------------------------------------ preview data */
function drawPreviewData() {
  const box = $("#previewData");
  box.innerHTML = "";
  const f = previewFields();
  const keys = usedFields(cur());
  box.append(h("span", { class: "lab" }, srcRow() ? "This title's data" : "Preview values"));
  if (!keys.length) box.append(h("span", { class: "why" }, "This overlay doesn't use any values yet."));
  for (const k of keys) {
    const m = fieldMeta(k);
    const v = f[k];
    const inp = h("input", { type: "text", value: Array.isArray(v) ? v.join(", ") : v ?? "", placeholder: "none", title: m.label });
    inp.addEventListener("input", () => {
      let val = inp.value;
      if (m.type === "list") val = val.split(",").map((x) => x.trim()).filter(Boolean);
      else if (m.type === "bool") val = ["yes", "true", "1"].includes(val.toLowerCase());
      else if (m.type !== "text" && val !== "" && !isNaN(Number(val))) val = Number(val);
      else if (val === "") val = null;
      if (srcRow()) (S.override[S.source] ||= {})[k] = val;
      else (cur().sample ||= {})[k] = val;
      drawCanvas();
    });
    box.append(h("label", { title: m.label }, k, inp));
  }
  if (srcRow() && S.override[S.source]) box.append(h("button", { class: "tool", onclick: () => { delete S.override[S.source]; drawPreviewData(); drawCanvas(); } }, "Reset to real data"));
}
function drawMatch() {
  const el = $("#matchNote");
  const row = srcRow();
  if (!row) { el.className = "match"; el.textContent = ""; return; }
  const f = previewFields();
  const ov = cur();
  if (!ov.enabled) { el.className = "match"; el.textContent = "This overlay is switched off"; return; }
  const got = choose(f, row.kind);
  if (got.includes(ov)) { el.className = "match yes"; el.textContent = "✓ This title gets this overlay"; return; }
  if (hasActive(ov) && !inSeason(ov.active)) { el.className = "match no"; el.textContent = `Off until its dates: ${activeLabel(ov.active)}`; return; }
  const winner = got.find((o) => (o.slot || "").toLowerCase() === (ov.slot || "").toLowerCase());
  el.className = "match no";
  const anyMatch = (S.library || []).some((r) => matches(ov, r.fields, r.kind));
  el.textContent = matches(ov, f, row.kind) && winner ? `Matches, but “${winner.name}” is higher in the ${ov.slot} slot`
    : anyMatch ? "This title doesn't match the rules" : "Nothing in your library matches this right now";
}

/* ------------------------------------------------------- insert a value */
function fieldOptions(kind, includeSilo = true) {
  const groups = {};
  for (const f of S.meta.fields) {
    if (!includeSilo && f.source === "silo") continue;
    if (kind !== "both" && f.kind !== "both" && f.kind !== kind) continue;
    (groups[f.source_name] ||= []).push(f);
  }
  return Object.entries(groups).map(([name, fs]) => {
    const enabled = srcOn(fs[0].source);
    return h("optgroup", { label: name + (enabled ? "" : " (off)") }, fs.map((f) => h("option", { value: f.key }, f.label)));
  });
}
function insertUI(ta) {
  const fsel = h("select", {}, h("option", { value: "" }, "Insert a value…"), fieldOptions(cur().applies));
  const fmt = h("select", {}, h("option", { value: "" }, "as is"), S.meta.formatters.map(([k, d]) => h("option", { value: k, title: d }, k.split(":")[0])));
  const go = h("button", { class: "tool", onclick: () => {
    if (!fsel.value) return;
    snapshot();
    const tok = `{${fsel.value}${fmt.value ? "|" + fmt.value : ""}}`;
    const p = ta.selectionStart ?? ta.value.length;
    ta.value = ta.value.slice(0, p) + tok + ta.value.slice(ta.selectionEnd ?? p);
    ta.dispatchEvent(new Event("input")); ta.focus();
  } }, "Insert");
  const syncFmt = () => {
    const t = S.meta.types[fsel.value] || "";
    for (const o of fmt.options) {
      const k = o.value.split(":")[0];
      o.hidden = !!k && !({ days_in: ["when", "date", "date_long", "month", "weekday", "default"], days_ago: ["when", "date", "date_long", "month", "weekday", "default"],
        number: ["plural", "ordinal", "default"], list: ["join", "default"], text: ["default"], bool: [] }[t] || []).includes(k);
    }
    if (fmt.selectedOptions[0]?.hidden) fmt.value = "";
  };
  fsel.onchange = syncFmt; syncFmt();
  return [h("div", { class: "insert" }, fsel, fmt, go),
    h("p", { class: "helptext" }, "Days fields read best with ", h("span", { class: "mono" }, "when"), " or ", h("span", { class: "mono" }, "date"), ". Use ", h("span", { class: "mono" }, "plural:person:people"), " after a number.")];
}

/* ------------------------------------------------------------------ rules */
function opsFor(type) {
  const all = S.meta.ops;
  const allow = { days_in: ["lte", "gte", "lt", "gt", "eq", "between", "exists", "missing"], days_ago: ["lte", "gte", "lt", "gt", "eq", "between", "exists", "missing"],
    number: ["lte", "gte", "lt", "gt", "eq", "ne", "between", "exists", "missing"], text: ["eq", "ne", "one_of", "contains", "not_contains", "exists", "missing"],
    list: ["contains", "not_contains", "exists", "missing"], bool: ["true", "false"] }[type] || all.map((o) => o[0]);
  return all.filter(([k]) => allow.includes(k));
}
/* Shows with: overlays ticked here show with this one, on Silo (even in the same slot)
   and in the preview. A pair works if either overlay lists the other. */
function openShowWith(open) {
  S.swOpen = open;
  const w = $("#swWrap");
  if (w) w.classList.toggle("open", open);
}
function showWithRow(ov) {
  const others = S.cfg.overlays.filter((o) => o.id !== ov.id);
  const label = h("span", { class: "t" });
  const btn = h("button", { class: "stack-btn sw-btn", type: "button" }, label);
  const sync = () => {
    const mine = others.filter((o) => paired(ov, o));
    label.textContent = mine.length ? mine.map((o) => o.name).join(", ") : "None";
    btn.classList.toggle("on", mine.length > 0);
  };
  const item = (o) => {
    const box = h("input", { type: "checkbox", tabindex: "-1" });
    const tags = [h("span", { class: "slot" }, o.slot || "Main")];
    if (!o.enabled) tags.push(h("span", { class: "tag", title: "Switched off, so it isn't drawn or uploaded" }, "Off"));
    const row = h("div", { class: "stack-item", role: "checkbox", tabindex: "0" }, box, h("span", { class: "nm" }, o.name), ...tags);
    const show = () => { const on = paired(ov, o); box.checked = on; row.classList.toggle("on", on); row.setAttribute("aria-checked", String(on)); };
    const flip = () => {
      snapshot();
      if (paired(ov, o)) {
        ov.show_with = (ov.show_with || []).filter((x) => x !== o.id);
        o.show_with = (o.show_with || []).filter((x) => x !== ov.id);
      } else ov.show_with = [...(ov.show_with || []), o.id];
      show(); sync(); markDirty(); drawOverlays(); drawCanvas();
    };
    row.onclick = flip;
    row.onkeydown = (e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } };
    show();
    return row;
  };
  const same = others.filter((o) => sameSlot(o, ov)), rest = others.filter((o) => !sameSlot(o, ov));
  const pop = h("div", { class: "stack-pop sw-pop" },
    h("div", { class: "stack-list" },
      same.length ? [h("div", { class: "menu-sep first" }, `Same slot (${ov.slot || "Main"})`),
        h("p", { class: "sw-hint" }, "Normally only one of these shows. Tick to let it show with this one."), same.map(item)] : null,
      rest.length ? [h("div", { class: "menu-sep" }, "Other slots"),
        h("p", { class: "sw-hint" }, "These stack anyway when they match. Tick to line them up together."), rest.map(item)] : null,
      others.length ? null : h("p", { class: "stack-empty" }, "There are no other overlays yet.")),
    h("p", { class: "stack-foot" }, "Ticked overlays are drawn on the poster with this one. Overlays higher in the list draw on top."));
  btn.onclick = (e) => { e.stopPropagation(); openShowWith(!S.swOpen); };
  pop.addEventListener("click", (e) => e.stopPropagation());
  sync();
  return h("div", { class: "row sw-row" }, h("label", {}, "Shows with"),
    h("div", { class: "stackpick sw-wrap" + (S.swOpen ? " open" : ""), id: "swWrap" }, btn, pop));
}
function drawRules() {
  const box = $("#rulesPanel");
  box.innerHTML = "";
  const ov = cur();
  const name = h("input", { type: "text", value: ov.name });
  name.addEventListener("focus", snapshot);
  name.addEventListener("input", () => { ov.name = name.value; markDirty(); drawOverlays(); });
  const slots = [...new Set(S.cfg.overlays.map((o) => o.slot).filter(Boolean))];
  const slot = h("input", { type: "text", value: ov.slot || "", list: "slotList" });
  slot.addEventListener("focus", snapshot);
  slot.addEventListener("input", () => { ov.slot = slot.value; markDirty(); drawOverlays(); drawCanvas(); });
  const seg = (key, opts) => h("div", { class: "seg" }, opts.map(([v, t]) => h("button", { class: ov[key] === v ? "on" : "",
    onclick: () => { snapshot(); ov[key] = v; markDirty(); drawRules(); drawOverlays(); drawCanvas(); } }, t)));

  box.append(sec("Overlay",
    h("div", { class: "row" }, h("label", {}, "Name"), name),
    h("div", { class: "row" }, h("label", {}, "Slot"), slot, h("datalist", { id: "slotList" }, slots.map((s) => h("option", { value: s })))),
    h("p", { class: "helptext", style: "padding-left:70px;margin-top:4px" }, "Same slot: only one shows, unless ticked under Shows with. Different slots stack."),
    showWithRow(ov),
    h("div", { class: "row" }, h("label", {}, "Applies to"), seg("applies", [["movie", "Movies"], ["series", "Shows"], ["both", "Both"]])),
    h("div", { class: "row" }, h("label"), h("button", { class: "btn ghost", style: "flex:1",
      title: "Apply just this overlay now: the titles it matches, and any that still carry it. Other titles are left alone.",
      onclick: () => startRun(false, { overlay: ov.id }) }, "Sync this overlay to Silo"))));

  const list = h("div", { class: "conds" });
  const f = previewFields();
  ov.conditions ||= [];
  ov.conditions.forEach((c, i) => {
    if (i > 0) list.append(h("div", { class: "joiner" }, ov.match === "any" ? "or" : "and"));
    const m = fieldMeta(c.field);
    const fsel = h("select", {}, h("option", { value: "" }, "Choose a value…"), fieldOptions(ov.applies));
    fsel.value = c.field || "";
    fsel.onchange = () => { snapshot(); c.field = fsel.value; const ops = opsFor(S.meta.types[c.field]); if (!ops.some(([k]) => k === c.op)) c.op = ops[0][0]; markDirty(); drawRules(); drawOverlays(); drawCanvas(); drawPreviewData(); };
    const osel = h("select", {}, opsFor(m?.type).map(([k, t]) => h("option", { value: k, selected: k === c.op }, t)));
    osel.onchange = () => { snapshot(); c.op = osel.value; markDirty(); drawRules(); drawOverlays(); drawCanvas(); };
    const needsVal = !["exists", "missing", "true", "false"].includes(c.op);
    const numeric = m && (m.type === "number" || m.type.startsWith("days")) && c.op !== "one_of";
    const valIn = (key, ph) => { const x = h("input", { type: numeric ? "number" : "text", step: "any", value: c[key] ?? "", placeholder: ph }); x.addEventListener("focus", snapshot);
      x.addEventListener("input", () => { c[key] = x.value; markDirty(); drawOverlays(); drawCanvas(); }); return x; };
    const unit = m && m.type.startsWith("days") ? "days" : m?.type === "list" || c.op === "one_of" ? "comma separated" : "";
    const src = m && !srcOn(m.source) ? h("div", { class: "off" }, `${m.source_name} is off — turn it on in Settings.`) : null;
    const now = c.field ? h("div", { class: "now" }, `${srcRow() ? "This title" : "Preview"}: ${plain(f[c.field]) || "no value"} ${c.field && check(c, f) ? "✓" : "✗"}`) : null;
    list.append(h("div", { class: "cond" },
      h("div", { class: "cond-tools" },
        copyMenu("Copy to", "Copy this rule to another overlay, or start a new one with it", (to) => copyRules([c], to), "right"),
        h("button", { class: "tool x", title: "Remove", onclick: () => { snapshot(); ov.conditions.splice(i, 1); markDirty(); drawRules(); drawOverlays(); drawCanvas(); drawPreviewData(); } }, "Remove")),
      fsel, needsVal ? h("div", { class: c.op === "between" ? "two" : "" }, osel, h("div", { class: c.op === "between" ? "two" : "" },
        valIn("value", unit || "value"), c.op === "between" ? valIn("value2", "and") : null)) : osel, src, now));
  });
  const noRules = !ov.conditions.some((c) => c.field);
  box.append(activeSection(ov));
  box.append(sec("Show it when",
    noRules && !hasActive(ov) ? h("p", { class: "warn" }, "Add at least one condition. An overlay without rules never appears on a poster.") : null,
    noRules && hasActive(ov) ? h("p", { class: "helptext" }, "No rules: every title it applies to gets it between its dates. Add a condition to narrow it down.") : null,
    h("div", { class: "row" }, h("label", {}, "Match"), seg("match", [["all", "All of these"], ["any", "Any of these"]])),
    h("div", { style: "margin-top:10px" }, list),
    h("button", { class: "btn ghost", style: "margin-top:10px;width:100%", onclick: () => { snapshot(); ov.conditions.push({ field: "", op: "lte", value: "" }); markDirty(); drawRules(); } }, "Add a condition"),
    noRules ? null : h("div", { class: "rules-copy" }, copyMenu("Copy all rules to…", "Copy every rule here to another overlay, or start a new overlay with them", (to) => copyRules(ov.conditions, to), "up"))));
}
/* "Active dates": part of the year, every year. Each end is a month and day, or a day counted from Easter. */
function activeSection(ov) {
  const on = hasActive(ov);
  const redraw = () => { markDirty(); drawRules(); drawOverlays(); drawCanvas(); drawMatch(); };
  const toggle = h("div", { class: "seg" }, [[false, "All year"], [true, "Between dates"]].map(([v, t]) => h("button", { class: on === v ? "on" : "",
    onclick: () => { if (on === v) return; snapshot(); if (v) ov.active = { from: "12-01", to: "12-31" }; else delete ov.active; redraw(); } }, t)));
  if (!on) return sec("Active dates", h("div", { class: "row" }, h("label", {}, "Shows"), toggle));
  const end = (key) => {
    const p = parseDay(ov.active[key]) || "01-01", isE = p.startsWith("easter");
    const [mo, d] = isE ? [0, Number(p.slice(6) || 0)] : p.split("-").map(Number);
    const msel = h("select", { "aria-label": key === "from" ? "From month" : "To month" },
      MON.map((m, i) => h("option", { value: i + 1, selected: !isE && mo === i + 1 }, m)), h("option", { value: 0, selected: isE }, "Easter"));
    const num = h("input", { type: "number", step: 1, min: isE ? -60 : 1, max: isE ? 60 : 31, value: d, class: "day",
      "aria-label": isE ? "Days from Easter Sunday" : "Day", title: isE ? "Days from Easter Sunday: -2 is Good Friday, 1 is Easter Monday" : "Day of the month" });
    num.addEventListener("focus", snapshot);
    const set = (m, n) => {
      const v = m ? `${String(m).padStart(2, "0")}-${String(Math.min(Math.max(1, n || 1), m === 2 ? 29 : [4, 6, 9, 11].includes(m) ? 30 : 31)).padStart(2, "0")}`
        : `easter${n > 0 ? "+" + Math.min(n, 60) : n < 0 ? "-" + Math.min(-n, 60) : ""}`;
      ov.active = { ...ov.active, [key]: v };
    };
    msel.onchange = () => { snapshot(); const m = Number(msel.value); set(m, m ? (isE ? 1 : d) : 0); redraw(); };
    num.addEventListener("change", () => { set(isE ? 0 : mo, Math.trunc(Number(num.value) || 0)); redraw(); });
    return h("div", { class: "active-end" }, msel, num, isE ? h("span", { class: "helptext" }, "days") : null);
  };
  const now = inSeason(ov.active);
  const wraps = (() => { const a = parseDay(ov.active.from), b = parseDay(ov.active.to); if (!a || !b) return false;
    const y = todayParts()[0], k = ([m, dd]) => m * 100 + dd; return k(dayMD(a, y)) > k(dayMD(b, y)); })();
  return sec("Active dates",
    h("div", { class: "row" }, h("label", {}, "Shows"), toggle),
    h("div", { class: "row" }, h("label", {}, "From"), end("from")),
    h("div", { class: "row" }, h("label", {}, "To"), end("to")),
    h("p", { class: "helptext", style: "padding-left:70px;margin-top:4px" },
      `Every year, both days included${wraps ? ", running over New Year" : ""}. ` + easterNote(ov.active) + (now ? "On now." : "Off now: it switches on by itself when the dates come round.")));
}
/* Easter moves, so say which days it means this year */
function easterNote(w) {
  const ends = [parseDay(w.from), parseDay(w.to)];
  if (!ends.some((e) => e && e.startsWith("easter"))) return "";
  const y = todayParts()[0], fmt = (e) => { const [m, d] = dayMD(e, y); return `${d} ${MON[m - 1]}`; };
  return `In ${y}: ${fmt(ends[0])} to ${fmt(ends[1])}. `;
}
function setSide(side) {
  S.side = side;
  $$(".side-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.side === side));
  $("#rulesPanel").classList.toggle("on", side === "rules");
  $("#designPanel").classList.toggle("on", side === "design");
}

function drawCopyMenu() {
  const m = $("#copyMenu");
  m.innerHTML = "";
  for (const o of S.cfg.overlays) {
    if (o.id === S.ovId) continue;
    m.append(h("button", { onclick: () => {
      snapshot();
      cur().layers = JSON.parse(JSON.stringify(o.layers)).map((l) => ({ ...l, id: uid() }));
      S.sel = null; markDirty(); drawAll(); m.classList.remove("open");
      toast(`Copied the design from ${o.name}. Ctrl Z to undo.`);
    } }, o.name));
  }
}

function drawAll() { setSide(S.side); drawOverlays(); drawRules(); drawLayers(); drawInspector(); drawPreviewData(); drawCanvas(); drawCopyMenu(); if (S.presets) drawNewMenu(); }

/* -------------------------------------------------------------- sources */
// the designer and the library page both ask for the library as the page opens: share one request
const libInFlight = {};
function getLibrary(refresh = false) {
  const k = refresh ? "fresh" : "any";
  return (libInFlight[k] ||= api("/api/library" + (refresh ? "?refresh=1" : "")).finally(() => delete libInFlight[k]));
}
async function loadSources() {
  const sel = $("#source");
  sel.innerHTML = "";
  sel.append(h("optgroup", { label: "Samples" },
    h("option", { value: "sample:series" }, "Descent (show)"),
    h("option", { value: "sample:movie" }, "Saltwater (movie)")));
  try {
    const res = await getLibrary();
    S.library = res.rows; S.libErrors = res.errors || {};
    const sorted = [...S.library].sort((a, b) => (b.overlays.length - a.overlays.length) || (a.title || "").localeCompare(b.title || ""));
    sel.append(h("optgroup", { label: "Your library" }, sorted.slice(0, 600).map((r) =>
      h("option", { value: r.content_id }, `${r.title}${r.overlays.length ? "  — " + r.overlays.map(ovName).join(", ") : ""}`))));
  } catch {
    sel.append(h("option", { value: "", disabled: true }, "Connect Silo in Settings to use your own posters"));
  }
  if (S.source.startsWith("sample:") && S.library && S.library.length && !S.pickedSource) {
    const ov = cur();
    const best = S.library.find((r) => r.overlays.includes(ov.id)) || S.library.find((r) => r.overlays.length) || S.library[0];
    S.source = best.content_id;
    $("#posterImg").src = `/api/poster/${encodeURIComponent(S.source)}`;
  }
  sel.value = S.source;
  PK.items = pickerItems();
  pickerLabel();
}
/* searchable poster picker (the hidden #source select stays the source of truth) */
const PK = { items: [], hi: 0, shown: [] };
function pickerItems() {
  const samples = [{ id: "sample:series", title: "Descent", sub: "Sample show", group: "Samples" }, { id: "sample:movie", title: "Saltwater", sub: "Sample movie", group: "Samples" }];
  const lib = (S.library || []).slice().sort((a, b) => (b.overlays.length - a.overlays.length) || (a.title || "").localeCompare(b.title || ""))
    .map((r) => ({ id: r.content_id, title: r.title || "?", group: "Your library",
      sub: [r.year, r.kind === "movie" ? "Movie" : "Show"].filter(Boolean).join(" · "), ovs: r.overlays.map(ovName).join(", ") }));
  return [...lib, ...samples];
}
function drawPickerList() {
  const q = $("#pickerQ").value.trim().toLowerCase();
  const all = PK.items.filter((it) => !q || it.title.toLowerCase().includes(q) || (it.ovs || "").toLowerCase().includes(q));
  PK.shown = all.slice(0, 80);
  PK.hi = clamp(PK.hi, 0, Math.max(0, PK.shown.length - 1));
  const list = $("#pickerList");
  let group = "";
  list.replaceChildren(...PK.shown.flatMap((it, i) => {
    const head = it.group !== group ? h("div", { class: "picker-group" }, (group = it.group)) : null;
    const row = h("button", { type: "button", class: "picker-item" + (i === PK.hi ? " hi" : "") + (it.id === S.source ? " cur" : ""),
      onmousedown: (e) => { e.preventDefault(); pickSource(it.id); } },
      h("span", { class: "t" }, it.title), h("span", { class: "s" }, it.sub), it.ovs ? h("span", { class: "o" }, it.ovs) : null);
    return [head, row].filter(Boolean);
  }), ...(all.length > PK.shown.length ? [h("div", { class: "picker-more" }, `${all.length - PK.shown.length} more. Keep typing to narrow it down.`)] : []),
  ...(!all.length ? [h("div", { class: "picker-more" }, "No titles match.")] : []));
  $(".picker-item.hi", list)?.scrollIntoView({ block: "nearest" });
}
function openPicker(open) {
  $("#picker").classList.toggle("open", open);
  if (open) { $("#pickerQ").value = ""; PK.hi = Math.max(0, PK.items.findIndex((it) => it.id === S.source)); drawPickerList(); $("#pickerQ").focus(); }
}
function pickSource(id) {
  openPicker(false);
  S.pickedSource = true;
  $("#source").value = id;
  setSource(id);
}
function pickerLabel() {
  const it = PK.items.find((x) => x.id === S.source);
  $("#pickerBtn").replaceChildren(h("span", { class: "t" }, it ? it.title : "Choose a poster"), it ? h("span", { class: "s" }, it.sub) : null);
}
function initPicker() {
  $("#pickerBtn").onclick = (e) => { e.stopPropagation(); openPicker(!$("#picker").classList.contains("open")); };
  $("#pickerPop").addEventListener("click", (e) => e.stopPropagation());
  document.addEventListener("click", () => openPicker(false));
  $("#pickerQ").oninput = () => { PK.hi = 0; drawPickerList(); };
  $("#pickerQ").onkeydown = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); PK.hi += e.key === "ArrowDown" ? 1 : -1; drawPickerList(); }
    else if (e.key === "Enter") { e.preventDefault(); if (PK.shown[PK.hi]) pickSource(PK.shown[PK.hi].id); }
    else if (e.key === "Escape") openPicker(false);
  };
}
const ovName = (id) => (S.cfg.overlays.find((o) => o.id === id) || {}).name || "?";
function setSource(src) {
  S.source = src;
  const row = srcRow();
  if (row && row.overlays.length && !row.overlays.includes(S.ovId)) S.ovId = row.overlays[0];
  $("#posterImg").src = `/api/poster/${encodeURIComponent(src)}`;
  if (PK.items.length) pickerLabel();
  drawAll();
  syncUrl(false);
}

/* -------------------------------------------------------------- library */
async function loadLibrary(refresh = false) {
  const tb = $("#libTable tbody");
  $("#libSub").textContent = "Loading…";
  $(".lib-body").querySelector(".blank")?.remove();
  try {
    const res = await getLibrary(refresh);
    S.library = res.rows; S.libErrors = res.errors || {};
  } catch (e) {
    S.library = null; tb.innerHTML = "";
    $("#libSub").textContent = "What each title would show today.";
    $("#libTable").style.display = "none";
    $(".lib-body").prepend(h("div", { class: "blank" }, h("h2", {}, "Can't reach Silo"), h("p", {}, e.message),
      h("p", {}, "Add your details in ", h("a", { href: "/settings/silo" }, "Settings"), ".")));
    return;
  }
  $("#libTable").style.display = "";
  const errs = Object.entries(S.libErrors).map(([k, e]) => `${k}: ${e}`);
  $("#libSub").textContent = `${S.library.length} titles · ${S.library.filter((r) => r.overlays.length).length} with an overlay today · ${S.library.filter((r) => r.applied.length).length} overlaid on Silo` + (errs.length ? ` · problems: ${errs.join("; ")}` : "");
  drawLibrary();
  // opened at /library/<title>: show that title
  const sel = S.view === "library" && S.libSel && S.library.find((r) => r.content_id === S.libSel);
  if (sel) { libPreview(sel); $("#libTable tr.on")?.scrollIntoView({ block: "center" }); }
}
function drawLibrary() {
  const tb = $("#libTable tbody");
  const q = $("#libSearch").value.toLowerCase();
  const f = $("#libFilter").value;
  tb.innerHTML = "";
  const rows = (S.library || []).filter((r) => (!q || (r.title || "").toLowerCase().includes(q)) &&
    (f === "all" || (f === "active" ? r.overlays.length || r.applied.length : f === "nodata" ? !r.sources.length : r.kind === f)));
  rows.sort((a, b) => (b.overlays.length - a.overlays.length) || (a.title || "").localeCompare(b.title || ""));
  for (const r of rows.slice(0, 800)) {
    const chips = r.overlays.map((id) => {
      const ov = S.cfg.overlays.find((o) => o.id === id);
      const t = ov && ov.layers.find((l) => l.type === "text" && l.visible !== false);
      return h("span", { class: "tag live", title: ov ? ov.name : "" }, t ? fill(t.text, r.fields) || ov.name : ovName(id));
    });
    tb.append(h("tr", { class: S.libSel === r.content_id ? "on" : "", onclick: () => libPreview(r) },
      h("td", {}, h("img", { class: "thumb", loading: "lazy", src: `/api/poster/${encodeURIComponent(r.content_id)}?w=90` })),
      h("td", {}, r.title, h("span", { class: "yr" }, `${r.year || ""} · ${r.kind === "movie" ? "Movie" : "Show"}`)),
      h("td", {}, chips.length ? h("div", { class: "chips" }, chips) : h("span", { class: "why" }, "—")),
      h("td", { class: "src-mini" }, r.sources.join(" · ") || "—"),
      h("td", { class: "silo-now" }, siloNow(r))));
  }
  if (!rows.length) tb.append(h("tr", {}, h("td", { colspan: 5, class: "why", style: "padding:28px" }, "Nothing matches.")));
  if (rows.length > 800) tb.append(h("tr", {}, h("td", { colspan: 5, class: "why", style: "padding:18px 28px" }, `Showing the first 800 of ${rows.length}. Search to find the rest.`)));
}
function siloNow(r) {
  const today = r.overlays.map(ovName).sort().join(" + ");
  const now = [...r.applied].sort().join(" + ");
  if (today !== now) return h("span", { class: "tag pending", title: now ? `Now: ${now}` : "Original poster" }, today ? "Changes next run" : "Restores next run");
  return now ? h("span", { class: "why", title: now }, r.applied.length === 1 ? "Overlaid" : `${r.applied.length} overlays`) : h("span", { class: "why" }, "Original");
}

async function libPreview(r) {
  S.libSel = r.content_id;
  syncUrl(true);
  drawLibrary();
  const box = $("#libPreview");
  box.innerHTML = "";
  const img = h("img", { alt: r.title });
  const names = r.overlays.map(ovName);
  box.append(img, h("h3", {}, r.title), h("p", { class: "why" }, names.length ? names.join(" + ") : "No overlay today"));
  if (matchMedia(PHONE_QUERY).matches) box.scrollIntoView({ block: "start", behavior: "smooth" }); // phones show it above the list
  box.append(h("button", { class: "btn ghost", onclick: () => { show("designer"); S.pickedSource = true; $("#source").value = r.content_id; setSource(r.content_id); } }, "Open in designer"));
  const chosen = r.overlays.map((id) => S.cfg.overlays.find((o) => o.id === id)).filter(Boolean)
    .sort((a, b) => S.cfg.overlays.indexOf(b) - S.cfg.overlays.indexOf(a));
  if (chosen.length) {
    try {
      const blob = await api("/api/render", { method: "POST", body: { source: r.content_id, layers: chosen.flatMap((o) => o.layers), vars: r.fields } });
      if (S.libSel === r.content_id) img.src = URL.createObjectURL(blob);
    } catch (e) { box.append(h("p", { class: "why" }, e.message)); }
  } else img.src = `/api/poster/${encodeURIComponent(r.content_id)}`;
  const data = Object.entries(r.fields).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && !v.length));
  box.append(h("div", { class: "insp-title", style: "margin-top:18px" }, "Data for this title"),
    h("pre", { class: "log", style: "padding:0;font-size:11px" }, data.map(([k, v]) => `${k.padEnd(28)} ${plain(v)}`).join("\n")));
}

/* ------------------------------------------------------------- activity */
let pollT;
async function startRun(dry, only = {}) {
  if (S.dirty) await save();
  try { await api("/api/run", { method: "POST", body: { dry, ...only } }); show("activity"); poll(); watchRun(); }
  catch (e) { toast(e.message, true); }
}
// Movies-only / Shows-only buttons, shown only for the kinds Placarrd reads from Silo
function drawRunButtons() {
  const silo = S.cfg?.silo || {};
  $("#runMoviesBtn").style.display = silo.movies === false ? "none" : "";
  $("#runShowsBtn").style.display = silo.series === false ? "none" : "";
}
// "42% · about 3 min left", from how fast the run has gone so far (null until there's enough to go on)
function runPace(r) {
  const [done, total] = r.progress || [0, 0];
  if (!total) return null;
  const pct = Math.floor((done / total) * 100);
  const since = r.progress_since || r.started;
  const spent = since ? Date.now() / 1000 - since : 0;
  if (done >= total || done < 3 || spent < 5) return `${pct}%`;
  const left = (spent / done) * (total - done);
  const t = left < 60 ? "under a minute" : left < 5400 ? `${Math.round(left / 60)} min` : `${(left / 3600).toFixed(1)} h`;
  return `${pct}% · about ${t} left`;
}
// What's running, in words: "Applying Movies overlays", "Restoring posters", "Dry run"…
function runLabel(r) {
  if (r.scope === "restore") return "Restoring posters";
  if (r.scope === "collections") return r.dry ? "Collections dry run" : "Syncing collections";
  return (r.dry ? "Dry run" : "Applying") + (r.scope ? ` ${r.scope}` : "");
}
let chipT;
async function watchRun() {
  clearTimeout(chipT);
  const r = await api("/api/run").catch(() => null);
  const chip = $("#runningChip");
  if (r && r.running) {
    const [done, total] = r.progress || [0, 0];
    const pace = runPace(r);
    chip.textContent = runLabel(r) + (pace ? ` · ${pace}` : total ? ` ${done}/${total}` : "");
    chip.title = total ? `${done} of ${total} titles` : "";
    chip.style.display = "";
    chipT = setTimeout(watchRun, 2500);
  } else {
    if (chip.style.display === "" && r) { toast(r.dry ? "Dry run finished" : "Run finished"); if (S.library) loadLibrary(); }
    chip.style.display = "none";
  }
}
async function poll() {
  clearTimeout(pollT);
  const r = await api("/api/run").catch(() => null);
  if (!r) return;
  const sm = r.summary || {};
  $("#counts").innerHTML = ["applied", "restored", "unchanged", "skipped", "failed"].map((k) => `<div><b>${sm[k] ?? "–"}</b><span>${k}</span></div>`).join("");
  const logEl = $("#log");
  const atEnd = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 40;
  logEl.textContent = (r.log || []).join("\n") || "Nothing has run yet.";
  if (atEnd) logEl.scrollTop = logEl.scrollHeight; // follow new lines unless you've scrolled up to read
  const [done, total] = r.progress || [0, 0];
  const pct = total ? Math.round((done / total) * 100) : 0;
  $("#progress").style.display = r.running && total ? "" : "none";
  $("#progress span").style.width = pct + "%";
  const pace = r.running ? runPace(r) : null;
  const what = runLabel(r) + (r.dry ? " — nothing is uploaded" : "");
  $("#actSub").textContent = r.running ? `${what} · ${done} of ${total} ${r.scope === "restore" ? "posters" : "titles"}${pace ? ` · ${pace}` : ""}`
    : r.finished ? `Last ${r.scope === "restore" ? "restore" : r.scope === "collections" ? "collections sync" : `${r.dry ? "dry run" : "run"}${r.scope ? ` of ${r.scope}` : ""}`} finished ${new Date(r.finished * 1000).toLocaleTimeString()}.` : "No runs yet since the container started.";
  const cancel = $("#cancelRunBtn");
  cancel.style.display = r.running && r.scope !== "collections" ? "" : "none";
  if (!r.running) { cancel.disabled = false; cancel.textContent = "Cancel"; }
  $("#restoreBtn").disabled = !!r.running;
  if (r.running) pollT = setTimeout(poll, 1200);
}

/* ------------------------------------------------------------- settings
   Settings is a list of pages in groups, shown as a sidebar. To add a page, add an entry to
   settingsPages():
     { key, group, label, about, sections: () => [card(...), ...], status?: () => "ok"|"bad"|"on"|"off"|"new" }
   key is its address (/settings/<key>). group puts it under a heading in the sidebar; a new
   group appears in GROUP_ORDER's place, or at the end. Each section is a card() of field() rows. */
const GROUP_ORDER = ["General", "Connections", "Automation", "System"];
function field(obj, key, lab, type = "text", hint, choices) {
  let i;
  if (type === "bool") {
    const box = h("input", { type: "checkbox", checked: !!obj[key] });
    box.onchange = () => { obj[key] = box.checked; markDirty(); };
    i = h("span", {}, box);
  } else if (type === "choice") {
    // choices: [[value, label], ...]
    i = h("select", { onchange: (e) => { obj[key] = e.target.value; markDirty(); } },
      (choices || []).map(([v, t]) => h("option", { value: v, selected: v === obj[key] }, t)));
  } else {
    i = h("input", { type: type === "secret" ? "password" : type, value: obj[key] ?? "", autocomplete: "off", spellcheck: "false" });
    i.addEventListener("input", () => { obj[key] = type === "number" ? Number(i.value) : i.value; markDirty(); });
  }
  return [h("label", { class: "frow" }, h("span", {}, lab), i), hint ? h("div", { class: "frow" }, h("span"), h("div", { class: "hint" }, hint)) : null];
}
const note = (...kids) => h("div", { class: "frow" }, h("span"), h("div", { class: "hint" }, ...kids));
function testBtn(key) {
  const res = h("span", { class: "res" });
  const b = h("button", { class: "btn ghost", onclick: async () => {
    await save(); res.className = "res"; res.textContent = "Testing…";
    const r = await api(`/api/test/${key}`, { method: "POST" }).catch((e) => ({ ok: false, detail: e.message }));
    res.className = "res " + (r.ok ? "ok" : "bad"); res.textContent = r.detail;
  } }, "Save and test");
  return h("div", { class: "frow test-row" }, h("span"), h("div", { style: "display:flex;gap:10px;align-items:center" }, b, res));
}
/* a card on a settings page. toggle: [obj, key] gives it an on/off switch that greys out its rows */
function card(title, opts = {}, ...rows) {
  const t = opts.toggle;
  const on = t ? !!t[0][t[1]] : true;
  const sw = t ? h("button", { class: "switch" + (on ? " on" : ""), title: on ? "On" : "Off",
    onclick: () => { t[0][t[1]] = !on; markDirty(); drawSettings(); } }) : null;
  return h("div", { class: "set-sec" + (on ? "" : " disabled"), "data-card": opts.key || null },
    h("h2", { class: "src-head" }, title, sw),
    opts.about ? h("p", { class: "about" }, opts.about) : null,
    ...rows.flat(Infinity).filter(Boolean));
}
function sourceSections(s) {
  const conf = S.cfg.sources[s.key] ||= { enabled: false };
  return [card(s.name, { toggle: [conf, "enabled"] },
    s.settings.map(([k, lab, t]) => field(conf, k, lab, t, s.hints?.[k], s.choices?.[k])),
    s.key === "placeholders" ? liveHint() : null,
    s.help ? note(s.help) : null,
    testBtn(s.key)),
    s.key === "placeholders" ? card("On Silo now", {}, placeholderList()) : null];
}
function settingsPages() {
  const c = S.cfg;
  const conn = (k) => () => k !== "silo" && !c.sources[k]?.enabled ? "off" : S.conn?.[k] ? (S.conn[k].ok ? "ok" : "bad") : "on";
  const pages = [
    { key: "general", group: "General", label: "General", about: "Basics that apply everywhere.",
      sections: () => [
        card("Time zone", {}, field(c, "timezone", "Time zone", "text", "IANA name, e.g. Europe/London. Day counts such as “in 3 days” flip at midnight here.")),
        card("Setup", { about: "Walks through connecting Silo and your services, the schedule and your first overlays. Nothing you've made is lost." },
          h("div", { class: "frow" }, h("span"), h("div", {}, h("button", { class: "btn ghost", onclick: async () => { if (S.dirty) await save(); openWizard(); } }, "Run the setup wizard again"))),
          note("Settings are saved to ", h("span", { class: "mono" }, "/data/config.json"), ".")),
      ] },
    { key: "silo", group: "Connections", label: "Silo", status: conn("silo"), about: "Where posters are read from and uploaded to.",
      sections: () => [card("Silo", { about: "Needs an admin API key." },
        field(c.silo, "url", "Address", "text", "e.g. http://192.168.1.20:8090"),
        field(c.silo, "api_key", "API key", "secret"),
        field(c.silo, "series", "Shows", "bool"), field(c.silo, "movies", "Movies", "bool"),
        field(c.silo, "library_id", "Library ID", "text", "Optional. Empty means every library."),
        testBtn("silo")),
        card("Advanced", { about: "Only change these if Silo sits behind a proxy that expects something different." },
          field(c.silo, "auth_header", "Auth header"), field(c.silo, "auth_prefix", "Auth prefix", "text", "Defaults: Authorization / “Bearer ”."))] },
    ...S.meta.sources.map((s) => ({
      key: s.key, group: s.group || (s.key === "placeholders" ? "Automation" : "Connections"),
      label: s.key === "placeholders" ? "Coming soon" : s.name, about: s.about, status: conn(s.key), sections: () => sourceSections(s) })),
    { key: "schedule", group: "Automation", label: "Schedule", about: "When Placarrd checks your library and updates posters on its own.",
      sections: () => [card("Runs", { toggle: [c.schedule, "enabled"] },
        field(c.schedule, "time", "Daily run at", "time"),
        field(c.schedule, "every_hours", "Also check every", "number", "Hours. 0 turns it off. Unchanged posters are never re-uploaded."),
        c.schedule.armed ? null : note("Automatic runs start after you press Apply to Silo for the first time, so nothing is uploaded before you've checked the designs."))] },
    { key: "webhooks", group: "Automation", label: "Webhooks", status: () => (c.webhooks?.enabled ? "on" : "off"),
      about: "Update a title the moment Sonarr or Radarr changes it.", sections: () => [webhookSettings()] },
    { key: "api", group: "System", label: "API", about: "Let other programs drive Placarrd through its REST API.", sections: () => [apiSettings()] },
    { key: "updates", group: "System", label: "Updates", status: () => (S.updates?.update_available ? "new" : null),
      about: "The version you're running, and whether there's a newer one.", sections: updateSections },
  ];
  // order within a group: as listed above, except the coming-soon page sits after Schedule and Webhooks
  return pages.sort((a, b) => (GROUP_ORDER.indexOf(a.group) + 99) % 99 - (GROUP_ORDER.indexOf(b.group) + 99) % 99
    || (a.key === "placeholders") - (b.key === "placeholders"));
}
const settingsPage = (key) => { const ps = settingsPages(); return ps.find((p) => p.key === key) || ps[0]; };
function settingsNav(page) {
  const pages = settingsPages();
  const groups = [...new Set(pages.map((p) => p.group))];
  const tips = { ok: "Connected", bad: "Not connecting", on: "On", off: "Off", new: "Update available" };
  return h("nav", { class: "set-nav" },
    groups.map((gr) => h("div", { class: "set-group" }, h("div", { class: "set-glabel" }, gr),
      pages.filter((p) => p.group === gr).map((p) => {
        const st = p.status?.();
        return h("a", { href: `/settings/${p.key}`, class: "set-link" + (p.key === page.key ? " on" : ""), "data-page": p.key },
          h("span", {}, p.label), st ? h("i", { class: "dot " + st, title: tips[st] }) : null);
      }))),
    h("a", { class: "set-ver", href: "/settings/updates" }, versionLabel()));
}
function drawSettingsNav() {
  const nav = $("#settings .set-nav");
  if (!nav) return;
  const fresh = settingsNav(settingsPage(S.setSec));
  nav.replaceWith(fresh);
  fresh.scrollLeft = nav.scrollLeft; // on phones the nav is a sideways row: keep its place
  if (!fresh.scrollLeft) requestAnimationFrame(revealSetLink);
}
function revealSetLink() {
  // on phones the nav is a sideways row: bring the open page's tab into view
  const nav = $("#settings .set-nav"), on = nav && $(".set-link.on", nav);
  if (!on || nav.scrollWidth <= nav.clientWidth) return;
  const n = nav.getBoundingClientRect(), r = on.getBoundingClientRect();
  nav.scrollLeft += r.left - n.left - (n.width - r.width) / 2;
}
function drawSettings() {
  const g = $("#settings");
  const page = settingsPage(S.setSec);
  const scroll = $(".set-main", g)?.scrollTop || 0, same = g.dataset.page === page.key;
  g.dataset.page = page.key;
  const main = h("div", { class: "set-main" }, h("div", { class: "set-page", "data-sec": page.key },
    h("header", { class: "set-head" }, h("div", { class: "set-crumb" }, page.group), h("h1", {}, page.label), page.about ? h("p", {}, page.about) : null),
    page.sections()));
  const navScroll = $(".set-nav", g)?.scrollLeft || 0;
  g.replaceChildren(settingsNav(page), main);
  if (same) { main.scrollTop = scroll; $(".set-nav", g).scrollLeft = navScroll; }
  if (!same || !navScroll) requestAnimationFrame(revealSetLink);
}
function versionLabel() {
  const v = S.version;
  if (!v) return "";
  return [`Placarrd ${v.version}`, v.short_commit ? h("span", { class: "mono" }, ` · ${v.short_commit}`) : null];
}

/* ---- updates */
async function checkUpdates(force) {
  try { S.updates = await api(`/api/updates${force ? "?force=true" : ""}`); }
  catch (e) { S.updates = { error: e.message, summary: "Couldn't check for updates." }; }
  const chip = $("#updateChip");
  chip.style.display = S.updates.update_available ? "" : "none";
  chip.title = S.updates.summary || "";
  return S.updates;
}
function updateSections() {
  const v = S.version || {}, u = S.updates;
  const fmt = (t) => t ? new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
  const built = { release: "Release image", main: "Built from the main branch", dev: "Running from source" }[v.channel] || "";
  const res = h("div", { class: "upd-res" });
  const draw = () => {
    if (!S.updates) { res.replaceChildren(h("span", { class: "hint" }, "Not checked yet.")); return; }
    const u = S.updates;
    const when = u.checked_at ? `Checked ${new Date(u.checked_at * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}` : "";
    res.replaceChildren(
      h("div", { class: "upd-sum " + (u.error ? "bad" : u.update_available ? "new" : "ok") }, u.error || u.summary),
      when ? h("div", { class: "hint" }, when) : null);
  };
  draw();
  const btn = h("button", { class: "btn", onclick: async () => {
    btn.disabled = true; btn.textContent = "Checking…";
    await checkUpdates(true);
    btn.disabled = false; btn.textContent = "Check for updates";
    drawSettings();
  } }, "Check for updates");
  const out = [card("Version", {},
    h("div", { class: "upd-ver" }, h("b", {}, v.version || "?"), h("span", {}, [built, v.short_commit ? ` · ${v.short_commit}` : "", v.built ? ` · ${fmt(v.built)}` : ""].join(""))),
    h("div", { class: "upd-row" }, btn, res))];
  if (u && u.update_available) {
    const changes = u.main?.behind_by ? u.main.changes : null;
    const rel = u.latest_release;
    const cmd = "docker compose pull && docker compose up -d";
    const copy = h("button", { class: "btn ghost", onclick: async () => {
      try { await navigator.clipboard.writeText(cmd); toast("Copied"); } catch { toast("Select the command and copy it", true); }
    } }, "Copy");
    out.push(card("What's new", {},
      changes ? h("ul", { class: "upd-list" }, changes.map((c) => h("li", {}, h("span", { class: "mono" }, c.pr ? `#${c.pr}` : c.sha), " ", c.message)))
        : rel ? h("pre", { class: "upd-notes" }, rel.notes || "No notes for this release.") : null,
      h("div", { class: "upd-links" }, changes && u.main.url ? h("a", { href: u.main.url, target: "_blank", rel: "noopener" }, "See every change on GitHub")
        : rel?.url ? h("a", { href: rel.url, target: "_blank", rel: "noopener" }, `Release ${rel.version} on GitHub`) : null)),
      card("How to update", { about: "Placarrd runs in Docker, so an update is a new image. Your settings, overlays and poster backups live in /data and carry over." },
        h("div", { class: "copy-row" }, h("input", { type: "text", readonly: true, value: cmd, class: "mono", onfocus: (e) => e.target.select() }), copy),
        h("p", { class: "hint upd-hint" }, "Run it in the folder with your docker-compose.yml. In Portainer, open the stack and use Pull and redeploy.")));
  } else if (u && u.latest_release) {
    out.push(card("Latest release", {}, h("div", { class: "upd-links" },
      h("a", { href: u.latest_release.url, target: "_blank", rel: "noopener" }, `${u.latest_release.name || u.latest_release.version}`),
      u.latest_release.published ? ` · ${fmt(u.latest_release.published)}` : "")));
  }
  S.cfg.updates ||= { auto_check: true };
  out.push(card("Automatic checks", { toggle: [S.cfg.updates, "auto_check"],
    about: "Check GitHub for a newer version when Placarrd opens, at most every 6 hours, and show Update available at the top. Nothing is downloaded or installed on its own." }));
  return out;
}
function apiSettings() {
  // the public REST API (/api/v1) for Home Assistant, n8n, Homepage, scripts and other *arr tools
  const secEl = h("div", { class: "set-sec", "data-sec": "api" });
  const inp = h("input", { type: "password", readonly: true, value: "", spellcheck: "false", onfocus: (e) => e.target.select() });
  const show = h("button", { class: "btn ghost", onclick: () => { const hid = inp.type === "password"; inp.type = hid ? "text" : "password"; show.textContent = hid ? "Hide" : "Show"; } }, "Show");
  const copy = h("button", { class: "btn ghost", onclick: async () => {
    try { await navigator.clipboard.writeText(inp.value); toast("API key copied"); }
    catch { inp.type = "text"; inp.focus(); inp.select(); toast("Press Ctrl+C (or ⌘C) to copy"); }
  } }, "Copy");
  const fresh = h("button", { class: "btn ghost", onclick: async () => {
    if (!confirm("Make a new API key? The old one stops working, so anything using it needs the new one.")) return;
    const r = await api("/api/apikey", { method: "POST" }).catch((e) => toast(e.message, true));
    if (r) { inp.value = r.key; toast("New API key made"); }
  } }, "New key");
  const envNote = h("div", { class: "hint", style: "display:none" }, "Set by PLACARRD_API_KEY in your Docker settings. Change it there.");
  api("/api/apikey").then((r) => { inp.value = r.key; if (r.from_env) { fresh.style.display = "none"; envNote.style.display = ""; } }).catch(() => {});
  const ex = (s) => h("code", { class: "api-ex" }, s);
  secEl.append(
    h("h2", {}, "API"),
    h("p", { class: "about" }, "Other programs can do anything Placarrd's pages do: start a run, check status, refresh one title, put a label like “Requested by Sam” on a poster, change overlays and settings, and back everything up. Useful for Home Assistant, n8n, Homepage, Uptime Kuma and scripts."),
    h("div", { class: "frow" }, h("span", {}, "API key"), h("div", {}, h("div", { class: "copy-row" }, inp), h("div", { style: "display:flex;gap:10px;margin-top:8px" }, show, copy, fresh), envNote)),
    h("div", { class: "frow" }, h("span"), h("div", { class: "hint" },
      "Send it as an X-Api-Key header (or Authorization: Bearer, or ?apikey= for tools that only take an address). It works even when Placarrd has a login.")),
    h("div", { class: "frow wh-top" }, h("span", {}, "Docs"), h("div", {},
      h("a", { class: "btn ghost", href: "/api/docs", target: "_blank", rel: "noopener" }, "Open the API docs"),
      h("div", { class: "hint", style: "margin-top:8px" }, "Every endpoint, with examples. Press Authorize there and paste the key to try them out."))),
    h("div", { class: "frow wh-top" }, h("span", {}, "Examples"), h("div", { class: "hint api-exs" },
      h("div", {}, "Status for a dashboard (no key needed for /health):"), ex(`GET ${location.origin}/api/v1/status`),
      h("div", {}, "Start a run:"), ex("POST /api/v1/runs   {\"dry\": false}"),
      h("div", {}, "Label a movie by its TMDB id, and redraw its poster now:"), ex("PUT /api/v1/titles/movie/tmdb/603/labels/requested   {\"text\": \"Requested by Sam\", \"expires_in_days\": 14}"),
      h("div", {}, "Then show it with an overlay whose rule is ", h("b", {}, "Labels set through the API contains requested"), " and text {api.text}."))));
  return secEl;
}
function webhookSettings() {
  // Sonarr/Radarr → Connect → Webhook: refresh just that title the moment it changes
  const wh = S.cfg.webhooks ||= { enabled: true };
  const secEl = h("div", { class: "set-sec" + (wh.enabled ? "" : " disabled") });
  const sw = h("button", { class: "switch" + (wh.enabled ? " on" : ""), onclick: () => { wh.enabled = !wh.enabled; markDirty(); drawSettings(); } });
  const urlFor = (app) => `${location.origin}/api/webhook/${app}?token=${encodeURIComponent(wh.token || "")}`;
  const urlRow = (app, name) => {
    const inp = h("input", { type: "text", readonly: true, value: urlFor(app), spellcheck: "false", onfocus: (e) => e.target.select() });
    const copy = h("button", { class: "btn ghost", onclick: async () => {
      try { await navigator.clipboard.writeText(inp.value); toast(`${name} address copied`); }
      catch { inp.focus(); inp.select(); toast("Press Ctrl+C (or ⌘C) to copy"); }
    } }, "Copy");
    return h("div", { class: "frow" }, h("span", {}, `${name} address`), h("div", { class: "copy-row" }, inp, copy));
  };
  const steps = (name, triggers) => h("li", {}, h("b", {}, name), ": Settings → Connect → + → Webhook. Name it Placarrd, tick ",
    triggers.map((t, i) => [i ? (i === triggers.length - 1 ? " and " : ", ") : "", h("b", {}, t)]),
    `, paste the ${name} address above into URL, leave Method on POST, then press Test and Save.`);
  const log = h("div", { class: "hint wh-log" }, "Loading…");
  const loadLog = () => api("/api/webhooks").then((r) => {
    if (r.token && r.token !== wh.token) { wh.token = r.token; drawSettings(); return; }
    const when = (t) => new Date(t * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    log.replaceChildren(...(r.events.length
      ? r.events.slice(0, 10).map((e) => h("div", {}, h("span", { class: "wh-when" }, when(e.at)), ` ${{ sonarr: "Sonarr", radarr: "Radarr", api: "API" }[e.app] || e.app} · ${e.event}${e.title ? ` · ${e.title}` : ""}: `, e.status))
      : ["Nothing received since Placarrd started. Press Test in Sonarr or Radarr to check the connection."]));
  }).catch(() => log.replaceChildren("Couldn't load recent webhooks."));
  loadLog();
  const fresh = h("button", { class: "btn ghost", onclick: async () => {
    if (!confirm("Make a new webhook address? The old one stops working, so you'll need to paste the new one into Sonarr and Radarr.")) return;
    const r = await api("/api/webhooks/token", { method: "POST" }).catch((e) => toast(e.message, true));
    if (r) { wh.token = r.token; toast("New address made. Update Sonarr and Radarr."); drawSettings(); }
  } }, "New address");
  secEl.append(
    h("h2", { class: "src-head" }, "Sonarr and Radarr webhooks", sw),
    h("p", { class: "about" }, "Sonarr and Radarr tell Placarrd the moment something is imported, upgraded, renamed or deleted, and only that show or movie is updated: its poster is redrawn and its coming-soon placeholder removed. Scheduled runs carry on as normal."),
    urlRow("sonarr", "Sonarr"), urlRow("radarr", "Radarr"),
    h("div", { class: "frow" }, h("span"), h("div", { class: "hint" },
      "If Sonarr or Radarr run on another machine or in another container, swap the start of the address for one they can reach, such as http://192.168.1.20:7272 or http://placarrd:7272 on a shared Docker network. Keep the ?token= part.")),
    h("div", { class: "frow wh-top" }, h("span", {}, "Set up"), h("ol", { class: "wh-steps" },
      steps("Sonarr", ["On File Import", "On File Upgrade", "On Rename", "On Series Delete", "On Episode File Delete"]),
      steps("Radarr", ["On File Import", "On File Upgrade", "On Rename", "On Movie Delete", "On Movie File Delete"]))),
    h("div", { class: "frow" }, h("span"), h("div", { class: "hint" },
      "A brand new title needs Silo to scan it first, so Placarrd checks again after 2, 10 and 30 minutes if it isn't on Silo yet. Nothing is uploaded until you've pressed Apply to Silo once.")),
    h("div", { class: "frow wh-top" }, h("span", {}, "Recent"), h("div", {}, log,
      h("div", { style: "display:flex;gap:10px;margin-top:8px" }, h("button", { class: "btn ghost", onclick: loadLog }, "Refresh"), fresh))));
  return secEl;
}
function liveHint() {
  // how plays of placeholders are being noticed: straight away, or every 15 seconds
  const el = h("div", { class: "hint ph-live" });
  api("/api/placeholders/live").then((s) => {
    const last = s.last ? ` Last cleared: ${s.last.title || s.last.content_id}.` : "";
    el.textContent = s.mode === "live" ? "Plays are cleared the moment they end (Silo tells Placarrd)." + last
      : s.mode === "polling" ? "Plays are cleared within 15 seconds of ending (checking Silo's playback history)." + last
      : s.mode === "retrying" ? `Can't reach Silo's events right now (${s.detail || "retrying"}); the next run clears any plays.`
      : "";
  }).catch(() => {});
  return el;
}
function placeholderList() {
  // what's on Silo as a placeholder right now: a dense table, the first 10 rows until "Show all"
  const SHOW = 10;
  const box = h("div", { class: "ph-list" }, h("div", { class: "hint" }, "Loading placeholders…"));
  const RELEASE = { cinema: "In cinemas", digital: "On digital", physical: "On disc", premiere: "Premieres" };
  const day = 864e5, today = new Date(new Date().toDateString());
  const date = (r) => r.release ? new Date(r.release).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
  const until = (r) => {
    if (!r.release) return "";
    const n = Math.round((new Date(new Date(r.release).toDateString()) - today) / day);
    return n < 0 ? "out" : n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`;
  };
  api("/api/placeholders").then((rows) => {
    if (!rows.length) { box.replaceChildren(h("div", { class: "hint" }, "None made yet. They're added on the next run (after your first Apply to Silo).")); return; }
    let all = false;
    const body = h("tbody");
    const more = h("button", { class: "tool ph-more", type: "button" });
    const draw = () => {
      body.replaceChildren(...(all ? rows : rows.slice(0, SHOW)).map((r) => h("tr", {},
        h("td", { class: "ph-title", title: r.title || "" }, r.title || "Untitled", r.year ? h("span", { class: "yr" }, r.year) : null,
          r.reason ? h("span", { class: "ph-why" }, r.reason) : null),
        h("td", { class: "ph-kind" }, r.kind === "movie" ? "Movie" : "Show"),
        h("td", { class: "ph-type" }, RELEASE[r.release_type] || (r.release ? "Out" : "Not in library")),
        h("td", { class: "ph-date" }, date(r), r.release ? h("span", {}, until(r)) : null))));
      more.textContent = all ? "Show fewer" : `Show all ${rows.length}`;
      more.style.display = rows.length > SHOW ? "" : "none";
    };
    more.onclick = () => { all = !all; draw(); };
    draw();
    const rm = h("button", { class: "btn ghost", type: "button", onclick: async () => {
      if (!confirm(`Delete all ${rows.length} placeholder folders? Turn placeholders off first if you don't want them made again on the next run.`)) return;
      const r = await api("/api/placeholders/remove", { method: "POST" }).catch((e) => ({ ok: false, detail: e.message }));
      toast(r.ok ? `Removed ${r.removed} placeholders` : "Couldn't remove them: " + r.detail, !r.ok);
      drawSettings();
    } }, "Remove all placeholders");
    box.replaceChildren(
      h("div", { class: "ph-bar" }, h("span", {}, h("b", {}, String(rows.length)), ` placeholder${rows.length === 1 ? "" : "s"} on Silo, soonest first`), rm),
      h("table", { class: "ph-table" }, h("thead", {}, h("tr", {}, h("th", {}, "Title"), h("th", {}, "Type"), h("th", {}, "Release"), h("th", {}, "Date"))), body),
      more);
  }).catch(() => box.replaceChildren(h("div", { class: "hint" }, "Couldn't load the placeholders.")));
  return box;
}
async function checkConn() {
  const r = await api("/api/check").catch(() => ({}));
  const names = { silo: "Silo", ...Object.fromEntries(S.meta.sources.map((s) => [s.key, s.name])) };
  S.conn = r;
  if (S.view === "settings" && !W.el) $$("#settings .set-link .dot").length && drawSettingsNav();
  $("#setup").style.display = r.silo && r.silo.ok ? "none" : "";
  drawConn(r, names);
}
/* the header's service status: one "8 services: Healthy" item, with any that are failing
   named beside it in red. The item opens the full list; each name links to its settings. */
function drawConn(r, names) {
  const all = Object.entries(r).map(([k, v]) => ({ key: k, name: names[k] || k, ok: !!v.ok, error: v.error || "" }));
  const bad = all.filter((x) => !x.ok), good = all.length - bad.length;
  const why = (x) => x.ok ? "Connected" : x.error || "Not connected";
  const plural = (n) => `service${n === 1 ? "" : "s"}`;
  const box = $("#conn");
  if (!all.length) { box.replaceChildren(); return; }
  const pop = h("div", { class: "menu right conn-pop" },
    h("div", { class: "conn-pop-head" }, bad.length ? `${good} of ${all.length} healthy` : `All ${all.length} healthy`),
    [...all.filter((x) => x.ok), ...bad].map((x) => h("a", { href: `/settings/${x.key}`, class: "conn-row " + (x.ok ? "ok" : "bad") },
      h("i"), h("span", {}, x.name), h("small", {}, why(x)))),
    h("a", { href: "/settings/silo", class: "conn-more" }, "Open settings"));
  const n = good || all.length;
  const sum = h("button", { class: "conn-sum " + (bad.length ? (good ? "part" : "bad") : "ok"), type: "button",
    title: bad.length ? `${good} of ${all.length} services healthy` : `All ${all.length} services healthy`,
    onclick: (e) => { e.stopPropagation(); $$(".menu").forEach((m) => m !== pop && m.classList.toggle("open", false)); pop.classList.toggle("open"); } },
    h("i"), h("b", {}, String(n)), h("span", { class: "conn-long" }, ` ${plural(n)}:`), h("span", { class: "conn-word" }, good ? " Healthy" : " Failing"));
  pop.addEventListener("click", (e) => { if (e.target.closest("a")) pop.classList.toggle("open", false); else e.stopPropagation(); });
  // opens on hover or click, and never sticks: it closes when the pointer leaves or anything else is clicked
  const wrap = h("div", { class: "menu-wrap conn-wrap" }, sum, pop);
  let t;
  wrap.addEventListener("pointerenter", (e) => { if (e.pointerType !== "mouse") return; clearTimeout(t); $$(".menu").forEach((m) => m !== pop && m.classList.toggle("open", false)); pop.classList.toggle("open", true); });
  wrap.addEventListener("pointerleave", (e) => { if (e.pointerType !== "mouse") return; t = setTimeout(() => pop.classList.toggle("open", false), 150); });
  box.replaceChildren(...[wrap,
    ...(good ? bad.map((x) => h("a", { class: "conn-bad" + (bad.length > 1 ? " named" : ""), href: `/settings/${x.key}`, title: `${x.name}: ${why(x)}` }, h("i"), x.name)) : []),
    // on a phone, two or more failing services share one chip that opens the list
    good && bad.length > 1 ? h("button", { class: "conn-bad conn-badn", type: "button", onclick: (e) => { e.stopPropagation(); pop.classList.toggle("open"); } }, h("i"), `${bad.length} failing`) : null].filter(Boolean));
}

/* ------------------------------------------------------------ setup wizard */
const W = { step: 0, picked: null, results: {}, el: null };
const SILO_HELP = "An admin API key from Silo's settings. Placarrd reads your catalog and uploads posters with it.";
const PATHS = { templates: ["templates"], scratch: ["s-trigger", "s-when", "s-style", "s-text"], keep: [] };
function wizSteps() { return ["welcome", "silo", "pick", ...W.picked, "schedule", "start", ...PATHS[W.path || "templates"], "done"]; }
/* ---- guided first overlay: helpers ---- */
const ALWAYS_ON = ["silo", "api"]; // sources with no on/off switch
const srcOn = (src) => ALWAYS_ON.includes(src) || !!S.cfg.sources[src]?.enabled;
function needs(ov) {
  // the services an overlay's rules read from; "any" rules only need one of them
  const srcs = [...new Set((ov.conditions || []).map((c) => fieldMeta(c.field)?.source).filter((s) => s && !ALWAYS_ON.includes(s)))];
  const ok = ov.match === "any" ? !srcs.length || srcs.some(srcOn) : srcs.every(srcOn);
  const name = (k) => S.meta.sources.find((s) => s.key === k)?.name || k;
  return { ok, missing: srcs.filter((s) => !srcOn(s)).map(name), any: ov.match === "any" && srcs.length > 1 };
}
/* a real title from their Silo to preview an overlay on: one it matches if there is one, otherwise any of the right kind */
function previewRow(ov) {
  const rows = (W.lib || []).filter((r) => ov.applies === "both" || r.kind === ov.applies);
  if (!rows.length) return null;
  const hit = rows.filter((r) => (ov.conditions || []).some((c) => c.field) && matches(ov, r.fields, r.kind));
  const pool = hit.length ? hit : rows;
  const n = [...String(ov.id || ov.name || "")].reduce((a, ch) => a + ch.charCodeAt(0), 0);
  return { row: pool[n % pool.length], real: !!hit.length };
}
function sampleVars(ov, row) {
  const kind = row ? row.kind : ov.applies === "movie" ? "movie" : "series";
  const v = row ? { ...row.fields } : { "silo.title": kind === "movie" ? "Saltwater" : "Descent", "silo.type": kind };
  if (row && matches(ov, row.fields, row.kind)) return v;
  for (const k of usedFields({ layers: [], conditions: [], ...ov })) if (v[k] == null) v[k] = S.meta.samples[k];
  for (const c of ov.conditions || []) if (c.field) v[c.field] = satisfying(c, v[c.field]);
  return Object.assign(v, ov.sample || {});
}
function miniPoster(ov, cls = "") {
  const kind = ov.applies === "movie" ? "movie" : "series";
  const pick = previewRow(ov);
  const v = sampleVars(ov, pick && pick.row);
  const parts = hugged(ov.layers || [], v).map((l) => layerSVG(l, v, false)).filter(Boolean);
  const src = pick ? `/api/poster/${encodeURIComponent(pick.row.content_id)}?w=${cls === "big" ? 600 : Math.min(600, Math.round(300 * (window.devicePixelRatio || 1)))}` : `/api/poster/sample:${kind}?w=600`;
  const frame = borderSVG(ov.layers || [], v, src, null);
  if (frame) parts.unshift(frame);
  const box = h("div", { class: "wiz-poster " + cls, title: pick ? pick.row.title + (pick.real ? "" : " (with sample values)") : "Sample poster" }, h("img", { src, alt: "" }));
  box.insertAdjacentHTML("beforeend", `<svg viewBox="0 0 1000 1500" preserveAspectRatio="none"><defs>${parts.map((p) => p.defs).join("")}</defs>${parts.map((p) => p.g).join("")}</svg>`);
  return box;
}
/* hovering a small preview shows it large beside the card */
function ruleLines(ov) {
  const opName = Object.fromEntries(S.meta.ops);
  return (ov.conditions || []).filter((c) => c.field).map((c) => {
    const m = fieldMeta(c.field) || { label: c.field, type: "" };
    const unit = String(m.type || "").startsWith("days") ? " days" : "";
    const val = ["exists", "missing", "true", "false"].includes(c.op) ? "" : ` ${c.value}${c.op === "between" ? " and " + c.value2 : ""}${unit}`;
    return { src: m.source_name || "", text: `${m.label} ${opName[c.op] || c.op}${val}` };
  });
}
function zoomCard(ov) {
  const pick = previewRow(ov);
  const lines = ruleLines(ov);
  const texts = (ov.layers || []).filter((l) => l.type === "text" && l.text).map((l) => l.text);
  const v = sampleVars(ov, pick && pick.row);
  const n = needs(ov);
  return h("div", { class: "wiz-zoom" }, miniPoster(ov, "big"),
    h("div", { class: "wiz-zinfo" },
      h("h3", {}, ov.name || "New overlay"),
      h("div", { class: "zl" }, "Shows when"),
      lines.length ? h("ul", {}, lines.map((l, i) => h("li", {}, i ? h("i", {}, ov.match === "any" ? "or " : "and ") : null, l.text, l.src ? h("span", {}, l.src) : null)))
        : h("p", {}, "No rules yet"),
      h("div", { class: "zl" }, "Says"),
      texts.map((t) => h("div", { class: "zt" }, h("b", {}, fill(t, v) || "(empty)"), t.includes("{") ? h("code", {}, t) : null)),
      h("div", { class: "zl" }, "Where"),
      h("p", {}, `${{ movie: "Movies", series: "Shows", both: "Movies and shows" }[ov.applies] || "Movies and shows"} · ${ov.slot || "Main"} position`),
      h("p", { class: "zp" }, pick ? (pick.real ? `Preview: ${pick.row.title}, which gets this today.` : `Preview: ${pick.row.title}, with example values. Nothing in your library matches right now.`) : "Preview uses a sample poster and example values."),
      n.ok ? null : h("p", { class: "zw" }, `Needs ${n.missing.join(n.any ? " or " : " and ")}`)));
}
/* hovering a small preview shows it large beside the card, with its rules */
function zoomable(el, ov) {
  let pop;
  el.addEventListener("mouseenter", () => {
    pop = zoomCard(ov);
    document.body.append(pop);
    const r = el.getBoundingClientRect(), w = pop.offsetWidth, hgt = pop.offsetHeight;
    const left = r.right + 14 + w < innerWidth ? r.right + 14 : Math.max(8, r.left - 14 - w);
    pop.style.left = left + "px";
    pop.style.top = clamp(r.top + r.height / 2 - hgt / 2, 8, Math.max(8, innerHeight - hgt - 8)) + "px";
  });
  el.addEventListener("mouseleave", () => { pop?.remove(); pop = null; });
  return el;
}
const inkFor = (hex) => {
  const m = String(hex).replace("#", "").match(/^(..)(..)(..)/);
  if (!m) return "#F2EDE4";
  const [r, g, b] = m.slice(1).map((x) => parseInt(x, 16) / 255);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.45 ? "#111111" : "#F2EDE4";
};
const STYLES = [
  ["band", "Bottom band", "A strip across the bottom", "Bottom"],
  ["pill", "Top pill", "A rounded label near the top", "Top"],
  ["ribbon", "Corner ribbon", "A diagonal sash in the corner", "Corner"],
  ["tag", "Small tag", "A small badge in the top left", "Tag"],
];
function styleLayers(style, text, color) {
  const ink = inkFor(color);
  if (style === "tag") {
    const base = { rotation: 0, opacity: 1, visible: true }, tid = uid();
    return [{ ...base, id: uid(), type: "rect", name: "Tag", x: 30, y: 200, w: 600, h: 140, fill: color, radius: 12, stroke: "#000000", stroke_width: 0, hug: tid },
      { ...base, id: tid, type: "text", name: "Tag label", text, font: "narrow", font_weight: 700, font_size: 100, letter_spacing: 40, color: ink,
        align: "left", uppercase: true, fit: true, padding: 34, x: 30, y: 200, w: 600, h: 140 }];
  }
  const ls = preset(style === "pill" ? "pill" : style);
  if (style === "pill") ls.forEach((l) => { l.x = 30; l.y = 30; if (l.type === "text") l.align = "left"; });
  ls[0].fill = color;
  if (style === "band") ls[0].opacity = 1;
  const t = ls[ls.length - 1];
  t.text = text; t.color = ink;
  return ls;
}
function defaultRule(field) {
  const t = S.meta.types[field];
  if (t === "days_in" || t === "days_ago") return { op: "lte", value: "7" };
  if (t === "bool") return { op: "true", value: "" };
  if (t === "list") return { op: "contains", value: "" };
  if (t === "text") return { op: "exists", value: "" };
  if (/rank/.test(field)) return { op: "lte", value: "10" };
  return { op: "gte", value: "3" };
}
function suggestText(field) {
  const t = S.meta.types[field], m = fieldMeta(field);
  const fixed = { "maintainerr.delete_in": "Leaving {maintainerr.delete_in|when}", "sonarr.episode_ago": "New episode",
    "sonarr.premiere_in": "Season {sonarr.premiere_season} {sonarr.premiere_in|when}", "sonarr.finale_in": "Finale {sonarr.finale_in|when}",
    "tracearr.rank": "#{tracearr.rank} on the server", "tautulli.rank": "#{tautulli.rank} on the server", "tmdb.trending_rank": "#{tmdb.trending_rank} trending",
    "tracearr.viewers": "{tracearr.viewers} {tracearr.viewers|plural:person:people} watched", "silo.added_ago": "New", "radarr.added_ago": "Added {radarr.added_ago|recent}",
    "radarr.digital_in": "Out {radarr.digital_in|when}", "silo.released_ago": "Just released" };
  if (fixed[field]) return fixed[field];
  if (t === "days_in") return `{${field}|when}`;
  if (t === "number") return `{${field}}`;
  return (m?.label || "New").split(" ").slice(0, 2).join(" ");
}
function wizInserts(field) {
  const t = S.meta.types[field];
  const fm = t === "days_in" ? ["when", "recent", "date", "weekday", ""] : t === "days_ago" ? ["recent", "when", ""] : t === "number" ? ["", "ordinal"] : [""];
  return fm.map((f) => `{${field}${f ? "|" + f : ""}}`);
}

/* ---- the steps ---- */
function wizStart(body, nextRef) {
  const opts = [
    ["templates", "Start with templates", "Pick from ready-made overlays that use the services you've connected. You can change any of them later."],
    ["scratch", "Design from scratch", "Make your first overlay step by step: what triggers it, how it looks, and what it says."],
  ];
  if (W.rerun) opts.push(["keep", "Keep my current overlays", "Leave your existing overlays exactly as they are."]);
  W.path ||= W.rerun ? "keep" : "templates";
  const cards = h("div", { class: "wiz-choice" }, opts.map(([k, t, d]) => {
    const b = h("button", { class: "wiz-card" + (W.path === k ? " on" : ""), onclick: () => { W.path = k; drawWizard(); } }, h("b", {}, t), h("span", {}, d));
    return b;
  }));
  body.push(W.resume && W.step === wizSteps().indexOf("start") ? h("div", { class: "wiz-kicker" }, "Your services are connected") : null,
    h("h1", {}, "Your first overlay"),
    h("p", {}, "An overlay is a label that appears on a poster when its rule matches, like “Leaving in 3 days” or “New episode”."), cards);
}
function wizTemplates(body) {
  const all = W.presets;
  W.chosen ||= new Set(all.filter((o) => o.enabled && needs(o).ok).map((o) => o.id));
  const grid = h("div", { class: "wiz-tpl" }, all.map((o) => {
    const n = needs(o);
    const on = W.chosen.has(o.id);
    const card = h("button", { class: "wiz-tcard" + (on ? " on" : "") + (n.ok ? "" : " off"), disabled: !n.ok,
      title: n.ok ? "" : `Needs ${n.missing.join(n.any ? " or " : " and ")}`,
      onclick: () => { W.chosen.has(o.id) ? W.chosen.delete(o.id) : W.chosen.add(o.id); card.classList.toggle("on", W.chosen.has(o.id)); count(); } },
      zoomable(miniPoster(o), o), h("b", {}, o.name), h("span", {}, n.ok ? `${{ movie: "Movies", series: "Shows", both: "Movies & shows" }[o.applies]} · ${hasActive(o) ? activeLabel(o.active) : o.slot}` : `Needs ${n.missing.join(n.any ? " or " : " and ")}`));
    return card;
  }));
  const note = h("p", { class: "wiz-dim" });
  const count = () => { note.textContent = `${W.chosen.size} picked. Overlays in the same position replace each other, and the higher one in the list wins.`; };
  count();
  body.push(h("h1", {}, "Pick your templates"),
    h("p", {}, W.lib.length ? "Each one is shown on a title from your library that it would appear on, where there is one. Greyed-out ones need a service you haven't connected."
      : "These are shown on sample posters. Greyed-out ones need a service you haven't connected."), grid, note);
}
function wizTrigger(body) {
  const d = W.draft;
  const groups = {};
  for (const f of S.meta.fields) if (srcOn(f.source) && !["silo.title", "silo.type", "silo.year"].includes(f.key)) (groups[f.source_name] ||= []).push(f);
  const list = h("div", { class: "wiz-fields" }, Object.entries(groups).map(([name, fs]) => [h("div", { class: "wiz-group" }, name),
    fs.map((f) => h("button", { class: "wiz-opt" + (d.conditions[0].field === f.key ? " on" : ""), onclick: () => {
      const c = d.conditions[0];
      if (c.field !== f.key) { Object.assign(c, { field: f.key, value2: "" }, defaultRule(f.key)); d.text = suggestText(f.key); }
      d.applies = f.kind === "movie" ? "movie" : f.kind === "series" ? "series" : d.applies;
      drawWizard();
    } }, f.label))]));
  body.push(h("h1", {}, "What should it react to?"),
    h("p", {}, "Pick the piece of information that decides when your overlay shows. Only services you've connected are listed."), list);
}
function wizWhen(body) {
  const d = W.draft, c = d.conditions[0], m = fieldMeta(c.field);
  const osel = h("select", {}, opsFor(m.type).map(([k, t]) => h("option", { value: k, selected: k === c.op }, t)));
  osel.onchange = () => { c.op = osel.value; drawWizard(); };
  const numeric = m.type === "number" || m.type.startsWith("days");
  const val = (key, ph) => { const x = h("input", { type: numeric ? "number" : "text", value: c[key] ?? "", placeholder: ph });
    x.oninput = () => { c[key] = x.value; refresh(); }; return x; };
  const needsVal = !["exists", "missing", "true", "false"].includes(c.op);
  const unit = m.type.startsWith("days") ? "days" : m.type === "list" || c.op === "one_of" ? "comma separated" : "";
  const explain = h("p", { class: "wiz-dim" });
  const refresh = () => {
    const n = c.value;
    explain.textContent = m.type === "days_in" && c.op === "lte" ? `It appears ${n || "?"} days before and stays until the day itself.`
      : m.type === "days_ago" && c.op === "lte" ? `It appears on the day and stays for ${n || "?"} days.`
      : /rank/.test(c.field) && c.op === "lte" ? `Titles ranked 1 to ${n || "?"} get it.` : "";
  };
  refresh();
  const kinds = h("div", { class: "seg" }, [["series", "Shows"], ["movie", "Movies"], ["both", "Both"]].filter(([k]) => m.kind === "both" || k === m.kind)
    .map(([k, t]) => h("button", { class: d.applies === k ? "on" : "", onclick: () => { d.applies = k; drawWizard(); } }, t)));
  body.push(h("h1", {}, "When should it show?"),
    h("div", { class: "wiz-sentence" }, h("span", {}, "Show it when "), h("b", {}, m.label), osel,
      needsVal ? val("value", unit || "value") : null, needsVal && c.op === "between" ? [h("span", {}, "and"), val("value2", unit)] : null,
      needsVal && unit === "days" ? h("span", {}, "days") : null),
    explain,
    h("div", { class: "wiz-row" }, h("span", { class: "wiz-lab" }, "Put it on"), kinds));
}
function wizStyle(body) {
  const d = W.draft;
  const cards = h("div", { class: "wiz-tpl four" }, STYLES.map(([k, t, desc, slot]) => {
    const look = { ...d, layers: styleLayers(k, d.text, d.color) };
    return h("button", { class: "wiz-tcard" + (d.style === k ? " on" : ""), onclick: () => { d.style = k; d.slot = slot; drawWizard(); } },
      zoomable(miniPoster(look), look), h("b", {}, t), h("span", {}, desc));
  }));
  body.push(h("h1", {}, "How should it look?"), h("p", {}, "Pick a starting shape. You can move, resize and restyle it later in the Designer."), cards);
}
function wizText(body) {
  const d = W.draft, c = d.conditions[0];
  const prev = h("div", { class: "wiz-live" });
  const redraw = () => { prev.replaceChildren(miniPoster({ ...d, layers: styleLayers(d.style, d.text, d.color) }, "big")); };
  const ti = h("input", { type: "text", value: d.text, spellcheck: "false" });
  ti.oninput = () => { d.text = ti.value; redraw(); };
  const chips = h("div", { class: "wiz-chips" }, h("span", { class: "wiz-lab" }, "Insert the value:"),
    wizInserts(c.field).map((tok) => h("button", { class: "wiz-chip", title: tok, onclick: () => {
      const at = ti.selectionStart ?? ti.value.length;
      ti.value = ti.value.slice(0, at) + tok + ti.value.slice(ti.selectionEnd ?? at);
      d.text = ti.value; redraw(); ti.focus();
    } }, fill(tok, sampleVars(d, previewRow(d)?.row)) || "(empty)")));
  const sw = h("div", { class: "wiz-swatches" }, [...new Set([...S.cfg.palette, "#2E6BD9", "#3FA34D"])].map((col) =>
    h("button", { class: "wiz-sw" + (d.color === col ? " on" : ""), style: `background:${col}`, title: col, onclick: () => { d.color = col; drawWizard(); } })));
  const name = h("input", { type: "text", value: d.name, placeholder: "e.g. Leaving soon" });
  name.oninput = () => { d.name = name.value; };
  redraw();
  body.push(h("h1", {}, "What should it say?"),
    h("div", { class: "wiz-split" },
      h("div", {}, h("label", { class: "wiz-field" }, h("span", {}, "Text"), ti), chips,
        h("p", { class: "wiz-dim" }, "Values in {curly brackets} are filled in for each title. " + (previewRow(d)?.real ? `The preview shows ${previewRow(d).row.title}, which would get this overlay.` : "The preview uses sample values.")),
        h("div", { class: "wiz-field" }, h("span", {}, "Colour"), sw),
        h("label", { class: "wiz-field" }, h("span", {}, "Name (only you see this)"), name)),
      prev));
}
async function wizFinishOverlays() {
  if (W.path === "templates") {
    const picked = W.presets.filter((o) => W.chosen.has(o.id));
    if (!picked.length) { toast("Pick at least one template, or go back and design from scratch", true); return false; }
    S.cfg.overlays = picked.map((o) => ({ ...JSON.parse(JSON.stringify(o)), enabled: true }));
  } else if (W.path === "scratch") {
    const d = W.draft;
    if (!d.text.trim()) { toast("Add some text first", true); return false; }
    S.cfg.overlays = [{ id: uid(), name: d.name.trim() || d.text.replace(/\{[^}]*\}/g, "").trim() || "My overlay", enabled: true, slot: d.slot,
      applies: d.applies, match: "all", conditions: d.conditions, layers: styleLayers(d.style, d.text, d.color), sample: {} }];
  }
  S.cfg.overlays_chosen = true;
  try { await quietSave(); } catch (e) { toast("Save failed: " + e.message, true); return false; }
  W.made = W.path === "keep" ? null : S.cfg.overlays;
  return true;
}
async function wizLoadLib() {
  // their own posters for the previews; samples if Silo isn't reachable
  W.lib = await getLibrary().then((r) => r.rows || []).catch(() => []);
}
async function quietSave() {
  syncCfg(await api("/api/config", { method: "PUT", body: S.cfg }));
  S.dirty = false; $("#dirty").classList.remove("on");
}
async function openWizard(from) {
  W.step = 0; W.resume = from === "start"; W.results = {}; W.rerun = !!S.cfg.setup_done; W.path = null; W.chosen = null; W.made = null;
  W.presets = await api("/api/presets");
  W.draft = { name: "", applies: "both", slot: "Bottom", style: "band", text: "", color: S.cfg.palette[0], conditions: [{ field: "", op: "lte", value: "" }] };
  W.picked = S.meta.sources.filter((s) => S.cfg.sources[s.key]?.enabled).map((s) => s.key);
  if (S.cfg.timezone === "UTC") {
    try { S.cfg.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; } catch {}
  }
  W.lib = [];
  if (S.meta.sources.some((s) => s.key === from) && !W.picked.includes(from)) W.picked.push(from);
  if (PATHS.scratch.includes(from)) { W.path = "scratch"; if (from !== "s-trigger") from = "s-trigger"; } // the draft doesn't survive a reload
  if (from) { W.step = Math.max(0, wizSteps().indexOf(from)); await wizLoadLib(); }
  W.el = h("div", { class: "wiz-back" });
  document.body.append(W.el);
  drawWizard();
}
async function closeWizard(finished) {
  S.cfg.setup_done = true; S.cfg.overlays_chosen = true;
  try { await quietSave(); } catch (e) { toast("Save failed: " + e.message, true); return; }
  W.el.remove(); W.el = null;
  S.side = W.made && W.made.length ? "rules" : S.side;
  show("designer");
  if (W.made && W.made.length) { S.ovId = W.made[0].id; S.sel = null; S.side = "rules"; }
  else if (!S.cfg.overlays.some((o) => o.id === S.ovId)) S.ovId = S.cfg.overlays[0].id;
  drawNewMenu();
  await loadSources(); setSource(S.source); checkConn(); drawAll();
  if (finished) toast("All set. Next: Library → Dry run.");
}
async function wizTest(key) {
  await quietSave();
  const r = await api(`/api/test/${key}`, { method: "POST" }).catch((e) => ({ ok: false, detail: e.message }));
  W.results[key] = r;
  return r;
}
function wizField(obj, key, lab, type, hint, choices) {
  // same as Settings, minus the "unsaved changes" flag
  let i;
  if (type === "bool") {
    i = h("input", { type: "checkbox", checked: !!obj[key] });
    i.onchange = () => { obj[key] = i.checked; };
    return h("label", { class: "wiz-check" }, i, lab);
  }
  if (type === "choice") {
    i = h("select", { onchange: (e) => { obj[key] = e.target.value; } }, (choices || []).map(([v, t]) => h("option", { value: v, selected: v === obj[key] }, t)));
    return h("label", { class: "wiz-field" }, h("span", {}, lab), i);
  }
  i = h("input", { type: type === "secret" ? "password" : type, value: obj[key] ?? "", autocomplete: "off", spellcheck: "false", placeholder: hint || "" });
  i.addEventListener("input", () => { obj[key] = type === "number" ? Number(i.value) : i.value; });
  return h("label", { class: "wiz-field" }, h("span", {}, lab), i);
}
function drawWizard() {
  const steps = wizSteps(), id = steps[W.step], c = S.cfg;
  const srcMeta = S.meta.sources.find((s) => s.key === id);
  const status = h("div", { class: "wiz-status" });
  const showResult = (r) => {
    status.className = "wiz-status " + (r.ok ? "ok" : "bad");
    status.replaceChildren(r.ok ? "✓ " + r.detail : "Couldn't connect: " + r.detail + ".",
      r.ok ? "" : h("span", { class: "wiz-tip" }, "Use the address Placarrd's container can reach, such as your server's IP and port. “localhost” means the container itself."));
  };
  if (W.results[id]) showResult(W.results[id]);
  const back = W.step > 0 && id !== "done" ? h("button", { class: "btn ghost", onclick: () => { W.step--; drawWizard(); } }, "Back") : null;
  const go = () => { W.step++; drawWizard(); };
  let body, next;

  // a Next button that tests the connection first; if it fails, offer to carry on anyway
  const testedNext = (key, label = "Test and continue") => {
    const b = h("button", { class: "btn" }, label);
    b.onclick = async () => {
      b.disabled = true; status.className = "wiz-status"; status.textContent = "Testing…";
      const r = await wizTest(key);
      b.disabled = false;
      if (r.ok) return go();
      drawWizard();
    };
    const anyway = W.results[key] && !W.results[key].ok ? h("button", { class: "btn ghost", onclick: go }, "Continue anyway") : null;
    return [anyway, b];
  };

  if (id === "welcome") {
    body = [h("h1", {}, "Welcome to Placarrd"),
      h("p", {}, "Placarrd puts overlays on your Silo posters: “Leaving soon”, “New episode Friday”, “#1 on the server” and anything else you design. They update by themselves as your library changes."),
      h("p", {}, "This takes about two minutes. First you'll connect Silo, then pick which of your other services to use. Every one of them is optional."),
      h("p", { class: "wiz-dim" }, "Nothing is uploaded to Silo until you press Apply to Silo yourself.")];
    next = [h("button", { class: "btn ghost", onclick: () => closeWizard(false) }, "Skip setup"), h("button", { class: "btn", onclick: go }, "Get started")];
  } else if (id === "silo") {
    body = [h("h1", {}, "Connect Silo"),
      h("p", {}, "This is where posters are read from and uploaded to."),
      wizField(c.silo, "url", "Address", "text", "http://192.168.1.20:8090"),
      wizField(c.silo, "api_key", "API key", "secret"),
      h("p", { class: "wiz-dim" }, SILO_HELP),
      h("div", { class: "wiz-row" }, h("span", { class: "wiz-lab" }, "Overlay"), wizField(c.silo, "series", "Shows", "bool"), wizField(c.silo, "movies", "Movies", "bool")),
      h("details", { class: "wiz-adv" }, h("summary", {}, "Advanced"),
        wizField(c.silo, "library_id", "Library ID", "text", "Empty means every library"),
        wizField(c.silo, "auth_header", "Auth header", "text", "Authorization"),
        wizField(c.silo, "auth_prefix", "Auth prefix", "text", "Bearer ")),
      status];
    next = testedNext("silo");
  } else if (id === "pick") {
    const set = new Set(W.picked);
    body = [h("h1", {}, "Which services do you use?"),
      h("p", {}, "Tick the ones you run. Each one adds data your overlays can use. You'll set them up one at a time next, and you can change this later in Settings."),
      h("div", { class: "wiz-cards" }, S.meta.sources.map((s) => {
        const card = h("button", { class: "wiz-card" + (set.has(s.key) ? " on" : ""), onclick: () => {
          set.has(s.key) ? set.delete(s.key) : set.add(s.key);
          card.classList.toggle("on", set.has(s.key));
          W.picked = S.meta.sources.map((x) => x.key).filter((k) => set.has(k));
          nb.textContent = W.picked.length ? `Next: set up ${W.picked.length}` : "Skip, use none";
        } }, h("b", {}, s.name), h("span", {}, s.about));
        return card;
      }))];
    const nb = h("button", { class: "btn", onclick: () => {
      for (const s of S.meta.sources) (c.sources[s.key] ||= {}).enabled = W.picked.includes(s.key);
      go();
    } }, W.picked.length ? `Next: set up ${W.picked.length}` : "Skip, use none");
    next = [nb];
  } else if (srcMeta) {
    const conf = c.sources[id] ||= { enabled: true };
    const n = W.picked.indexOf(id) + 1;
    body = [h("div", { class: "wiz-kicker" }, `Service ${n} of ${W.picked.length}`), h("h1", {}, srcMeta.name),
      h("p", {}, srcMeta.about),
      srcMeta.settings.map(([k, lab, t, d]) => wizField(conf, k, lab, t, t === "text" && k === "url" ? d : "", srcMeta.choices?.[k])),
      srcMeta.help ? h("p", { class: "wiz-dim" }, srcMeta.help) : null,
      status];
    next = [h("button", { class: "btn ghost", title: "Turn this one off for now", onclick: () => { conf.enabled = false; W.results[id] = { ok: false, detail: "Skipped" }; go(); } }, "Skip this one"), ...testedNext(id)];
  } else if (id === "schedule") {
    body = [h("h1", {}, "When should it run?"),
      h("p", {}, "Placarrd checks your library on a schedule and only re-uploads posters whose overlay has changed."),
      wizField(c, "timezone", "Time zone", "text", "Europe/London"),
      h("p", { class: "wiz-dim" }, "Day counts like “in 3 days” flip at midnight in this zone."),
      wizField(c.schedule, "time", "Daily run at", "time"),
      wizField(c.schedule, "every_hours", "Also check every (hours)", "number"),
      h("p", { class: "wiz-dim" }, "0 turns the extra checks off. Automatic runs only start after your first Apply to Silo.")];
    const nb = h("button", { class: "btn", onclick: async () => {
      nb.disabled = true; nb.textContent = "Reading your library…";
      try { await quietSave(); await wizLoadLib(); go(); } catch (e) { toast("Save failed: " + e.message, true); nb.disabled = false; nb.textContent = "Next"; }
    } }, "Next");
    next = [nb];
  } else if (id === "start") {
    body = []; wizStart(body);
    next = [h("button", { class: "btn", onclick: async () => { if (W.path === "keep") { if (await wizFinishOverlays()) go(); } else go(); } }, "Next")];
  } else if (id === "templates") {
    body = []; wizTemplates(body);
    next = [h("button", { class: "btn", onclick: async () => { if (await wizFinishOverlays()) go(); } }, "Use these")];
  } else if (id === "s-trigger") {
    body = []; wizTrigger(body);
    next = [h("button", { class: "btn", disabled: !W.draft.conditions[0].field, onclick: go }, "Next")];
  } else if (id === "s-when") {
    body = []; wizWhen(body);
    next = [h("button", { class: "btn", onclick: go }, "Next")];
  } else if (id === "s-style") {
    body = []; wizStyle(body);
    next = [h("button", { class: "btn", onclick: go }, "Next")];
  } else if (id === "s-text") {
    body = []; wizText(body);
    next = [h("button", { class: "btn", onclick: async () => { if (await wizFinishOverlays()) go(); } }, "Create overlay")];
  } else {
    const row = (name, r) => h("li", { class: r ? (r.ok ? "ok" : r.detail === "Skipped" ? "" : "bad") : "" }, h("b", {}, name), h("span", {}, r ? r.detail : "Not tested"));
    body = [h("h1", {}, "You're set up"),
      h("ul", { class: "wiz-sum" }, row("Silo", W.results.silo),
        W.picked.map((k) => row(S.meta.sources.find((s) => s.key === k).name, W.results[k]))),
      W.made && W.made.length ? h("div", { class: "wiz-made" }, W.made.slice(0, 6).map((o) => h("div", {}, miniPoster(o), h("span", {}, o.name))),
        W.made.length > 6 ? h("div", { class: "wiz-more" }, `+${W.made.length - 6} more`) : null) : null,
      h("p", {}, W.path === "scratch" ? "Your overlay is ready. Next, fine-tune it in the Designer, then go to Library and press Dry run to see which posters get it. When it looks right, press Apply to Silo."
        : "Next, fine-tune your overlays in the Designer, then go to Library and press Dry run to see what every poster would get. When it looks right, press Apply to Silo."),
      h("p", { class: "wiz-dim" }, "You can change any of this in Settings, or run this setup again from there.")];
    next = [h("button", { class: "btn", onclick: () => closeWizard(true) }, W.path === "scratch" ? "Open it in the Designer" : "Open the Designer")];
  }

  const dots = h("div", { class: "wiz-dots" }, steps.map((_, i) => h("i", { class: i < W.step ? "done" : i === W.step ? "on" : "" })));
  W.el.replaceChildren(h("div", { class: "wiz" + (["templates", "s-style", "s-text", "s-trigger"].includes(id) ? " wide" : "") },
    h("div", { class: "wiz-top" }, h("div", { class: "brand" }, h("span", { class: "mark" }), "PLACARRD"), dots),
    h("div", { class: "wiz-body" }, body),
    h("div", { class: "wiz-foot" }, back, h("span", { class: "spacer" }), next)));
  const first = $(".wiz-body input:not([type=checkbox])", W.el);
  if (first && !first.value) first.focus();
  syncUrl(true);
}


/* -------------------------------------------------------------- routing */
/* Every page has its own address, so a refresh keeps you where you are and links can be shared:
     /designer/<overlay>[/design][?poster=<title>]   /library[/<title>][?q=&show=]   /activity
     /settings[/<section>]   /setup/<step>
   Overlays are named by their name, so a link like /designer/leaving-soon works on anyone's install. */
const slugify = (s) => String(s || "").toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
  .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "overlay";
function ovSlug(ov) {
  const base = slugify(ov.name);
  const same = S.cfg.overlays.filter((o) => slugify(o.name) === base);
  return same.length > 1 ? `${base}-${same.indexOf(ov) + 1}` : base;
}
const findOv = (seg) => S.cfg.overlays.find((o) => ovSlug(o) === seg) || S.cfg.overlays.find((o) => o.id === seg);
const knownPoster = (id) => id.startsWith("sample:") || (S.library || []).some((r) => r.content_id === id);
const enc = encodeURIComponent;
const VIEW_TITLES = { designer: "Designer", collections: "Collections", library: "Library", activity: "Activity", settings: "Settings" };

function currentPath() {
  if (W.el) return `/setup/${wizSteps()[W.step]}`;
  const v = S.view;
  if (v === "designer") return `/designer/${enc(ovSlug(cur()))}${S.side === "design" ? "/design" : ""}?poster=${enc(S.source)}`;
  if (v === "library") {
    const q = new URLSearchParams();
    if ($("#libSearch").value) q.set("q", $("#libSearch").value);
    if ($("#libFilter").value !== "active") q.set("show", $("#libFilter").value);
    return `/library${S.libSel ? "/" + enc(S.libSel) : ""}${q.toString() ? "?" + q : ""}`;
  }
  if (v === "settings") return `/settings/${enc(settingsPage(S.setSec).key)}`;
  if (v === "collections") {
    if (C.tab === "rows") return `/collections/rows/${enc(C.rowsScope || "home")}`;
    if (C.tab === "block") return "/collections/blocklist";
    const c = curCol(); return `/collections${c ? "/" + enc(colSlug(c)) : ""}`;
  }
  return "/" + v;
}
/* push: a new history entry (a page, overlay, title or wizard step); otherwise the address is corrected in place */
function syncUrl(push) {
  if (!S.ready || S.routing) return;
  const p = currentPath();
  const what = W.el ? "Setup" : S.view === "designer" ? cur().name
    : S.view === "settings" ? `${settingsPage(S.setSec).label} · Settings` : VIEW_TITLES[S.view];
  document.title = `${what} · Placarrd`;
  if (p === location.pathname + location.search) return;
  history[push ? "pushState" : "replaceState"](null, "", p);
}
function navigate(path) { history.pushState(null, "", path); applyRoute(); }

async function applyRoute() {
  const [view, a, b] = location.pathname.split("/").filter(Boolean).map((x) => { try { return decodeURIComponent(x); } catch { return x; } });
  const q = new URLSearchParams(location.search);
  S.routing = true;
  try {
    if (view === "setup") {
      if (!W.el) await openWizard(a || undefined);
      else { const i = wizSteps().indexOf(a); W.step = i < 0 ? 0 : i; drawWizard(); }
      return;
    }
    if (W.el) {
      if (!S.cfg.setup_done) return; // first-time setup stays up until it's finished or skipped
      W.el.remove(); W.el = null;
    }
    if (view === "library") {
      $("#libSearch").value = q.get("q") || "";
      $("#libFilter").value = ["all", "movie", "series", "nodata"].includes(q.get("show")) ? q.get("show") : "active";
      S.libSel = a || null;
      if (!S.libSel) $("#libPreview").replaceChildren(h("div", { class: "empty-note" }, "Pick a row to preview its poster."));
      show("library");
    } else if (view === "collections") {
      if (a === "rows") { C.tab = "rows"; C.rowsScope = b || "home"; }
      else if (a === "blocklist") C.tab = "block";
      else {
        C.tab = "edit";
        const c = a && findCol(a);
        if (c) C.id = c.id;
      }
      show("collections");
    } else if (view === "activity") show("activity");
    else if (view === "settings") { S.setSec = a || null; show("settings"); }
    else {
      const ov = (a && findOv(a)) || cur();
      S.side = b === "design" ? "design" : "rules";
      const poster = q.get("poster");
      show("designer");
      if (poster && knownPoster(poster)) {
        S.ovId = ov.id; S.sel = null; S.pickedSource = true;
        $("#source").value = poster; setSource(poster); S.ovId = ov.id; drawAll();
      } else selectOverlay(ov.id);
    }
  } finally {
    S.routing = false;
    syncUrl(false); // tidy the address: unknown overlay → the one shown, missing poster → the one picked
  }
}
function showSection(key) {
  // an address can name a page (/settings/sonarr) or, on older links, a card on one
  const el = $(`#settings [data-sec="${CSS.escape(key)}"]`) || $(`#settings [data-card="${CSS.escape(key)}"]`);
  if (!el) return;
  requestAnimationFrame(() => { el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash"); });
}

/* ------------------------------------------------------------------ app */
/* Settings fields hold on to the objects inside S.cfg, so a save updates them in place
   rather than swapping in new ones; otherwise edits made after a save would go nowhere. */
const isObj = (v) => v && typeof v === "object" && !Array.isArray(v);
function syncInto(dst, src) {
  for (const k of Object.keys(dst)) if (!(k in src)) delete dst[k];
  for (const [k, v] of Object.entries(src)) {
    if (isObj(v) && isObj(dst[k])) syncInto(dst[k], v);
    else dst[k] = v;
  }
}
function syncCfg(fresh) { if (isObj(S.cfg)) syncInto(S.cfg, fresh); else S.cfg = fresh; }
async function save() {
  try {
    syncCfg(await api("/api/config", { method: "PUT", body: S.cfg }));
    S.dirty = false; $("#dirty").classList.remove("on");
    toast("Saved");
  } catch (e) { toast("Save failed: " + e.message, true); }
}
function show(view) {
  S.view = view;
  syncUrl(true);
  $$(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("on", v.id === "view-" + view));
  if (view === "library") { drawRunButtons(); loadLibrary(); }
  if (view === "activity") poll();
  if (view === "settings") { drawSettings(); showSection(settingsPage(S.setSec).key); }
  if (view === "designer") requestAnimationFrame(drawUI);
  if (view === "collections") openCollections();
}

async function init() {
  [S.cfg, S.meta, S.version] = await Promise.all([api("/api/config"), api("/api/meta"), api("/api/version").catch(() => null)]);
  S.ovId = S.cfg.overlays[0].id;
  await Promise.all(["600 20px PInter", "800 20px PInter", "900 20px PInter", "700 20px PNarrow"].map((f) => document.fonts.load(f)));

  $$(".tabs button").forEach((b) => (b.onclick = () => show(b.dataset.view)));
  $$(".side-tabs button").forEach((b) => (b.onclick = () => { setSide(b.dataset.side); syncUrl(true); }));
  $("#saveBtn").onclick = save;
  $("#source").onchange = (e) => { S.pickedSource = true; setSource(e.target.value); };
  initPicker();
  document.addEventListener("click", () => openShowWith(false));
  $("#autoSwitchChk").checked = S.autoSwitch;
  $("#autoSwitchChk").onchange = (e) => {
    S.autoSwitch = e.target.checked;
    try { localStorage.setItem("placarrd.autoSwitch", S.autoSwitch ? "1" : "0"); } catch {}
  };
  $("#tvChk").checked = S.tv;
  $("#tvChk").onchange = (e) => {
    S.tv = e.target.checked;
    try { localStorage.setItem("placarrd.tvPreview", S.tv ? "1" : "0"); } catch {}
    drawTV();
  };
  $("#exactImg").addEventListener("load", () => { if (S.tv && S.mode === "exact") drawTV(); });
  $("#poster").addEventListener("pointerdown", onPointerDown);
  $("#svg").addEventListener("pointermove", (e) => { const p = toCanvas(e); $("#cursorPos").textContent = `${Math.round(p.x)}, ${Math.round(p.y)}`; });
  $$("#modeSeg button").forEach((b) => (b.onclick = () => {
    S.mode = b.dataset.mode;
    $$("#modeSeg button").forEach((x) => x.classList.toggle("on", x === b));
    $("#poster").classList.toggle("exact-mode", S.mode === "exact");
    if (S.mode === "exact") queueExact();
    drawTV();
  }));
  $$("#shareMenu button").forEach((b) => (b.onclick = () => share(b.dataset.share)));
  for (const [b, m] of [["#addBtn", "#addMenu"], ["#copyBtn", "#copyMenu"], ["#newOvBtn", "#newOvMenu"], ["#shareBtn", "#shareMenu"]])
    $(b).onclick = (e) => { e.stopPropagation(); $$(".menu").forEach((x) => x !== $(m) && x.classList.remove("open")); $(m).classList.toggle("open"); };
  document.addEventListener("click", () => $$(".menu").forEach((x) => x.classList.remove("open")));
  $$("#addMenu button").forEach((b) => (b.onclick = () => { addLayers(b.dataset.add); setSide("design"); syncUrl(false); }));
  $$(".layer-tools button").forEach((b) => (b.onclick = () => layerAction(b.dataset.act)));
  $(".layer-tools").append(copyMenu("Copy to", "Copy the selected layer (or every layer, if none is selected) to another overlay, or start a new overlay with it",
    (to) => copyLayers(selLayer() ? [selLayer()] : layers(), to), "right"));
  $$(".rail-tools button[data-ov]").forEach((b) => (b.onclick = () => overlayAction(b.dataset.ov)));
  $("#libRefresh").onclick = () => loadLibrary(true);
  $("#libSearch").oninput = () => { drawLibrary(); syncUrl(false); };
  $("#libFilter").onchange = () => { drawLibrary(); syncUrl(false); };
  // links inside the app change the page without reloading it
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[href^='/']:not([download])");
    if (!a || a.target || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault(); navigate(a.getAttribute("href"));
  });
  window.addEventListener("popstate", applyRoute);
  $("#dryBtn").onclick = () => startRun(true);
  $("#runBtn").onclick = () => startRun(false);
  $("#runMoviesBtn").onclick = () => startRun(false, { kind: "movie" });
  $("#runShowsBtn").onclick = () => startRun(false, { kind: "series" });
  $("#cancelRunBtn").onclick = async () => {
    const b = $("#cancelRunBtn");
    b.disabled = true; b.textContent = "Cancelling…";
    try { await api("/api/run/cancel", { method: "POST" }); poll(); }
    catch (e) { b.disabled = false; b.textContent = "Cancel"; toast(e.message, true); }
  };
  $("#restoreBtn").onclick = async () => {
    if (!confirm("Upload the saved original poster back to Silo for every overlaid title?")) return;
    await api("/api/restore", { method: "POST" }).catch((e) => toast(e.message, true));
    poll(); watchRun();
  };
  window.addEventListener("resize", drawUI);
  window.addEventListener("beforeunload", (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });
  document.addEventListener("keydown", (e) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
    if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); save(); return; }
    if (e.key === "Escape" && S.swOpen) { openShowWith(false); return; }
    if (typing || !$("#view-designer").classList.contains("on")) return;
    if ((e.ctrlKey || e.metaKey) && e.key === "z") { e.preventDefault(); undo(); return; }
    const l = selLayer();
    if (!l) return;
    if ((e.ctrlKey || e.metaKey) && e.key === "d") { e.preventDefault(); layerAction("dup"); return; }
    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); layerAction("del"); return; }
    const step = e.shiftKey ? 10 : 1;
    const mv = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (mv) { e.preventDefault(); snapshot(); l.x += mv[0]; l.y += mv[1]; markDirty(); drawCanvas(); syncInspector(); }
  });

  drawNewMenu();
  initCollections();
  watchRun();
  loadAssets();
  // A big library takes a moment to arrive: show the page now and fill in their titles when it
  // does. Only a link to one of their posters has to wait for it.
  const lib = loadSources();
  const wanted = new URLSearchParams(location.search).get("poster");
  if (wanted && !wanted.startsWith("sample:")) await lib;
  checkConn();
  if (S.cfg.updates?.auto_check !== false) checkUpdates(false).then(() => S.view === "settings" && !W.el && drawSettingsNav());
  // not set up yet: the wizard comes first, wherever the link pointed
  const inSetup = location.pathname.startsWith("/setup/");
  if (!S.cfg.setup_done && !inSetup) history.replaceState(null, "", "/setup/welcome");
  else if (!S.cfg.overlays_chosen && !inSetup) history.replaceState(null, "", "/setup/start"); // set up before the overlay step existed: carry on from there
  if (location.pathname.startsWith("/setup/")) setSource(S.source); // the designer underneath the wizard
  S.ready = true;
  await applyRoute();
  if (!$("#posterImg").getAttribute("src")) $("#posterImg").src = `/api/poster/${encodeURIComponent(S.source)}`;
  lib.then(() => {
    // the designer opened on a sample: swap in a title of theirs, unless they've started working already
    if (S.view !== "designer" || W.el || S.pickedSource || S.dirty || S.sel) return;
    S.routing = true; // the same page, not a new step in the browser's history
    try { selectOverlay(S.ovId, true); } finally { S.routing = false; }
    syncUrl(false);
  });
}
init();
