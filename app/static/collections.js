/* Placarrd — Collections page. Uses the helpers and state from app.js. */
"use strict";

const C = { id: null, starters: null, status: {}, libs: null, libErr: "", tab: "edit", rowsScope: "home" };
const cols = () => (S.cfg.collections ||= []);
const curCol = () => cols().find((c) => c.id === C.id) || cols()[0];
function colSlug(c) {
  const base = slugify(c.name) || c.id;
  const same = cols().filter((o) => slugify(o.name) === base);
  return same.length > 1 ? `${base}-${same.indexOf(c) + 1}` : base;
}
const findCol = (key) => cols().find((c) => colSlug(c) === key || c.id === key);
const IMPORTED = ["tmdb", "tmdb-list", "mdblist"];  // lists Silo imports and refreshes itself
const LIST_SOURCES = [["tmdb", "A TMDB chart"], ["tmdb-list", "A public TMDB list"], ["mdblist", "An MDBList list"],
  ["trakt", "Trakt"], ["simkl", "Simkl"], ["seerr", "Seerr requests"], ["imdb", "IMDb"], ["letterboxd", "Letterboxd"]];
const readByUs = (col) => col.kind === "list" && !IMPORTED.includes(col.list?.provider);
const perUser = (col) => readByUs(col) && col.list.provider === "seerr" && col.list.preset === "per_user";
const provMeta = (p) => S.meta.lists?.providers?.[p] || { name: p, presets: {} };
// Fill in defaults in place, so controls already drawn keep pointing at the same object.
function missingOf(col) {
  col.missing ||= {};
  for (const [k, v] of Object.entries(MISSING_DEFAULTS)) if (!(k in col.missing)) col.missing[k] = v;
  return col.missing;
}
const MISSING_DEFAULTS = { placeholders: false, label: "Not in library", max_placeholders: 50, grab: false, search: true, max_per_run: 5,
  radarr_profile: "", radarr_root: "", sonarr_profile: "", sonarr_root: "" };
const TMDB_PRESETS = { trending: "Trending", popular: "Popular", top_rated: "Top rated", now_playing: "Now playing (movies)",
  upcoming: "Upcoming (movies)", airing_today: "Airing today (shows)", on_the_air: "On the air (shows)" };

function newCollection(p = {}) {
  return { id: uid(), name: "New collection", kind: "rules", enabled: true, applies: "both", match: "all",
    conditions: [{ field: "", op: "lte", value: "" }], sort: { field: "", dir: "asc" }, limit: 50, libraries: [],
    show_in_tab: true, hide_empty: true, description: "", languages: ["en"], languages_mode: "only", years: { from: null, to: null },
    rows: { home: false, library_pages: false, hero: false, size: 20, title: "" },
    window: { mode: "always", ranges: [], days: [] },
    ...JSON.parse(JSON.stringify(p)),
    list: { provider: "tmdb", preset: "trending", media_type: "all", time_window: "day", url: "", hours: 24, status: "all", ...(p.list || {}) },
    rows: { home: false, library_pages: false, hero: false, size: 20, title: "", ...(p.rows || {}) },
    window: { mode: "always", ranges: [], days: [], ...(p.window || {}) },
    missing: { ...MISSING_DEFAULTS, ...(p.missing || {}) } };
}

/* ------------------------------------------------- what a collection holds */
function sortKey(r, field, dir) {
  let v = r.fields?.[field];
  if (Array.isArray(v)) v = v.length ? v[0] : null;
  const missing = v === null || v === undefined || v === "";
  const n = num(v);
  if (n !== null) return [missing ? 1 : 0, 0, dir === "desc" ? -n : n, ""];
  return [missing ? 1 : 0, 1, 0, String(v ?? "").toLowerCase()];
}
function fnv(text) {  // the same as collections.fnv in Python: a daily shuffle that matches the server's
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(text)) h = Math.imul(h ^ b, 0x01000193) >>> 0;
  return h;
}
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const langOk = (col, lang) => !(col.languages || []).length || !lang || col.languages.includes(lang) !== (col.languages_mode === "not");
const slugG = (g) => String(g).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
/* true / false, or null when the title's genres aren't known (it passes, as with language) */
function genreOk(col, genres) {
  const inc = new Set((col.genres?.include || []).map(slugG)), exc = new Set((col.genres?.exclude || []).map(slugG));
  if (!inc.size && !exc.size) return true;
  const have = (Array.isArray(genres) ? genres : genres ? [genres] : []).map(slugG);
  if (!have.length) return null;
  return (!inc.size || have.some((g) => inc.has(g))) && !have.some((g) => exc.has(g));
}
/* the release year filter, both ends inclusive: true / false, or null when the year isn't known (it passes) */
const yearOf = (v) => { const y = parseInt(String(v ?? "").slice(0, 4), 10); return y >= 1870 && y <= 2200 ? y : null; };
function yearOk(col, year) {
  const lo = yearOf(col.years?.from), hi = yearOf(col.years?.to);
  if (!lo && !hi) return true;
  const y = yearOf(year);
  if (y === null) return null;
  return (!lo || y >= lo) && (!hi || y <= hi);
}
const BLOCK_IDS = ["tmdb_id", "tvdb_id", "imdb_id", "content_id"];
function blockKeys(colId) {
  const keys = new Set();
  for (const b of C.block || []) if (b.scope === "all" || b.scope === colId) for (const [k, v] of Object.entries(b.ids || {})) keys.add(`${k}:${v}`);
  return keys;
}
function isBlocked(keys, r) {
  if (!keys.size || !r) return false;
  const ids = { ...(r.ids || {}) };
  for (const k of BLOCK_IDS) if (r[k]) ids[k] = r[k];
  return Object.entries(ids).some(([k, v]) => v && keys.has(`${k}:${v}`));
}
function cmp(a, b) { for (let i = 0; i < a.length; i++) { if (a[i] < b[i]) return -1; if (a[i] > b[i]) return 1; } return 0; }
function pickTitles(col, rows) {
  const conds = (col.conditions || []).filter((c) => c.field);
  if (col.kind !== "rules" || !conds.length) return [];
  const libs = new Set(col.libraries || []);
  const keys = blockKeys(col.id);
  let out = rows.filter((r) => {
    if (col.applies !== "both" && r.kind !== col.applies) return false;
    if (libs.size && (r.library_ids || []).length && !r.library_ids.some((l) => libs.has(l))) return false;
    if (!langOk(col, r.fields?.["silo.language"])) return false;
    if (genreOk(col, r.fields?.["silo.genres"]) === false || isBlocked(keys, r)) return false;
    if (yearOk(col, r.year ?? r.fields?.["silo.year"]) === false) return false;
    const res = conds.map((c) => check(c, r.fields || {}));
    return col.match === "any" ? res.some(Boolean) : res.every(Boolean);
  });
  out.sort((a, b) => String(a.title || "").toLowerCase().localeCompare(String(b.title || "").toLowerCase()));
  if (col.sort?.field === "random") { const d = today(); out.sort((a, b) => fnv(`${col.id}:${d}:${a.content_id}`) - fnv(`${col.id}:${d}:${b.content_id}`)); }
  else if (col.sort?.field) out.sort((a, b) => cmp(sortKey(a, col.sort.field, col.sort.dir), sortKey(b, col.sort.field, col.sort.dir)));
  const lim = Number(col.limit) || 0;
  return lim ? out.slice(0, lim) : out;
}

function windowOpen(col, today = new Date()) {
  const w = col.window || {};
  if (w.mode === "weekdays") return (w.days || []).includes((today.getDay() + 6) % 7);
  if (w.mode === "dates") {
    const md = (today.getMonth() + 1) * 100 + today.getDate();
    return (w.ranges || []).some((r) => {
      const [sd, sm] = r.start.split("-").map(Number), [ed, em] = r.end.split("-").map(Number);
      const a = sm * 100 + sd, b = em * 100 + ed;
      return a <= b ? a <= md && md <= b : md >= a || md <= b;
    });
  }
  return true;
}

/* ---------------------------------------------------------------- the rail */
function colSummary(col) {
  const st = C.status[col.id] || {};
  if (!col.enabled) return "Off";
  if (col.window && col.window.mode !== "always" && !windowOpen(col)) return "Not showing today";
  if (readByUs(col)) {
    const pm = provMeta(col.list.provider);
    const n = st.count != null ? ` · ${st.count} on Silo` + (st.missing ? `, ${st.missing} not` : "") : "";
    return `${pm.name} · ${pm.presets[col.list.preset] || col.list.preset}${perUser(col) && st.people ? ` · ${st.people} people` : n}` + (st.error ? " · problem" : "");
  }
  if (col.kind === "list") {
    const what = col.list.provider === "tmdb" ? `TMDB ${TMDB_PRESETS[col.list.preset] || col.list.preset}` : col.list.provider === "mdblist" ? "MDBList list" : "TMDB list";
    return `${what} · synced by Silo`;
  }
  const n = S.library ? pickTitles(col, S.library).length : null;
  return (n === null ? "" : `${n} title${n === 1 ? "" : "s"} today`) + (st.error ? " · problem" : "");
}
function drawColRail() {
  const ol = $("#colList");
  ol.innerHTML = "";
  for (const col of cols()) {
    const sw = h("button", { class: "switch" + (col.enabled ? " on" : ""), title: col.enabled ? "On" : "Off", onclick: (e) => {
      e.stopPropagation(); col.enabled = !col.enabled; markDirty(); drawCollections(); } });
    ol.append(h("li", { class: (col.id === C.id ? "on" : "") + (col.enabled ? "" : " off"), onclick: () => { C.id = col.id; C.tab = "edit"; drawCollections(); syncUrl(true); } },
      h("span", { class: "nm" }, col.name), sw, h("span", { class: "eg" }, colSummary(col))));
  }
  if (!cols().length) ol.append(h("li", { class: "empty-li" }, h("span", { class: "eg" }, "No collections yet")));
}
function colAction(act) {
  const list = cols();
  const i = list.findIndex((c) => c.id === C.id);
  if (i < 0) return;
  if (act === "up" && i > 0) [list[i - 1], list[i]] = [list[i], list[i - 1]];
  if (act === "down" && i < list.length - 1) [list[i + 1], list[i]] = [list[i], list[i + 1]];
  if (act === "dup") { const c = newCollection({ ...list[i], languages: list[i].languages || [], id: undefined, name: list[i].name + " copy" }); c.id = uid(); list.splice(i + 1, 0, c); C.id = c.id; }
  if (act === "del") {
    if (!confirm(`Delete “${list[i].name}”? Its collection on Silo is removed at the next sync.`)) return;
    list.splice(i, 1); C.id = list[Math.min(i, list.length - 1)]?.id || null;
  }
  markDirty(); drawCollections();
}

/* -------------------------------------------------------------- the editor */
function colSeg(col, key, opts, sub) {
  // Look the object up on click: a redraw may have replaced col[sub] since this was drawn.
  const obj = () => (sub ? col[sub] : col);
  return h("div", { class: "seg" }, opts.map(([v, t]) => h("button", { class: obj()[key] === v ? "on" : "",
    onclick: () => { obj()[key] = v; markDirty(); drawCollections(); } }, t)));
}
function colInput(obj, key, attrs = {}, redraw = false) {
  const x = h(attrs.textarea ? "textarea" : "input", { type: "text", ...attrs, textarea: null });
  x.value = obj[key] ?? "";
  x.addEventListener("input", () => { obj[key] = attrs.type === "number" ? (x.value === "" ? 0 : Number(x.value)) : x.value; markDirty(); drawColRail(); if (!redraw) drawColPreview(); if (key === "name") syncUrl(false); });
  if (redraw) x.addEventListener("change", drawCollections);
  return x;
}
function condList(col) {
  const box = h("div", { class: "conds" });
  col.conditions ||= [];
  col.conditions.forEach((c, i) => {
    if (i > 0) box.append(h("div", { class: "joiner" }, col.match === "any" ? "or" : "and"));
    const m = fieldMeta(c.field);
    const fsel = h("select", {}, h("option", { value: "" }, "Choose a value…"), fieldOptions(col.applies));
    fsel.value = c.field || "";
    fsel.onchange = () => { c.field = fsel.value; const ops = opsFor(S.meta.types[c.field]); if (!ops.some(([k]) => k === c.op)) c.op = ops[0][0]; markDirty(); drawCollections(); };
    const osel = h("select", {}, opsFor(m?.type).map(([k, t]) => h("option", { value: k, selected: k === c.op }, t)));
    osel.onchange = () => { c.op = osel.value; markDirty(); drawCollections(); };
    const needsVal = !["exists", "missing", "true", "false"].includes(c.op);
    const numeric = m && (m.type === "number" || m.type.startsWith("days")) && c.op !== "one_of";
    const valIn = (key, ph) => colInput(c, key, { type: numeric ? "number" : "text", step: "any", placeholder: ph });
    const unit = m && m.type.startsWith("days") ? "days" : m?.type === "list" || c.op === "one_of" ? "comma separated" : "";
    const off = m && m.source !== "silo" && !S.cfg.sources[m.source]?.enabled ? h("div", { class: "off" }, `${m.source_name} is off. Turn it on in Settings.`) : null;
    box.append(h("div", { class: "cond" },
      h("button", { class: "tool x", title: "Remove", onclick: () => { col.conditions.splice(i, 1); markDirty(); drawCollections(); } }, "Remove"),
      fsel, needsVal ? h("div", { class: c.op === "between" ? "two" : "" }, osel, h("div", { class: c.op === "between" ? "two" : "" },
        valIn("value", unit || "value"), c.op === "between" ? valIn("value2", "and") : null)) : osel, off));
  });
  return box;
}
function sortOptions(col) {
  const sel = h("select", {}, h("option", { value: "" }, "Title (A to Z)"), h("option", { value: "random" }, "Random (shuffled each day)"), fieldOptions(col.applies));
  for (const o of sel.querySelectorAll("option")) {
    const t = S.meta.types[o.value];
    if (o.value && o.value !== "random" && !["number", "days_in", "days_ago", "text"].includes(t)) o.remove();
  }
  for (const g of sel.querySelectorAll("optgroup")) if (!g.children.length) g.remove();
  sel.value = col.sort.field || "";
  sel.onchange = () => { col.sort.field = sel.value; markDirty(); drawCollections(); };
  return sel;
}
async function loadSiloLibraries() {
  if (C.libs || C.libErr) return;
  if (!S.cfg.silo?.url) { C.libErr = "Silo isn't set up yet"; return; }  // don't ask the server for what it can't have
  try { C.libs = await api("/api/silo/libraries"); } catch (e) { C.libErr = e.message; }
  if (S.view === "collections") { drawColEditor(); if (C.tab === "rows") drawRowsTab(); }
}
function libraryPicker(col) {
  if (!C.libs) return h("p", { class: "helptext" }, C.libErr ? `Couldn't read Silo's libraries: ${C.libErr}` : "Loading Silo's libraries…");
  const set = new Set(col.libraries || []);
  return h("div", { class: "lib-checks" },
    C.libs.map((l) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: set.has(l.id), onchange: (e) => {
      if (e.target.checked) set.add(l.id); else set.delete(l.id);
      col.libraries = C.libs.map((x) => x.id).filter((id) => set.has(id)); markDirty(); drawCollections();
    } }), l.name)),
    h("p", { class: "helptext" }, set.size ? "Only titles from these libraries." : col.kind === "list" ? "None ticked: every library that suits it." : "None ticked: whichever libraries its titles are in."));
}
/* Sections fold open and shut; the ones kept shut are remembered in this browser. */
C.shut = new Set((() => { try { return JSON.parse(localStorage.getItem("placarrd.colShut") || "[]"); } catch { return []; } })());
function colSection(key, n, title, ask, summary, ...kids) {
  const shut = C.shut.has(key);
  const toggle = () => {
    if (C.shut.has(key)) C.shut.delete(key); else C.shut.add(key);
    try { localStorage.setItem("placarrd.colShut", JSON.stringify([...C.shut])); } catch {}
    drawColEditor();
  };
  return h("section", { class: "insp-sec step col-sec" + (shut ? " shut" : ""), "data-sec": key },
    h("button", { type: "button", class: "col-sec-head", "aria-expanded": String(!shut), onclick: toggle },
      h("span", { class: "step-n" }, String(n)), h("span", { class: "col-sec-title" }, title),
      h("span", { class: "col-sec-sum" }, shut ? summary : ask), h("span", { class: "chev", "aria-hidden": "true" })),
    shut ? null : h("div", { class: "col-sec-body" }, ...kids));
}
const colRow = (label, ...kids) => h("div", { class: "row" }, h("label", {}, label), ...kids);
const colSub = (text) => h("div", { class: "col-sub" }, text);
const APPLIES = { movie: "Movies", series: "Shows", both: "Movies and shows" };

/* one-line summaries shown on a folded section */
function sumSource(col) {
  if (col.kind === "rules") return "Picked from your library with rules";
  const L = col.list;
  const every = (L.hours || 24) === 1 ? "every hour" : L.hours === 168 ? "every week" : `every ${L.hours || 24} hours`;
  if (L.provider === "tmdb") return `TMDB · ${TMDB_PRESETS[L.preset] || L.preset} · ${every}`;
  if (IMPORTED.includes(L.provider)) return `${L.provider === "mdblist" ? "MDBList" : "TMDB"} list · ${every}`;
  const pm = provMeta(L.provider);
  return `${pm.name} · ${pm.presets?.[L.preset] || L.preset} · ${every}`;
}
function sumRules(col) {
  const n = col.conditions.filter((c) => c.field).length;
  return `${APPLIES[col.applies]} · ${n ? `${col.match === "any" ? "any" : "all"} of ${n} condition${n === 1 ? "" : "s"}` : "no conditions yet"}`;
}
function sumFilters(col) {
  const names = S.meta.languages || {};
  const langs = (col.languages || []).map((c) => names[c] || c);
  const g = col.genres || {}, inc = (g.include || []).length, exc = (g.exclude || []).length;
  const lo = yearOf(col.years?.from), hi = yearOf(col.years?.to);
  return [readByUs(col) ? APPLIES[col.applies] : null,
    langs.length ? `${col.languages_mode === "not" ? "not " : ""}${langs.slice(0, 2).join(", ")}${langs.length > 2 ? ` +${langs.length - 2}` : ""}` : "any language",
    inc || exc ? [inc ? `${inc} genre${inc === 1 ? "" : "s"}` : "", exc ? `${exc} left out` : ""].filter(Boolean).join(", ") : "any genre",
    lo || hi ? (lo && hi ? `${lo} to ${hi}` : lo ? `${lo} onwards` : `up to ${hi}`) : "any year"].filter(Boolean).join(" · ");
}
function sumOrder(col) {
  const lim = +col.limit ? `up to ${col.limit}` : "no limit";
  if (col.kind === "list" && !readByUs(col)) return lim;
  const f = col.sort?.field || "";
  let by;
  if (col.kind === "list") by = (LIST_ORDERS.find(([fl, d]) => fl === f && (fl === "" || fl === "random" || d === col.sort.dir)) || [, , `By ${fieldMeta(f)?.label || f}`])[2];
  else by = !f ? "Title (A to Z)" : f === "random" ? "Random" : `${fieldMeta(f)?.label || f}, ${col.sort.dir === "desc" ? "highest" : "lowest"} first`;
  return `${by} · ${lim}`;
}
function sumSilo(col) {
  const R = col.rows || {}, W_ = col.window || {};
  const where = [col.show_in_tab ? "Collections tab" : null, !perUser(col) && R.home ? "Home row" : null,
    !perUser(col) && R.library_pages ? "library rows" : null].filter(Boolean).join(", ") || "Hidden";
  return `${where} · ${W_.mode === "dates" ? "between dates" : W_.mode === "weekdays" ? "certain days" : "always"}`;
}

function drawColEditor() {
  const box = $("#colEditor");
  box.innerHTML = "";
  const col = curCol();
  if (!col) {
    box.append(h("div", { class: "blank" }, h("h2", {}, "No collections yet"),
      h("p", {}, "A collection is a shelf of titles on Silo, kept up to date on every run. Press ", h("b", {}, "New collection"), " and Placarrd walks you through it: most watched, coming soon, leaving soon, new seasons, a Trakt or IMDb list, or Seerr requests.")));
    return;
  }
  C.id = col.id;
  const st = C.status[col.id] || {};
  // Sections read top to bottom as numbered questions: each answer decides what the next one asks.
  let n = 0;
  const tick = (obj, key, label, help) => h("label", { class: "check", title: help || "" },
    h("input", { type: "checkbox", checked: !!obj[key], onchange: (e) => { obj[key] = e.target.checked; markDirty(); drawCollections(); } }), label);
  const limitRow = (after) => colRow("Limit", colInput(col, "limit", { type: "number", min: 0, step: 1, class: "num-in" }), h("span", { class: "why" }, after));
  const forRow = () => colRow("For", colSeg(col, "applies", [["movie", "Movies"], ["series", "Shows"], ["both", "Both"]]));

  // Problems stay in view whichever sections are folded.
  const problem = clashBox(col) || (st.error ? h("p", { class: "warn" }, `Last sync: ${st.error}`) : null);
  if (problem) box.append(h("div", { class: "col-alert" }, problem));

  // 1. The collection and where its titles come from
  const src = [
    colRow("Name", colInput(col, "name")),
    colRow("About", colInput(col, "description", { placeholder: "Optional. Shown on Silo." })),
    perUser(col) ? h("p", { class: "helptext in" }, "Each person gets their own collection, named from this one. Put {user} in the name where their name goes, for example “{user}'s requests”.") : null,
    colRow("Titles", colSeg(col, "kind", [["rules", "Pick with rules"], ["list", "Follow a list"]]))];
  if (col.kind === "list") {
    const L = col.list;
    const prov = h("select", {}, LIST_SOURCES.map(([v, t]) => h("option", { value: v, selected: L.provider === v }, t)));
    prov.onchange = () => {
      L.provider = prov.value;
      const pre = Object.keys(L.provider === "tmdb" ? TMDB_PRESETS : provMeta(L.provider).presets);
      if (!pre.includes(L.preset)) L.preset = pre[0] || "";
      markDirty(); drawCollections();
    };
    src.push(colRow("Source", prov));
    const presetSel = (presets, label) => {
      const pre = h("select", {}, Object.entries(presets).map(([v, t]) => h("option", { value: v, selected: L.preset === v }, t)));
      pre.onchange = () => { L.preset = pre.value; markDirty(); drawCollections(); };
      return colRow(label, pre);
    };
    if (L.provider === "tmdb") {
      src.push(presetSel(TMDB_PRESETS, "Chart"));
      if (L.preset === "trending") {
        src.push(colRow("Show", colSeg(col, "media_type", [["all", "Both"], ["movie", "Movies"], ["tv", "Shows"]], "list")));
        src.push(colRow("Period", colSeg(col, "time_window", [["day", "Today"], ["week", "This week"]], "list")));
      }
    } else if (IMPORTED.includes(L.provider)) {
      src.push(colRow("Link", colInput(L, "url", { placeholder: L.provider === "mdblist" ? "https://mdblist.com/lists/…" : "https://www.themoviedb.org/list/…" })));
      if (L.provider === "mdblist") src.push(h("p", { class: "helptext in" }, "Public lists need no key. For private lists, add your own MDBList API key in Silo under Admin → Integrations → Providers."));
    } else {
      const pm = provMeta(L.provider);
      const need = S.meta.sources.find((x) => x.key === pm.needs);
      if (need && !S.cfg.sources[need.key]?.enabled)
        src.push(h("p", { class: "warn" }, `${need.name} is off. Add your own key under `, h("a", { href: `/settings/${need.key}` }, `Settings → ${need.name}`), " and turn it on."));
      const presets = pm.presets || {};
      if (Object.keys(presets).length > 1) src.push(presetSel(presets, L.provider === "seerr" ? "Make" : "List"));
      if (L.preset === "list") {
        const ph = { trakt: "https://trakt.tv/users/name/lists/list-name", imdb: "https://www.imdb.com/list/ls012345678/",
          letterboxd: "https://letterboxd.com/name/list/list-name/" }[L.provider];
        src.push(colRow("Link", colInput(L, "url", { placeholder: ph }, true)));
        src.push(h("p", { class: "helptext in" }, L.provider === "letterboxd" ? "Public lists and watchlists. Letterboxd only has movies."
          : L.provider === "imdb" ? "Public lists and watchlists (/user/ur…/watchlist)." : "Public lists, official lists and watchlists."));
      }
      if (L.provider === "seerr") {
        const sts = h("select", {}, Object.entries(S.meta.lists?.seerr_status || {}).map(([v, t]) => h("option", { value: v, selected: L.status === v }, t)));
        sts.onchange = () => { L.status = sts.value; markDirty(); drawCollections(); };
        src.push(colRow("Requests", sts));
      }
    }
    src.push(...listEvery(col));
    src.push(h("p", { class: "helptext in" }, readByUs(col) ? "Placarrd reads the list that often and updates the collection on Silo. Today shows exactly what goes in."
      : "Silo reads this list itself that often and shows the titles you already have, in the list's order. Changing the source or libraries makes Silo import it again."));
  }
  box.append(colSection("source", ++n, "Collection", "What is it, and where do its titles come from?", `${col.name} · ${sumSource(col)}`, ...src));

  // 2. Which titles go in (rules)
  if (col.kind === "rules") {
    const noRules = !col.conditions.some((c) => c.field);
    box.append(colSection("rules", ++n, "Rules", "Which titles go in?", sumRules(col),
      forRow(),
      colRow("Match", colSeg(col, "match", [["all", "All of these"], ["any", "Any of these"]])),
      h("div", { class: "cond-wrap" }, condList(col)),
      noRules ? h("p", { class: "warn" }, "Add at least one condition. A collection without rules stays empty.") : null,
      h("button", { class: "btn ghost add-cond", onclick: () => { col.conditions.push({ field: "", op: "lte", value: "" }); markDirty(); drawCollections(); } }, "Add a condition")));
  }

  // 3. Narrowing it down: language, genres, years
  if (col.kind === "rules" || readByUs(col)) {
    const prov = col.kind === "list" ? col.list.provider : undefined;
    box.append(colSection("filters", ++n, "Filters", readByUs(col) ? "Which of the list's titles go in?" : "Narrow it down by language, genre or year?", sumFilters(col),
      readByUs(col) ? forRow() : null, ...colFilters(col, prov)));
  }

  // 4. Titles you don't have (lists Placarrd reads)
  if (readByUs(col)) box.append(missingSection(col, tick, (title, ask, summary, ...kids) => colSection("missing", ++n, title, ask, summary, ...kids)));

  // 5. Order and size
  if (col.kind === "rules") {
    box.append(colSection("order", ++n, "Order", "In what order, and how many?", sumOrder(col),
      colRow("Order", sortOptions(col)),
      col.sort.field && col.sort.field !== "random" ? colRow("", colSeg(col, "dir", [["asc", "Lowest first"], ["desc", "Highest first"]], "sort")) : null,
      limitRow("titles (0 for no limit)"),
      h("p", { class: "helptext in" }, "Titles with no value for the order go last.")));
  } else {
    box.append(colSection("order", ++n, "Order", readByUs(col) ? "In what order, and how many?" : "How many titles?", sumOrder(col),
      readByUs(col) ? listOrder(col) : null,
      limitRow(perUser(col) ? "titles each person (0 for no limit)" : "titles (0 for no limit)"),
      readByUs(col) && col.missing?.placeholders ? h("p", { class: "helptext in" }, "Placeholders count toward the limit.") : null));
  }

  // 6. Where it lives on Silo, where it shows and when
  col.rows ||= { home: false, library_pages: false, hero: false, size: 20, title: "" };
  col.window ||= { mode: "always", ranges: [], days: [] };
  const R = col.rows;
  const anyRow = !perUser(col) && (R.home || R.library_pages);
  box.append(colSection("silo", ++n, "On Silo", "Which libraries, where does it show, and when?", sumSilo(col),
    h("div", { class: "row tall" }, h("label", {}, "Libraries"), libraryPicker(col)),
    h("div", { class: "row tall" }, h("label", {}, "Show on"), h("div", { class: "tick-col" },
      tick(col, "show_in_tab", "The library's Collections tab", "Off keeps it hidden on Silo, unless a row shows it."),
      perUser(col) ? null : tick(R, "home", "A row on Home"),
      perUser(col) ? null : tick(R, "library_pages", "A row on its library pages"),
      col.kind === "rules" || readByUs(col) ? tick(col, "hide_empty", "Hide it while nothing matches") : null)),
    anyRow ? h("div", { class: "col-group" },
      colSub("Its row"),
      colRow("Row name", colInput(R, "title", { placeholder: col.name })),
      colRow("Row size", colInput(R, "size", { type: "number", min: 1, max: 500, step: 1, class: "num-in" }), h("span", { class: "why" }, "titles")),
      h("div", { class: "tick-col in" }, tick(R, "hero", "Make it the hero banner at the top", "Silo has one hero banner per page, so this takes over from the current one."))) : null,
    h("p", { class: "helptext in" }, perUser(col) ? "Collections made for each person show on the library's Collections tab. They don't get rows of their own."
      : anyRow ? "Arrange where it sits among Silo's own rows in the Rows on Silo tab, after a sync." : "Everyone sees Home rows; each profile can still hide or move them for itself."),
    h("div", { class: "col-group" }, ...windowEditor(col))));

  // 7. Poster
  box.append(posterSection(col, (title, ask, summary, ...kids) => colSection("poster", ++n, title, ask, summary, ...kids)));
}
function clashBox(col) {
  if (perUser(col)) return null;
  const st = C.status[col.id] || {};
  const want = (col.name || "").trim().toLowerCase();
  const mine = (C.onSilo || []).some((c) => c.key === col.id || c.id === col.adopt);
  const other = st.conflict ? { id: st.conflict.silo_id, title: st.conflict.title, items: st.conflict.items }
    : (C.onSilo || []).find((c) => !c.key && c.title.trim().toLowerCase() === want);
  if (!other || mine) return null;
  if (col.adopt === other.id) {
    return h("div", { class: "clash ok" }, h("p", {}, `Placarrd will take over Silo's “${other.title}” at the next sync and keep it from then on.`),
      h("button", { class: "tool", onclick: () => { col.adopt = ""; markDirty(); drawColEditor(); } }, "Undo"));
  }
  return h("div", { class: "clash" },
    h("p", {}, h("b", {}, `Silo already has a collection called “${other.title}”`), other.items != null ? ` (${other.items} title${other.items === 1 ? "" : "s"})` : "",
      ". Placarrd didn't make it, or made it before it could mark it as its own. Silo won't allow two with the same name, so choose one:"),
    h("div", { style: "display:flex;gap:8px;flex-wrap:wrap" },
      h("button", { class: "btn", onclick: () => { col.adopt = other.id; markDirty(); drawColEditor(); } }, "Use that collection"),
      h("button", { class: "btn ghost", onclick: () => { const x = $("#colEditor input"); x?.focus(); x?.select(); } }, "Rename this one")),
    h("p", { class: "helptext" }, "Using it lets Placarrd replace its titles, name and poster on every sync. You're only asked once: after that, automatic runs carry on by themselves."));
}
/* ---- the collection's poster on Silo: generated, uploaded, or Silo's own */
function posterSection(col, wrap) {
  col.poster ||= "auto";
  const name = (col.name || "Collection").replace("{user}", "Someone");
  const bust = C.posterBust?.[col.id] || "";
  const src = col.poster === "custom"
    ? (C.posterHas?.[col.id] ? `/api/collections/${encodeURIComponent(col.id)}/poster?kind=custom&v=${bust}` : null)
    : col.poster === "auto" ? `/api/collections/${encodeURIComponent(col.id)}/poster?kind=auto&name=${encodeURIComponent(name)}` : null;
  const file = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp", style: "display:none", onchange: async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append("image", f);
    const r = await fetch(`/api/collections/${encodeURIComponent(col.id)}/poster`, { method: "PUT", body: fd });
    if (!r.ok) { let m = `HTTP ${r.status}`; try { m = (await r.json()).detail || m; } catch {} toast(m, true); return; }
    (C.posterHas ||= {})[col.id] = true; (C.posterBust ||= {})[col.id] = Date.now();
    col.poster = "custom"; markDirty(); drawColEditor(); toast("Poster uploaded. It goes to Silo at the next sync.");
  } });
  if (col.poster === "custom" && C.posterHas?.[col.id] === undefined) {
    (C.posterHas ||= {})[col.id] = null;
    api(`/api/collections/${encodeURIComponent(col.id)}/poster/info`)
      .then((r) => { C.posterHas[col.id] = r.uploaded; drawColEditor(); }).catch(() => {});
  }
  const img = src ? h("img", { class: "col-poster", src, alt: "" }) : h("div", { class: "col-poster empty" },
    col.poster === "custom" ? "No poster uploaded yet" : "Silo makes one from the titles");
  const help = col.poster === "auto" ? "A Placarrd poster with the collection's name, in a colour picked from the name. It follows renames."
    : col.poster === "custom" ? "Your image, cropped to 2:3. JPEG, PNG or WebP up to 10 MB."
    : "Silo's own poster, made from the titles in it.";
  return wrap("Poster", "What poster does it get on Silo?", { auto: "Placarrd's, with its name", custom: "Your own image", silo: "Silo's own" }[col.poster] || "",
    colRow("Poster", colSeg(col, "poster", [["auto", "Placarrd"], ["custom", "Your own"], ["silo", "Silo's"]])),
    h("div", { class: "poster-pick" }, img, h("div", {},
      h("p", { class: "helptext", style: "margin-top:0" }, help + (perUser(col) ? " Each person's collection gets its own name on it." : "")),
      col.poster === "custom" ? h("div", { style: "display:flex;gap:8px;flex-wrap:wrap" },
        h("button", { class: "tool", onclick: () => file.click() }, C.posterHas?.[col.id] ? "Replace image" : "Upload image"),
        C.posterHas?.[col.id] ? h("button", { class: "tool", onclick: async () => {
          await api(`/api/collections/${encodeURIComponent(col.id)}/poster`, { method: "DELETE" });
          C.posterHas[col.id] = false; drawColEditor();
        } }, "Remove") : null, file) : null)));
}
/* ---- a box of removable chips with a search to add more (genres) */
function chipInput({ id, picked, options, counts = {}, placeholder, onChange }) {
  const set = (list) => { onChange([...new Set(list)]); document.getElementById(id)?.focus(); };
  const chips = h("div", { class: "lang-chips" }, picked.map((g) => h("span", { class: "lang-chip" }, g,
    h("button", { type: "button", title: `Remove ${g}`, "aria-label": `Remove ${g}`, onclick: () => set(picked.filter((x) => x !== g)) }, "×"))));
  const menu = h("div", { class: "lang-menu", role: "listbox" });
  let hits = [], at = 0;
  const lower = new Set(picked.map((x) => x.toLowerCase()));
  const show = () => {
    const q = input.value.trim().toLowerCase();
    hits = options.filter((g) => !lower.has(g.toLowerCase()) && (!q || g.toLowerCase().includes(q)))
      .sort((a, b) => (q && b.toLowerCase().startsWith(q)) - (q && a.toLowerCase().startsWith(q)) || (counts[b] || 0) - (counts[a] || 0) || a.localeCompare(b)).slice(0, 50);
    const typed = input.value.trim();
    if (typed && !hits.some((g) => g.toLowerCase() === typed.toLowerCase()) && !lower.has(typed.toLowerCase())) hits.push(typed);
    at = Math.min(at, Math.max(hits.length - 1, 0));
    menu.replaceChildren(...(hits.length ? hits.map((g, i) => h("div", { class: "lang-opt" + (i === at ? " on" : ""), role: "option",
      onmousedown: (e) => { e.preventDefault(); set([...picked, g]); } }, h("span", {}, g), h("span", { class: "why" }, counts[g] ? `${counts[g]} in your library` : "")))
      : [h("div", { class: "lang-opt none" }, "Type a genre")]));
    menu.classList.add("open");
  };
  const input = h("input", { id, type: "text", autocomplete: "off", placeholder,
    onfocus: show, oninput: () => { at = 0; show(); }, onblur: () => menu.classList.remove("open"),
    onkeydown: (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); at = (at + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % Math.max(hits.length, 1); show(); }
      else if (e.key === "Enter") { e.preventDefault(); if (hits[at]) set([...picked, hits[at]]); }
      else if (e.key === "Escape") { menu.classList.remove("open"); input.blur(); }
      else if (e.key === "Backspace" && !input.value && picked.length) set(picked.slice(0, -1));
    } });
  return h("div", { class: "lang-pick" }, chips, h("div", { class: "lang-search" }, input, menu));
}
function genrePicker(col) {
  col.genres = { include: [], exclude: [], ...(col.genres || {}) };
  const counts = {};
  for (const r of S.library || []) {
    if (col.applies !== "both" && r.kind !== col.applies) continue;
    for (const g of r.fields?.["silo.genres"] || []) counts[g] = (counts[g] || 0) + 1;
  }
  const options = Object.keys(counts);
  const box = (key, placeholder) => chipInput({ id: `genre-${key}`, picked: col.genres[key], options, counts, placeholder,
    onChange: (list) => { col.genres[key] = list; markDirty(); drawCollections(); } });
  const any = col.genres.include.length || col.genres.exclude.length;
  return [h("div", { class: "row tall" }, h("label", {}, "Genres"), box("include", "Any genre")),
    h("div", { class: "row tall" }, h("label", {}, "Leave out"), box("exclude", "No genre left out")),
    any ? h("p", { class: "helptext in" }, "Titles in at least one genre from the first box and none from the second.") : null];
}
/* ---- where the filters read each title's language, genres and year, said once under all three */
function filterNote(provider) {
  const where = !provider ? "These use Silo's language, genres and year for each title (Radarr's or Sonarr's language if Silo has none)."
    : provider === "trakt" || provider === "simkl" ? "These use what the list gives each title, else Silo's (or Radarr's or Sonarr's, for language)."
    : "The year comes from the list; language and genres come from Silo (or Radarr or Sonarr, for language).";
  return h("p", { class: "helptext in filter-note" }, `${where} Titles with no language, genre or year are kept.`);
}
function colFilters(col, provider) {
  return [...languagePicker(col, provider), ...genrePicker(col, provider), ...yearPicker(col, provider), filterNote(provider)];
}
/* ---- release years: from and/or to, both included */
function yearSaid(col) {
  const lo = yearOf(col.years?.from), hi = yearOf(col.years?.to);
  if (lo && hi) return lo === hi ? `Only titles released in ${lo}. ` : `Only titles released from ${lo} to ${hi}. `;
  if (lo) return `Only titles released in ${lo} or later. `;
  if (hi) return `Only titles released in ${hi} or earlier. `;
  return "";
}
function yearPicker(col) {
  col.years = { from: null, to: null, ...(col.years || {}) };
  const now = new Date().getFullYear();
  const help = h("p", { class: "helptext in" });
  const paint = () => { help.textContent = yearSaid(col).trim(); };
  const box = (key, label) => {
    const x = h("input", { id: `year-${key}`, type: "number", inputmode: "numeric", min: 1870, max: 2200, step: 1, placeholder: "Any", "aria-label": label });
    x.value = col.years[key] ?? "";
    x.addEventListener("input", () => { col.years[key] = yearOf(x.value); markDirty(); paint(); drawColRail(); drawColPreview(); });
    x.addEventListener("change", () => {
      const { from, to } = col.years;
      if (from && to && from > to) { col.years = { from: to, to: from }; drawCollections(); return; }  // the wrong way round: swap
      x.value = col.years[key] ?? "";
    });
    return x;
  };
  const quick = (t, from, to) => h("button", { type: "button", class: "tool", onclick: () => { col.years = { from, to }; markDirty(); drawCollections(); } }, t);
  paint();
  return [h("div", { class: "row" }, h("label", {}, "Released"), h("div", { class: "year-pair" }, box("from", "From year"), h("span", { class: "why" }, "to"), box("to", "To year"))),
    h("div", { class: "year-quick in" }, quick("2000 onwards", 2000, null), quick(`${now} onwards`, now, null),
      quick("Before 2000", null, 1999), col.years.from || col.years.to ? quick("Any year", null, null) : null),
    help];
}
/* ---- blocking one title: just this collection, or every one */
async function loadBlocklist() { C.block = await api("/api/blocklist").catch(() => C.block || []); }
function blockDialog(col, item) {
  const back = h("div", { class: "modal-back", onclick: (e) => { if (e.target === back) back.remove(); } });
  const go = async (scope) => {
    back.remove();
    try {
      await api("/api/blocklist", { method: "POST", body: { item, scope } });
      await loadBlocklist();
      C.listPrev = null;
      drawColPreview(); drawColRail();
      toast(`${item.title || "That title"} is blocked ${scope === "all" ? "from every collection" : `from ${col.name}`}. Undo it under Blocklist.`);
    } catch (e) { toast(e.message, true); }
  };
  const box = h("div", { class: "modal", role: "dialog", "aria-modal": "true" },
    h("h3", {}, `Block “${item.title || "this title"}”${item.year ? ` (${item.year})` : ""}?`),
    h("p", { class: "helptext" }, "It stays out from the next sync. You can let it back in from the Blocklist tab."),
    h("div", { class: "modal-actions" },
      h("button", { class: "btn", onclick: () => go(col.id) }, "Just this collection"),
      h("button", { class: "btn", onclick: () => go("all") }, "Every collection"),
      h("button", { class: "btn ghost", onclick: () => back.remove() }, "Cancel")));
  back.append(box);
  document.body.append(back);
  box.querySelector("button")?.focus();
  back.addEventListener("keydown", (e) => { if (e.key === "Escape") back.remove(); });
}
const blockBtn = (col, item) => h("button", { class: "block-btn", type: "button", title: "Block this title", "aria-label": `Block ${item.title || "this title"}`,
  onclick: (e) => { e.stopPropagation(); blockDialog(col, item); } }, "Block");
/* ---- original language: picked languages as chips, a search box to add more */
function languagePicker(col) {
  col.languages ||= [];
  col.languages_mode ||= "only";
  const names = S.meta.languages || {};
  const counts = {};
  for (const r of S.library || []) {
    if (col.applies !== "both" && r.kind !== col.applies) continue;
    const l = r.fields?.["silo.language"];
    if (l) counts[l] = (counts[l] || 0) + 1;
  }
  const nameOf = (c) => names[c] || c;
  const set = (list) => {
    col.languages = [...new Set(list)].sort((a, b) => nameOf(a).localeCompare(nameOf(b)));
    markDirty(); drawCollections();
    document.getElementById("langSearch")?.focus();
  };
  const chips = h("div", { class: "lang-chips" }, col.languages.map((c) => h("span", { class: "lang-chip" }, nameOf(c),
    h("button", { type: "button", title: `Remove ${nameOf(c)}`, "aria-label": `Remove ${nameOf(c)}`,
      onclick: () => set(col.languages.filter((x) => x !== c)) }, "×"))));
  const menu = h("div", { class: "lang-menu", role: "listbox" });
  let hits = [], at = 0;
  const show = () => {
    const q = input.value.trim().toLowerCase();
    hits = Object.keys(names).filter((c) => !col.languages.includes(c) && (!q || c === q || nameOf(c).toLowerCase().includes(q)))
      .sort((a, b) => (q && nameOf(b).toLowerCase().startsWith(q)) - (q && nameOf(a).toLowerCase().startsWith(q))
        || (counts[b] || 0) - (counts[a] || 0) || nameOf(a).localeCompare(nameOf(b)))
      .slice(0, 50);
    at = Math.min(at, Math.max(hits.length - 1, 0));
    menu.replaceChildren(...(hits.length ? hits.map((c, i) => h("div", { class: "lang-opt" + (i === at ? " on" : ""), role: "option",
      onmousedown: (e) => { e.preventDefault(); set([...col.languages, c]); } },
      h("span", {}, nameOf(c)), h("span", { class: "why" }, counts[c] ? `${counts[c]} in your library` : c)))
      : [h("div", { class: "lang-opt none" }, "No language matches")]));
    menu.classList.add("open");
    menu.children[at]?.scrollIntoView?.({ block: "nearest" });
  };
  const input = h("input", { id: "langSearch", type: "text", autocomplete: "off", placeholder: col.languages.length ? "Add a language" : "Search languages",
    onfocus: show, oninput: () => { at = 0; show(); }, onblur: () => menu.classList.remove("open"),
    onkeydown: (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); at = (at + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % Math.max(hits.length, 1); show(); }
      else if (e.key === "Enter") { e.preventDefault(); if (hits[at]) set([...col.languages, hits[at]]); }
      else if (e.key === "Escape") { menu.classList.remove("open"); input.blur(); }
      else if (e.key === "Backspace" && !input.value && col.languages.length) set(col.languages.slice(0, -1));
    } });
  const said = !col.languages.length ? null : col.languages_mode === "not"
    ? "Leaves out titles whose original language is one of these." : "Only titles whose original language is one of these.";
  return [colRow("Language", colSeg(col, "languages_mode", [["only", "Only these"], ["not", "Not these"]])),
    h("div", { class: "lang-pick in" }, chips, h("div", { class: "lang-search" }, input, menu)),
    said ? h("p", { class: "helptext in" }, said) : null];
}
/* ---- how often a list is read again */
const EVERY = [[1, "Every hour"], [3, "Every 3 hours"], [6, "Every 6 hours"], [12, "Every 12 hours"], [24, "Every 24 hours"], [168, "Every week"]];
function listEvery(col) {
  const L = col.list;
  if (!L.hours) L.hours = { hourly: 1, daily: 24, weekly: 168 }[L.schedule] || 24;
  delete L.schedule;
  const custom = C.everyCustom === col.id || !EVERY.some(([n]) => n === L.hours);
  const sel = h("select", {}, [...EVERY.map(([n, t]) => h("option", { value: n, selected: !custom && L.hours === n }, t)),
    h("option", { value: "custom", selected: custom }, "Every … hours")]);
  sel.onchange = () => {
    if (sel.value === "custom") C.everyCustom = col.id;
    else { C.everyCustom = null; L.hours = +sel.value; }
    markDirty(); drawColEditor();
    if (sel.value === "custom") document.getElementById("everyHours")?.focus();
  };
  const num = custom ? h("input", { id: "everyHours", type: "number", min: 1, max: 720, step: 1, value: L.hours, style: "width:80px",
    onchange: (e) => { L.hours = Math.max(1, Math.min(720, Math.round(+e.target.value) || 24)); e.target.value = L.hours; markDirty(); } }) : null;
  const runs = +(S.cfg.schedule?.every_hours || 0);
  const slow = readByUs(col) && runs && L.hours < runs
    ? h("p", { class: "helptext in" }, `Placarrd itself runs every ${runs} hours (Settings → Schedule), so this list is read at those runs. Press “Read the list again” to read it now.`) : null;
  return [h("div", { class: "row" }, h("label", {}, readByUs(col) ? "Read it" : "Refresh"), sel, num, num ? h("span", { class: "why" }, "hours") : null), slow];
}
/* ---- the order a list collection's titles go in */
const LIST_ORDERS = [["", "asc", "The list's order"], ["silo.added_ago", "asc", "Recently added to Silo"], ["silo.released_ago", "asc", "Newest release"],
  ["silo.released_ago", "desc", "Oldest release"], ["silo.title", "asc", "Title (A to Z)"], ["silo.rating_imdb", "desc", "IMDb rating"],
  ["silo.status", "asc", "Status (continuing shows first)"], ["random", "asc", "Random (shuffled each day)"]];
function listOrder(col) {
  col.sort ||= { field: "", dir: "asc" };
  const at = LIST_ORDERS.findIndex(([f, d]) => f === col.sort.field && (f === "" || f === "random" || d === col.sort.dir));
  const sel = h("select", {}, LIST_ORDERS.map(([, , t], i) => h("option", { value: i, selected: i === at }, t)),
    at < 0 ? h("option", { value: -1, selected: true }, `By ${fieldMeta(col.sort.field)?.label || col.sort.field}`) : null);
  sel.onchange = () => { const o = LIST_ORDERS[+sel.value]; if (o) { col.sort = { field: o[0], dir: o[1] }; markDirty(); drawCollections(); } };
  return h("div", { class: "row" }, h("label", {}, "Order"), sel);
}
/* ---- titles on the list that aren't on Silo */
async function loadArr(app) {
  C.arr ||= {};
  if (C.arr[app]) return;
  C.arr[app] = { loading: true };
  try { C.arr[app] = await api(`/api/collections/arr/${app}`); } catch (e) { C.arr[app] = { error: e.message }; }
  if (S.view === "collections") drawColEditor();
}
function arrPickers(M, app, name) {
  const o = C.arr?.[app];
  if (!o || o.loading) { loadArr(app); return h("p", { class: "helptext" }, `Reading ${name}'s quality profiles…`); }
  if (o.error) return h("p", { class: "warn" }, `${name}: ${o.error}`);
  const sel = (key, items, label) => {
    const x = h("select", {}, h("option", { value: "" }, `${label}: ${name}'s first`),
      items.map(([v, t]) => h("option", { value: v, selected: String(M[key]) === String(v) }, t)));
    x.onchange = () => { M[key] = x.value; markDirty(); };
    return x;
  };
  return h("div", { class: "row" }, h("label", {}, name),
    h("div", { class: "arr-picks" }, sel(`${app}_profile`, o.profiles.map((p) => [p.id, p.name]), "Quality"),
      sel(`${app}_root`, o.roots.map((r) => [r.path, r.path]), "Folder")));
}
function missingSection(col, tick, wrap) {
  const M = missingOf(col), mode = missingMode(M);
  const st = C.status[col.id] || {};
  const ph = S.cfg.sources.placeholders || {};
  const radarr = S.cfg.sources.radarr?.enabled, sonarr = S.cfg.sources.sonarr?.enabled;
  const wantsMovies = col.applies !== "series", wantsShows = col.applies !== "movie";
  const num = (key, max, after) => [colInput(M, key, { type: "number", min: 1, max, step: 1, class: "num-in" }), h("span", { class: "why" }, after)];
  const labels = h("datalist", { id: "missingLabels" }, ["Not in library", "Request needed", "Missing", "Wanted", "Coming to the server"].map((t) => h("option", { value: t })));
  const phRows = () => [
    !ph.enabled ? h("p", { class: "warn" }, "Placeholders need Coming soon set up first. Until then only what's on Silo goes in. ",
      h("a", { href: "/settings/placeholders" }, "Set up Coming soon"), " (you can switch off its own movies and shows).") : null,
    colRow("Label", colInput(M, "label", { list: "missingLabels", placeholder: "Not in library" }, true), labels),
    h("div", { class: "in" }, labelExample(M)),
    colRow("At most", ...num("max_placeholders", 100, "placeholders")),
    st.placeholders ? h("p", { class: "helptext in" }, `${st.placeholders.length} at the last sync.`) : null];
  const out = [
    st.missing != null ? h("p", { class: "helptext" },
      `${st.missing} title${st.missing === 1 ? "" : "s"} on the list ${st.missing === 1 ? "isn't" : "aren't"} on Silo at the last sync.`) : null,
    colRow("Do", h("div", { class: "seg seg-stack" }, [["leave", "Leave them out"], ["ph", "As placeholders"], ["grab", "Add to Radarr/Sonarr"]].map(([v, t]) =>
      h("button", { class: mode === v ? "on" : "", onclick: () => setMissingMode(col, v) }, t)))),
  ];
  if (mode === "leave") out.push(h("p", { class: "helptext in" }, "Only the list's titles you already have go in. Today lists the rest under Not on Silo."));
  if (mode === "ph") out.push(h("p", { class: "helptext in" }, "They go in with their real poster and the label below, and turn into the real title when it arrives."), ...phRows());
  if (mode === "grab") {
    const need = [wantsMovies && !radarr ? "Radarr" : null, wantsShows && !sonarr ? "Sonarr" : null].filter(Boolean);
    const n = Object.keys(st.grabbed || {}).length;
    out.push(
      need.length ? h("p", { class: "warn" }, `${need.join(" and ")} ${need.length > 1 ? "aren't" : "isn't"} set up in Settings, so ${need.length > 1 ? "nothing is" : need[0] === "Radarr" ? "movies aren't" : "shows aren't"} added.`) : null,
      wantsMovies && radarr ? arrPickers(M, "radarr", "Radarr") : null,
      wantsShows && sonarr ? arrPickers(M, "sonarr", "Sonarr") : null,
      colRow("At most", ...num("max_per_run", 50, "added each run")),
      h("div", { class: "in tick-col" }, tick(M, "search", "Search for them straight away"), tick(M, "placeholders", "Show a placeholder until each one arrives")),
      h("p", { class: "helptext in" }, "Only titles Radarr or Sonarr don't have already. Each is added once." + (n ? ` ${n} added so far.` : "")));
    if (M.placeholders) out.push(h("div", { class: "col-group" }, colSub("Placeholders"),
      M.search ? h("p", { class: "helptext in" }, "Titles already out on digital (or aired, for shows) that get searched for skip the placeholder, since they should download soon. If one still isn't on Silo 6 hours later, it gets one.") : null,
      ...phRows()));
  }
  const said = { leave: "Left out", ph: `As placeholders labelled “${M.label || "Not in library"}”`, grab: `Added to Radarr/Sonarr${M.placeholders ? ", with placeholders" : ""}` }[mode];
  return wrap("Titles you don't have", "What happens to titles that aren't on Silo?", said, ...out);
}
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function dayMonth(obj, key) {
  const [d, m] = String(obj[key] || "01-01").split("-").map(Number);
  const ds = h("select", {}, Array.from({ length: 31 }, (_, i) => h("option", { value: i + 1, selected: i + 1 === d }, String(i + 1))));
  const ms = h("select", {}, MONTH_NAMES.map((n, i) => h("option", { value: i + 1, selected: i + 1 === m }, n)));
  const upd = () => { obj[key] = `${String(ds.value).padStart(2, "0")}-${String(ms.value).padStart(2, "0")}`; markDirty(); drawColRail(); };
  ds.onchange = upd; ms.onchange = upd;
  return h("span", { class: "daymonth" }, ds, ms);
}
function windowEditor(col) {
  const W_ = col.window;
  const out = [colRow("When", h("div", { class: "seg seg-stack-phone" }, [["always", "Always"], ["dates", "Between dates"], ["weekdays", "On certain days"]].map(([v, t]) =>
    h("button", { class: W_.mode === v ? "on" : "", onclick: () => { col.window.mode = v; markDirty(); drawCollections(); } }, t))))];
  if (W_.mode === "dates") {
    W_.ranges ||= [];
    if (!W_.ranges.length) W_.ranges.push({ start: "01-12", end: "31-12" });
    W_.ranges.forEach((r, i) => out.push(h("div", { class: "row" }, h("label", {}, i ? "or" : "From"), dayMonth(r, "start"), h("span", { class: "why" }, "to"), dayMonth(r, "end"),
      W_.ranges.length > 1 ? h("button", { class: "tool", onclick: () => { W_.ranges.splice(i, 1); markDirty(); drawCollections(); } }, "Remove") : null)));
    out.push(h("div", { class: "in" }, h("button", { class: "tool add-dates", onclick: () => { W_.ranges.push({ start: "01-01", end: "07-01" }); markDirty(); drawCollections(); } }, "Add dates")));
    out.push(h("p", { class: "helptext in" }, "Every year. A range can run over New Year (20 Dec to 2 Jan)."));
  }
  if (W_.mode === "weekdays") {
    const set = new Set(W_.days || []);
    out.push(h("div", { class: "lib-checks in" }, DAY_NAMES.map((n, i) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: set.has(i), onchange: (e) => {
      if (e.target.checked) set.add(i); else set.delete(i); W_.days = [...set].sort(); markDirty(); drawColRail(); } }), n))));
  }
  if (W_.mode !== "always") out.push(h("p", { class: "helptext in" }, "Outside these times the collection is hidden and its rows are switched off. Days follow the time zone in Settings."));
  return out;
}
function drawColPreview() {
  const box = $("#colPreview");
  box.innerHTML = "";
  const col = curCol();
  if (!col) return;
  const st = C.status[col.id] || {};
  const head = h("div", { class: "panel-head" }, "Today");
  if (readByUs(col)) { drawListPreview(col, box); return; }
  if (col.kind === "list") {
    box.append(head, h("div", { class: "col-note" },
      h("p", {}, "Silo fills this one from the list and only shows titles you already have."),
      st.silo_id ? h("p", {}, `On Silo${st.count != null ? ` · ${st.count} titles at the last check` : ""}.`) : h("p", {}, "It's created on Silo at the next sync.")));
    return;
  }
  if (!S.library) {
    box.append(head, h("div", { class: "col-note" }, h("p", {}, S.libErrors && Object.keys(S.libErrors).length ? "" : "Connect Silo in Settings to see which of your titles this collection would hold.")));
    return;
  }
  const got = pickTitles(col, S.library);
  box.append(h("div", { class: "panel-head" }, `Today · ${got.length} title${got.length === 1 ? "" : "s"}`));
  if (!got.length) {
    box.append(h("div", { class: "col-note" }, h("p", {}, (col.conditions || []).some((c) => c.field) ? "Nothing in your library matches right now." + (col.hide_empty ? " It stays hidden on Silo until something does." : "") : "Add a condition to see what it would hold.")));
    return;
  }
  const grid = h("div", { class: "col-grid" });
  const sf = col.sort?.field;
  for (const r of got.slice(0, 120)) {
    const v = sf ? r.fields?.[sf] : null;
    grid.append(h("figure", { title: `${r.title} (${r.year || "?"})` }, blockBtn(col, { content_id: r.content_id, ids: r.ids, title: r.title, year: r.year, kind: r.kind }),
      h("img", { loading: "lazy", src: `/api/poster/${encodeURIComponent(r.content_id)}?w=150`, alt: "" }),
      h("figcaption", {}, h("span", {}, r.title), sf && v != null && v !== "" ? h("span", { class: "why" }, `${fieldMeta(sf)?.label || sf}: ${plain(v)}`) : null)));
  }
  box.append(grid);
  if (got.length > 120) box.append(h("p", { class: "helptext", style: "padding:0 14px 14px" }, `And ${got.length - 120} more.`));
}
/* A title that isn't on Silo: its real poster (TMDB or Radarr/Sonarr) with the label as a badge,
   the way it will look on Silo, or a plain card when no poster can be found. */
function artUrl(r) {
  const q = new URLSearchParams({ kind: r.kind === "movie" ? "movie" : "series", title: r.title || "" });
  for (const k of ["tmdb", "tvdb", "imdb"]) if (r[`${k}_id`]) q.set(k, r[`${k}_id`]);
  if (r.year) q.set("year", r.year);
  return `/api/collections/art?${q}`;
}
function missingPoster(r, label) {
  const card = () => h("div", { class: "ph-card" }, h("b", {}, r.title || "?"), r.year ? h("span", {}, String(r.year)) : null, h("i", {}, label));
  const box = h("div", { class: "ph-poster" }, h("img", { loading: "lazy", src: artUrl(r), alt: "",
    onerror: () => box.replaceWith(card()) }), label ? h("span", { class: "ph-badge" }, label) : null);
  return box;
}
function posterGrid(items, col = null) {
  return h("div", { class: "col-grid" }, items.slice(0, 300).map((r) => h("figure", { title: `${r.title} (${r.year || "?"})` + (r.placeholder ? " · placeholder" : "") },
    col ? blockBtn(col, r) : null,
    r.placeholder ? missingPoster(r, (curCol()?.missing?.label) || "Not in library")
      : h("img", { loading: "lazy", src: `/api/poster/${encodeURIComponent(r.content_id)}?w=150`, alt: "" }),
    h("figcaption", {}, h("span", {}, r.title)))));
}
let listPrevT = null;
function drawListPreview(col, box, refresh = false) {
  const key = JSON.stringify([col.id, col.list, col.applies, col.libraries, col.limit, col.name, col.languages, col.languages_mode, col.sort, col.missing?.placeholders, col.genres, col.years, (C.block || []).length]);
  const paint = (res) => {
    if (curCol() !== col) return;
    box.innerHTML = "";
    const again = h("button", { class: "btn ghost", onclick: () => drawListPreview(col, box, true) }, "Read the list again");
    if (res.error && !res.items) {
      box.append(h("div", { class: "panel-head" }, "Today"), h("div", { class: "col-note" }, h("p", { class: "warn" }, `Couldn't read the list: ${res.error}`), again));
      return;
    }
    const when = res.read ? new Date(res.read * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
    box.append(h("div", { class: "panel-head" }, res.whole ? `Today · ${res.count + (res.placeholders || 0)} titles · ${res.placeholders || 0} placeholder${res.placeholders === 1 ? "" : "s"}`
      : `Today · ${res.count} on Silo` + (res.missing ? ` · ${res.missing} not` : "")),
      h("div", { class: "col-note list-note" },
        h("p", {}, `${res.listed} titles on the list${when ? `, read ${when}` : ""}.`),
        res.error ? h("p", { class: "warn" }, `The last read failed (${res.error}), so this is the copy before it.`) : null, again));
    if (res.people) {
      box.append(h("ul", { class: "people" }, res.people.map((p) => h("li", {}, h("span", { class: "nm" }, p.title),
        h("span", { class: "why" }, `${p.count} on Silo` + (p.missing ? ` · ${p.missing} not` : ""))))));
    }
    if (res.items.length) box.append(posterGrid(res.items, col));
    else box.append(h("div", { class: "col-note" }, h("p", {}, "None of the list's titles are on Silo yet." + (col.hide_empty ? " It stays hidden on Silo until one is." : ""))));
    const list = (items) => h("ol", {}, items.map((m) => h("li", {}, m.title || m.imdb_id || `TMDB ${m.tmdb_id}`, m.year ? h("span", { class: "why" }, ` ${m.year}`) : null,
      m.user ? h("span", { class: "why" }, ` · ${m.user}`) : null, blockBtn(col, m))));
    if (res.over_limit) {
      box.append(h("details", { class: "missing" }, h("summary", {}, `Not making this collection (${res.over_limit}, ${res.limit}-title limit reached)`), list(res.over_limit_items)));
    }
    if (!res.whole && res.missing_items?.length) {
      box.append(h("details", { class: "missing" }, h("summary", {}, `Not on Silo (${res.missing})`), list(res.missing_items)));
    }
  };
  if (!refresh && C.listPrev?.key === key && C.listPrev.res) { paint(C.listPrev.res); return; }
  if ((col.list.preset === "list") && !col.list.url) {
    box.innerHTML = "";
    box.append(h("div", { class: "panel-head" }, "Today"), h("div", { class: "col-note" }, h("p", {}, "Paste a list link to see which of its titles you have.")));
    return;
  }
  box.innerHTML = "";
  box.append(h("div", { class: "panel-head" }, "Today"), h("div", { class: "col-note" }, h("p", {}, "Reading the list…")));
  clearTimeout(listPrevT);
  listPrevT = setTimeout(async () => {
    let res;
    try { res = await api("/api/collections/preview", { method: "POST", body: { collection: col, refresh } }); }
    catch (e) { res = { error: e.message }; }
    if (!res.error || res.items) C.listPrev = { key, res };
    paint(res);
  }, refresh ? 0 : 400);
}
/* ------------------------------------------------------ rows on Silo's pages */
async function drawRowsTab() {
  const box = $("#colRows");
  box.innerHTML = "";
  const pages = [["home", "Home"], ...(C.libs || []).map((l) => [l.id, l.name])];
  box.append(h("div", { class: "rows-bar" }, h("div", { class: "seg" }, pages.map(([k, n]) => h("button", { class: C.rowsScope === k ? "on" : "",
    onclick: () => { C.rowsScope = k; syncUrl(true); drawRowsTab(); } }, n)))));
  const list = h("ol", { class: "rowlist" });
  box.append(list, h("p", { class: "helptext", style: "padding:0 28px" },
    "This is the order everyone sees on Silo, saved as soon as you drop a row. Placarrd's rows are switched on and off by their collection; Silo's own rows can be switched here. Each profile can still hide or move rows for itself."));
  list.append(h("li", { class: "empty-li" }, "Loading…"));
  const scope = C.rowsScope === "home" ? "home" : "library";
  const q = scope === "home" ? "scope=home" : `scope=library&library_id=${encodeURIComponent(C.rowsScope)}`;
  let data;
  try { data = await api(`/api/collections/rows?${q}`); } catch (e) { list.innerHTML = ""; list.append(h("li", { class: "empty-li" }, `Couldn't read Silo's rows: ${e.message}`)); return; }
  list.innerHTML = "";
  if (!data.rows.length) list.append(h("li", { class: "empty-li" }, data.unsupported ? "This version of Silo doesn't have arrangeable rows." : "No rows on this page yet."));
  let dragged = null;
  const order = () => $$("li[data-id]", list).map((li) => li.dataset.id);
  const commit = async () => {
    try { await api("/api/collections/rows/order", { method: "PUT", body: { scope, library_id: scope === "library" ? C.rowsScope : null, ordered_ids: order() } }); toast("Row order saved on Silo"); }
    catch (e) { toast(e.message, true); drawRowsTab(); }
  };
  data.rows.forEach((r, i) => {
    const col = r.collection && cols().find((c) => c.id === r.collection);
    const star = h("button", { class: "tool star" + (r.featured ? " on" : ""), title: r.featured ? "The hero banner on this page" : "Make it the hero banner",
      onclick: async () => {
        try {
          if (col) { col.rows.hero = !r.featured; await save(); }
          await api(`/api/collections/rows/${encodeURIComponent(r.id)}`, { method: "PATCH", body: { featured: !r.featured } });
          drawRowsTab();
        } catch (e) { toast(e.message, true); }
      } }, r.featured ? "★ Hero" : "☆");
    const sw = col ? h("a", { href: "#", class: "why", onclick: (e) => { e.preventDefault(); C.tab = "edit"; C.id = col.id; drawCollections(); syncUrl(true); } }, "Edit collection")
      : h("button", { class: "switch" + (r.enabled ? " on" : ""), title: r.enabled ? "On for everyone" : "Off", onclick: async () => {
        try { await api(`/api/collections/rows/${encodeURIComponent(r.id)}`, { method: "PATCH", body: { enabled: !r.enabled } }); drawRowsTab(); } catch (e) { toast(e.message, true); } } });
    const li = h("li", { "data-id": r.id, draggable: "true", class: (r.enabled ? "" : "off") + (col ? " ours" : "") },
      h("span", { class: "grip", title: "Drag to move" }, "⋮⋮"),
      h("span", { class: "nm" }, r.title),
      h("span", { class: "tag" + (col ? " live" : "") }, col ? "Placarrd" : String(r.type || "Silo").replace(/_/g, " ")),
      star, sw,
      h("span", { class: "mv" },
        h("button", { class: "tool", title: "Move up", disabled: i === 0, onclick: () => { const p = li.previousElementSibling; if (p) { list.insertBefore(li, p); commit(); } } }, "↑"),
        h("button", { class: "tool", title: "Move down", disabled: i === data.rows.length - 1, onclick: () => { const n = li.nextElementSibling; if (n) { list.insertBefore(n, li); commit(); } } }, "↓")));
    li.addEventListener("dragstart", (e) => { dragged = li; li.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
    li.addEventListener("dragend", () => { li.classList.remove("dragging"); dragged = null; });
    li.addEventListener("dragover", (e) => {
      if (!dragged || dragged === li) return;
      e.preventDefault();
      const b = li.getBoundingClientRect();
      list.insertBefore(dragged, e.clientY < b.top + b.height / 2 ? li : li.nextSibling);
    });
    li.addEventListener("drop", (e) => { e.preventDefault(); commit(); });
    list.append(li);
  });
}
/* ------------------------------------------------------------- the blocklist */
async function drawBlockTab() {
  const box = $("#colBlock");
  if (!C.block) await loadBlocklist();
  const names = Object.fromEntries(cols().map((c) => [c.id, c.name]));
  const q = (C.blockQ || "").trim().toLowerCase();
  const items = (C.block || []).filter((b) => !q || `${b.title} ${b.year || ""}`.toLowerCase().includes(q)
    || (b.scope === "all" ? "every collection" : names[b.scope] || "").toLowerCase().includes(q))
    .sort((a, b) => String(b.added).localeCompare(String(a.added)));
  const search = h("input", { type: "search", placeholder: "Search blocked titles", value: C.blockQ || "", style: "max-width:320px",
    oninput: (e) => { C.blockQ = e.target.value; clearTimeout(drawBlockTab.t); drawBlockTab.t = setTimeout(() => { drawBlockTab().then(() => { const x = $("#colBlock input[type=search]"); x.focus(); x.setSelectionRange(x.value.length, x.value.length); }); }, 150); } });
  const row = (b) => {
    const sel = h("select", {}, h("option", { value: "all", selected: b.scope === "all" }, "Every collection"),
      ...cols().map((c) => h("option", { value: c.id, selected: b.scope === c.id }, c.name)),
      b.scope !== "all" && !names[b.scope] ? h("option", { value: b.scope, selected: true }, "A deleted collection") : null);
    sel.onchange = async () => { try { await api(`/api/blocklist/${b.id}`, { method: "PATCH", body: { scope: sel.value } }); await loadBlocklist(); C.listPrev = null; toast("Updated"); } catch (e) { toast(e.message, true); } };
    const cid = b.ids?.content_id;
    return h("li", { class: "block-row" },
      cid ? h("img", { src: `/api/poster/${encodeURIComponent(cid)}?w=92`, alt: "", loading: "lazy" }) : h("div", { class: "block-ph" }, (b.kind === "series" ? "Show" : "Movie")),
      h("div", { class: "block-main" }, h("b", {}, b.title), h("span", { class: "why" }, [b.year, b.kind === "series" ? "Show" : b.kind === "movie" ? "Movie" : null,
        b.added ? `blocked ${new Date(b.added).toLocaleDateString(undefined, { day: "numeric", month: "short" })}` : null].filter(Boolean).join(" · "))),
      sel,
      h("button", { class: "btn ghost", onclick: async () => { await api(`/api/blocklist/${b.id}`, { method: "DELETE" }); await loadBlocklist(); C.listPrev = null; drawBlockTab(); toast(`${b.title} can be in collections again`); } }, "Let back in"));
  };
  box.replaceChildren(h("div", { class: "block-page" },
    h("div", { class: "block-head" }, h("div", {}, h("h2", {}, "Blocklist"),
      h("p", { class: "helptext" }, "Titles kept out of collections, for one collection or every one. Block a title from any collection's preview with its Block button.")), search),
    (C.block || []).length ? (items.length ? h("ul", { class: "block-list" }, items.map(row)) : h("p", { class: "helptext" }, "Nothing matches that search."))
      : h("div", { class: "col-note" }, h("p", {}, "Nothing is blocked. Hover a title in a collection's preview and press Block to keep it out."))));
}
function setColTab(tab) {
  C.tab = tab;
  $$("#colTabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  $("#view-collections .col-body").style.display = tab === "edit" ? "" : "none";
  $("#colRows").style.display = tab === "rows" ? "" : "none";
  $("#colBlock").style.display = tab === "block" ? "" : "none";
  if (tab === "rows") drawRowsTab();
  if (tab === "block") drawBlockTab();
}

function drawCollections() {
  setColTab(C.tab || "edit");
  drawColRail(); drawColEditor(); drawColPreview();
  const n = cols().filter((c) => c.enabled).length;
  $("#colSub").textContent = n ? `${n} collection${n === 1 ? "" : "s"} on · synced to Silo on every run` : "Shelves of titles on Silo, kept up to date on every run.";
  if (C.wiz) drawColWizard();
}
async function openCollections() {
  drawCollections();
  loadSiloLibraries();
  C.status = await api("/api/collections/status").catch(() => ({}));
  C.onSilo = await api("/api/collections/on-silo").catch(() => null);
  await loadBlocklist();
  if (!S.library) {
    try { const res = await getLibrary(); S.library = res.rows; S.libErrors = res.errors || {}; } catch {}
  }
  if (S.view === "collections") drawCollections();
}
async function syncCollections(dry) {
  if (S.dirty) await save();
  if (S.dirty) return;
  try {
    await api("/api/collections/sync", { method: "POST", body: { dry } });
    toast(dry ? "Dry run started. See Activity for what would change." : "Syncing collections. Progress is on the Activity page.");
    watchRun();
  } catch (e) { toast(e.message, true); }
}
function initCollections() {
  $("#newColBtn").onclick = async () => { C.starters ||= await api("/api/collections/starters").catch(() => []); openColWizard(); };
  $$("#view-collections .rail-tools button[data-col]").forEach((b) => (b.onclick = () => colAction(b.dataset.col)));
  $("#colSyncBtn").onclick = () => syncCollections(false);
  $("#colDryBtn").onclick = () => syncCollections(true);
  $$("#colTabs button").forEach((b) => (b.onclick = () => { setColTab(b.dataset.tab); syncUrl(true); }));
}

/* ------------------------------------------------- new-collection wizard */
// One question per step. Each answer decides what the next step asks; finishing saves the
// collection and opens it in the editor.
const WIZ_KINDS = [
  ["rules", "Your library, by rules", "Pick titles already on Silo using anything Placarrd reads: plays, ratings, Sonarr and Radarr dates, Maintainerr, tags.", null],
  ["trakt", "Trakt", "Trending, popular, anticipated, box office, or any public Trakt list or watchlist.", "trakt"],
  ["simkl", "Simkl", "What's trending on Simkl today, this week or this month.", "simkl"],
  ["seerr", "Seerr requests", "What people asked for in Seerr: one collection for everyone, or one each.", "seerr"],
  ["imdb", "IMDb", "Top 250, most popular, box office, or any public IMDb list or watchlist.", null],
  ["letterboxd", "Letterboxd", "Any public Letterboxd list or watchlist. Movies only.", null],
  ["tmdb", "TMDB chart", "Trending, popular or top rated on TMDB. Silo reads it and keeps it up to date itself.", null],
  ["mdblist", "A list link (MDBList or TMDB)", "Paste a public MDBList or TMDB list. Silo reads it and keeps it up to date itself.", null],
];
const missingMode = (M) => (M.grab ? "grab" : M.placeholders ? "ph" : "leave");
function setMissingMode(col, mode) {
  const M = missingOf(col);
  if (mode === "leave") { M.placeholders = false; M.grab = false; }
  if (mode === "ph") { M.placeholders = true; M.grab = false; }
  if (mode === "grab" && !M.grab) { M.grab = true; M.placeholders = false; }  // asked again on the next step
  markDirty(); drawCollections();
}
function colWizSteps(col) {
  if (!col) return ["kind"];
  if (col.kind === "rules") return ["kind", "start", "rules", "filter", "order", "silo", "finish"];
  if (!readByUs(col)) return ["kind", "list", "order", "silo", "finish"];
  return ["kind", "list", "filter", "missing", ...(col.missing?.grab ? ["arr"] : []), "order", "silo", "finish"];
}
function openColWizard() {
  C.wiz = { col: null, step: 0, wasDirty: S.dirty, named: false, el: h("div", { class: "wiz-back col-wiz" }) };
  document.body.append(C.wiz.el);
  drawColWizard();
}
function closeColWizard(keep) {
  const W = C.wiz;
  if (!W) return;
  W.el.remove(); C.wiz = null;
  if (!keep && !W.wasDirty) { S.dirty = false; $("#dirty").classList.remove("on"); }
}
async function finishColWizard() {
  const col = C.wiz.col;
  closeColWizard(true);
  cols().push(col); C.id = col.id; C.tab = "edit";
  markDirty(); drawCollections(); syncUrl(true);
  await save();
}
function wizDefaultName(col) {
  if (col.kind === "rules") return col.name;
  const L = col.list, pm = provMeta(L.provider);
  if (L.provider === "tmdb") return `${TMDB_PRESETS[L.preset] || "Trending"} on TMDB`;
  if (L.provider === "seerr") return L.preset === "per_user" ? "{user}'s requests" : "Recently requested";
  if (L.preset === "list" || IMPORTED.includes(L.provider)) return col.name && col.name !== "New collection" ? col.name : "My list";
  return `${pm.presets?.[L.preset] || "Trending"} on ${pm.name}`;
}
function wizCard(on, title, about, onclick, extra = null) {
  return h("button", { class: "wiz-card" + (on ? " on" : ""), onclick }, h("b", {}, title), h("span", {}, about), extra);
}
function colTick(obj, key, label, help, after) {
  return h("label", { class: "wiz-check", title: help || "" },
    h("input", { type: "checkbox", checked: !!obj[key], onchange: (e) => { obj[key] = e.target.checked; after?.(); markDirty(); drawCollections(); } }), label);
}
function labelExample(M) {
  return h("div", { class: "label-eg" }, h("div", { class: "ph-poster eg" }, h("img", { src: "/samples/label-example.jpg", alt: "" }), h("span", { class: "ph-badge" }, M.label || "Not in library")),
    h("p", { class: "wiz-dim" }, "On Silo a placeholder has the title's real poster. With the Not in library overlay on (Designer), this label goes across the bottom so people can tell it isn't there yet. Pressing play shows a short Coming soon clip."));
}
function colWizField(label, ...kids) { return h("div", { class: "row" }, h("label", {}, label), ...kids); }
function drawColWizard() {
  const W = C.wiz;
  if (!W) return;
  const col = W.col;
  const steps = colWizSteps(col);
  W.step = Math.min(W.step, steps.length - 1);
  const id = steps[W.step];
  let body = [], canNext = !!col;
  const go = (d) => { W.step += d; drawColWizard(); W.el.querySelector(".wiz-body")?.scrollTo(0, 0); };
  const pick = (kind) => {
    if (kind === "rules") W.col = newCollection({ kind: "rules", conditions: [{ field: "", op: "lte", value: "" }] });
    else {
      const prov = kind;
      const pm = provMeta(prov);
      const pre = prov === "tmdb" ? "trending" : Object.keys(pm.presets || {})[0] || "";
      W.col = newCollection({ kind: "list", list: { provider: prov, preset: pre } });
    }
    W.named = false; drawColWizard();
  };

  if (id === "kind") {
    const cur = col ? (col.kind === "rules" ? "rules" : col.list.provider === "tmdb-list" ? "mdblist" : col.list.provider) : null;
    body = [h("h1", {}, "What kind of collection?"),
      h("p", {}, "A collection is a shelf of titles on Silo that Placarrd keeps up to date. Start with where its titles come from."),
      h("div", { class: "wiz-cards" }, WIZ_KINDS.map(([k, t, about, needs]) => {
        const src = needs && S.meta.sources.find((x) => x.key === needs);
        const off = src && !S.cfg.sources[needs]?.enabled;
        return wizCard(cur === k, t, about, () => pick(k), off ? h("span", { class: "why" }, `Needs your ${src.name} key in Settings`) : null);
      }))];
  } else if (id === "start") {
    const starters = (C.starters || []).filter((s) => s.kind === "rules");
    const chosen = W.starter || "";
    body = [h("h1", {}, "Start from an idea, or from scratch?"),
      h("p", {}, "Each idea fills in the rules for you. You can change them on the next step."),
      h("div", { class: "wiz-cards" },
        wizCard(chosen === "", "From scratch", "Write your own rules.", () => { W.starter = ""; W.col = newCollection({ kind: "rules" }); W.named = false; drawColWizard(); }),
        starters.map((s) => {
          const on = s.needs === "silo" || S.cfg.sources[s.needs]?.enabled;
          const src = S.meta.sources.find((x) => x.key === s.needs);
          return wizCard(chosen === s.name, s.label || s.name, s.about || "", () => {
            W.starter = s.name; const c = newCollection(s); delete c.needs; delete c.about; delete c.label; c.id = col.id; W.col = c; W.named = false; drawColWizard();
          }, !on && src ? h("span", { class: "why" }, `Needs ${src.name} set up in Settings`) : null);
        }))];
  } else if (id === "rules") {
    const noRules = !col.conditions.some((c) => c.field);
    canNext = !noRules;
    body = [h("h1", {}, "Which titles go in?"),
      h("p", {}, "A title goes in when it matches these rules. Pick a value, how to compare it, and what to compare it with."),
      colWizField("For", colSeg(col, "applies", [["movie", "Movies"], ["series", "Shows"], ["both", "Both"]])),
      colWizField("Match", colSeg(col, "match", [["all", "All of these"], ["any", "Any of these"]])),
      h("div", { style: "margin-top:10px" }, condList(col)),
      h("button", { class: "btn ghost", style: "margin-top:10px;width:100%", onclick: () => { col.conditions.push({ field: "", op: "lte", value: "" }); markDirty(); drawCollections(); } }, "Add a condition"),
      noRules ? h("p", { class: "wiz-dim", style: "margin-top:10px" }, "Add at least one rule to carry on.") : null];
  } else if (id === "list") {
    const L = col.list;
    const presetSel = (presets, label) => {
      const pre = h("select", {}, Object.entries(presets).map(([v, t]) => h("option", { value: v, selected: L.preset === v }, t)));
      pre.onchange = () => { L.preset = pre.value; markDirty(); drawCollections(); };
      return colWizField(label, pre);
    };
    const rows = [];
    if (L.provider === "tmdb") {
      rows.push(presetSel(TMDB_PRESETS, "Chart"));
      if (L.preset === "trending") {
        rows.push(colWizField("Show", colSeg(col, "media_type", [["all", "Both"], ["movie", "Movies"], ["tv", "Shows"]], "list")));
        rows.push(colWizField("Period", colSeg(col, "time_window", [["day", "Today"], ["week", "This week"]], "list")));
      }
    } else if (IMPORTED.includes(L.provider)) {
      rows.push(colWizField("Site", colSeg(col, "provider", [["mdblist", "MDBList"], ["tmdb-list", "TMDB"]], "list")));
      rows.push(colWizField("Link", colInput(L, "url", { placeholder: L.provider === "mdblist" ? "https://mdblist.com/lists/…" : "https://www.themoviedb.org/list/…" })));
    } else {
      const pm = provMeta(L.provider);
      const src = S.meta.sources.find((x) => x.key === pm.needs);
      if (src && !S.cfg.sources[src.key]?.enabled)
        rows.push(h("p", { class: "warn" }, `${src.name} is off, so this list can't be read yet. Add your own key under `, h("a", { href: `/settings/${src.key}` }, `Settings → ${src.name}`), " and turn it on. You can still finish setting it up now."));
      if (Object.keys(pm.presets || {}).length > 1) rows.push(presetSel(pm.presets, L.provider === "seerr" ? "Make" : "List"));
      if (L.preset === "list") {
        const ph = { trakt: "https://trakt.tv/users/name/lists/list-name", imdb: "https://www.imdb.com/list/ls012345678/", letterboxd: "https://letterboxd.com/name/list/list-name/" }[L.provider];
        rows.push(colWizField("Link", colInput(L, "url", { placeholder: ph })));
      }
      if (L.provider === "seerr") {
        const sts = h("select", {}, Object.entries(S.meta.lists?.seerr_status || {}).map(([v, t]) => h("option", { value: v, selected: L.status === v }, t)));
        sts.onchange = () => { L.status = sts.value; markDirty(); drawCollections(); };
        rows.push(colWizField("Requests", sts));
        if (L.preset === "per_user") rows.push(h("p", { class: "wiz-dim" }, "Each person gets their own collection, holding only what they asked for."));
      }
      rows.push(colWizField("For", colSeg(col, "applies", [["movie", "Movies"], ["series", "Shows"], ["both", "Both"]])));
    }
    rows.push(...listEvery(col));
    body = [h("h1", {}, "Which list?"),
      h("p", {}, readByUs(col) ? "Placarrd reads this list as often as you pick here, and matches its titles to what's on Silo."
        : "Silo reads this list itself as often as you pick here, and shows the titles you already have."), ...rows];
  } else if (id === "filter") {
    const prov = col.kind === "list" ? col.list.provider : undefined;
    body = [h("h1", {}, "Any languages, genres or years to keep or leave out?"),
      h("p", {}, "Optional. Narrow the collection down by the original language, the genres and the release year of each title. Leave them empty to take everything."),
      ...colFilters(col, prov)];
  } else if (id === "missing") {
    const M = missingOf(col), mode = missingMode(M);
    const ph = S.cfg.sources.placeholders || {};
    body = [h("h1", {}, "What about titles you don't have?"),
      h("p", {}, "Lists often include titles that aren't on Silo yet. Choose what happens to them."),
      h("div", { class: "wiz-cards one" },
        wizCard(mode === "leave", "Leave them out", "Only titles already on Silo go in. The edit screen lists the rest so you can see what's missing.", () => setMissingMode(col, "leave")),
        wizCard(mode === "ph", "Show them as placeholders", "They go in too, with their real poster and a label such as “Not in library”. They turn into the real title when it arrives.", () => setMissingMode(col, "ph")),
        wizCard(mode === "grab", "Add them to Radarr and Sonarr", "Placarrd adds them so they download, and they join the collection when they arrive. Quality and folders come next.", () => setMissingMode(col, "grab")))];
    if (mode === "ph") {
      if (!ph.enabled) body.push(h("p", { class: "warn" }, "Placeholders need Coming soon set up first. Until then only what's on Silo goes in. ", h("a", { href: "/settings/placeholders" }, "Set up Coming soon")));
      body.push(colWizField("Label", colInput(M, "label", { placeholder: "Not in library" }, true)), labelExample(M),
        colWizField("At most", colInput(M, "max_placeholders", { type: "number", min: 1, max: 100, step: 1, class: "num-in" }), h("span", { class: "why" }, "placeholders")));
    }
  } else if (id === "arr") {
    const M = missingOf(col);
    const radarr = S.cfg.sources.radarr?.enabled, sonarr = S.cfg.sources.sonarr?.enabled;
    const wantsMovies = col.applies !== "series", wantsShows = col.applies !== "movie";
    const need = [wantsMovies && !radarr ? "Radarr" : null, wantsShows && !sonarr ? "Sonarr" : null].filter(Boolean);
    body = [h("h1", {}, "How should they be added?"),
      h("p", {}, "Placarrd adds titles Radarr or Sonarr don't have yet, a few each run, and never adds the same one twice."),
      need.length ? h("p", { class: "warn" }, `${need.join(" and ")} ${need.length > 1 ? "aren't" : "isn't"} set up in Settings yet, so ${need.length > 1 ? "nothing is" : need[0] === "Radarr" ? "movies aren't" : "shows aren't"} added until ${need.length > 1 ? "they are" : "it is"}.`) : null,
      wantsMovies && radarr ? arrPickers(M, "radarr", "Radarr") : null,
      wantsShows && sonarr ? arrPickers(M, "sonarr", "Sonarr") : null,
      colWizField("At most", colInput(M, "max_per_run", { type: "number", min: 1, max: 50, step: 1, class: "num-in" }), h("span", { class: "why" }, "added each run")),
      colTick(M, "search", "Search for them straight away", "Off adds them as monitored without searching."),
      colTick(M, "placeholders", "Show a placeholder until each one arrives", ""),
      M.placeholders ? h("div", { class: "sub-rows" },
        colWizField("Label", colInput(M, "label", { placeholder: "Not in library" }, true)), labelExample(M),
        h("p", { class: "wiz-dim" }, "Titles that are already out on digital and get searched for skip the placeholder, since they should download soon. If one still isn't on Silo 6 hours later, it gets one.")) : null];
  } else if (id === "order") {
    const rows = [];
    if (col.kind === "rules") {
      rows.push(colWizField("Order", sortOptions(col)));
      if (col.sort.field && col.sort.field !== "random") rows.push(colWizField("", colSeg(col, "dir", [["asc", "Lowest first"], ["desc", "Highest first"]], "sort")));
    } else if (readByUs(col)) rows.push(listOrder(col));
    rows.push(colWizField("Limit", colInput(col, "limit", { type: "number", min: 0, step: 1, class: "num-in" }), h("span", { class: "why" }, "titles (0 for no limit)")));
    if (readByUs(col) && col.missing?.placeholders) rows.push(h("p", { class: "wiz-dim" }, "Placeholders count toward the limit."));
    body = [h("h1", {}, col.kind === "rules" || readByUs(col) ? "In what order, and how many?" : "How many titles?"),
      h("p", {}, col.kind === "rules" || readByUs(col) ? "The order the titles appear in on Silo, and the most it holds. With a limit, the first ones in this order are kept."
        : "Silo keeps the list's own order. Set the most it holds."), ...rows];
  } else if (id === "silo") {
    const R = col.rows;
    body = [h("h1", {}, "Where should it show on Silo?"),
      h("p", {}, "Pick the libraries it belongs to, then where people see it."),
      h("div", { class: "wiz-lab" }, "Libraries"), libraryPicker(col),
      h("div", { class: "wiz-lab", style: "margin-top:14px" }, "Show on"),
      h("div", {},
        colTick(col, "show_in_tab", "The library's Collections tab", "Off keeps it hidden, unless a row shows it."),
        perUser(col) ? null : colTick(R, "home", "A row on Home"),
        perUser(col) ? null : colTick(R, "library_pages", "A row on its library pages"),
        col.kind === "rules" || readByUs(col) ? colTick(col, "hide_empty", "Hide it while nothing matches") : null),
      h("p", { class: "wiz-dim" }, "You can make it the hero banner, rename its row, or only show it on certain dates on the edit screen.")];
  } else if (id === "finish") {
    if (!W.named) { col.name = wizDefaultName(col); W.named = true; }
    body = [h("h1", {}, "Name it"),
      h("p", {}, "This is the name people see on Silo." + (perUser(col) ? " Put {user} where each person's name goes." : "")),
      colWizField("Name", colInput(col, "name")),
      colWizField("About", colInput(col, "description", { placeholder: "Optional. Shown on Silo." })),
      h("p", { class: "wiz-dim" }, "It gets a Placarrd poster with its name. You can upload your own, or use Silo's, on the edit screen. Placarrd creates it on Silo at the next sync.")];
  }

  const back = W.step > 0 ? h("button", { class: "btn ghost", onclick: () => go(-1) }, "Back") : null;
  const last = id === "finish";
  const next = h("button", { class: "btn", disabled: !canNext, onclick: () => {
    // read the fields as they are now: typing doesn't redraw the step
    const stop = id === "list" && col.list.preset !== undefined && (["mdblist", "tmdb-list"].includes(col.list.provider) || col.list.preset === "list") && !col.list.url?.trim()
      ? "Paste the list's link first." : id === "finish" && !col.name.trim() ? "Give it a name first." : "";
    if (stop) return toast(stop, true);
    return last ? finishColWizard() : go(1);
  } }, last ? "Create collection" : "Next");
  const dots = h("div", { class: "wiz-dots" }, (col ? steps : ["kind", "", "", "", ""]).map((_, i) => h("i", { class: i < W.step ? "done" : i === W.step ? "on" : "" })));
  W.el.replaceChildren(h("div", { class: "wiz" },
    h("div", { class: "wiz-top" }, h("div", { class: "brand" }, h("span", { class: "mark" }), "NEW COLLECTION"), dots),
    h("div", { class: "wiz-body" }, body),
    h("div", { class: "wiz-foot" }, h("button", { class: "btn ghost", onclick: () => closeColWizard(false) }, "Cancel"), h("span", { class: "spacer" }), back, next)));
}
