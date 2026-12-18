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
    show_in_tab: true, hide_empty: true, description: "", languages: ["en"], languages_mode: "only",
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
async function drawColNewMenu() {
  const m = $("#newColMenu");
  m.innerHTML = "";
  C.starters ||= await api("/api/collections/starters").catch(() => []);
  const add = (p) => { const c = newCollection(p); delete c.needs; delete c.about; delete c.label; cols().push(c); C.id = c.id; markDirty(); drawCollections(); syncUrl(true); m.classList.remove("open"); };
  m.append(h("button", { onclick: () => add({}) }, "Blank collection"));
  const groups = [["From your services", C.starters.filter((s) => s.kind === "rules")],
    ["Lists Silo keeps up to date", C.starters.filter((s) => s.kind === "list" && IMPORTED.includes(s.list.provider))],
    ["Lists Placarrd reads", C.starters.filter((s) => s.kind === "list" && !IMPORTED.includes(s.list.provider))]];
  for (const [label, items] of groups) {
    m.append(h("div", { class: "menu-sep" }, label));
    for (const s of items) {
      const on = s.needs === "silo" || S.cfg.sources[s.needs]?.enabled;
      const src = S.meta.sources.find((x) => x.key === s.needs);
      m.append(h("button", { title: s.about || "", onclick: () => add(s) }, h("span", {}, s.label || s.name),
        !on && src ? h("span", { class: "why" }, `${src.name} is off`) : null));
    }
  }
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
function drawColEditor() {
  const box = $("#colEditor");
  box.innerHTML = "";
  const col = curCol();
  if (!col) {
    box.append(h("div", { class: "blank" }, h("h2", {}, "No collections yet"),
      h("p", {}, "A collection is a shelf of titles on Silo, kept up to date on every run. Pick one from ", h("b", {}, "New"), " to start: most watched, coming soon, leaving soon, new seasons, a TMDB chart or any list link.")));
    return;
  }
  C.id = col.id;
  const st = C.status[col.id] || {};
  box.append(sec("Collection",
    h("div", { class: "row" }, h("label", {}, "Name"), colInput(col, "name")),
    h("div", { class: "row" }, h("label", {}, "About"), colInput(col, "description", { placeholder: "Optional. Shown on Silo." })),
    h("div", { class: "row" }, h("label", {}, "Titles"), colSeg(col, "kind", [["rules", "Pick with rules"], ["list", "Follow a list"]])),
    clashBox(col) || (st.error ? h("p", { class: "warn", style: "margin-top:10px" }, `Last sync: ${st.error}`) : null)));

  if (col.kind === "rules") {
    const noRules = !col.conditions.some((c) => c.field);
    box.append(sec("Include titles when",
      noRules ? h("p", { class: "warn" }, "Add at least one condition. A collection without rules stays empty.") : null,
      h("div", { class: "row" }, h("label", {}, "For"), colSeg(col, "applies", [["movie", "Movies"], ["series", "Shows"], ["both", "Both"]])),
      languagePicker(col),
      genrePicker(col),
      h("div", { class: "row" }, h("label", {}, "Match"), colSeg(col, "match", [["all", "All of these"], ["any", "Any of these"]])),
      h("div", { style: "margin-top:10px" }, condList(col)),
      h("button", { class: "btn ghost", style: "margin-top:10px;width:100%", onclick: () => { col.conditions.push({ field: "", op: "lte", value: "" }); markDirty(); drawCollections(); } }, "Add a condition")));
    box.append(sec("Order",
      h("div", { class: "row" }, h("label", {}, "Sort by"), sortOptions(col)),
      col.sort.field && col.sort.field !== "random" ? h("div", { class: "row" }, h("label", {}, ""), colSeg(col, "dir", [["asc", "Lowest first"], ["desc", "Highest first"]], "sort")) : null,
      h("div", { class: "row" }, h("label", {}, "Keep"), colInput(col, "limit", { type: "number", min: 0, step: 1, style: "width:90px" }), h("span", { class: "why" }, "titles (0 keeps all)")),
      h("p", { class: "helptext" }, "Titles with no value for the sort go last.")));
  } else {
    const L = col.list;
    const prov = h("select", {}, LIST_SOURCES.map(([v, t]) => h("option", { value: v, selected: L.provider === v }, t)));
    prov.onchange = () => {
      L.provider = prov.value;
      const pre = Object.keys(L.provider === "tmdb" ? TMDB_PRESETS : provMeta(L.provider).presets);
      if (!pre.includes(L.preset)) L.preset = pre[0] || "";
      markDirty(); drawCollections();
    };
    const rows = [h("div", { class: "row" }, h("label", {}, "Source"), prov)];
    const presetSel = (presets, label) => {
      const pre = h("select", {}, Object.entries(presets).map(([v, t]) => h("option", { value: v, selected: L.preset === v }, t)));
      pre.onchange = () => { L.preset = pre.value; markDirty(); drawCollections(); };
      return h("div", { class: "row" }, h("label", {}, label), pre);
    };
    const media = () => h("div", { class: "row" }, h("label", {}, "Show"), colSeg(col, "media_type", [["all", "Both"], ["movie", "Movies"], ["tv", "Shows"]], "list"));
    if (L.provider === "tmdb") {
      rows.push(presetSel(TMDB_PRESETS, "Chart"));
      if (["trending"].includes(L.preset)) {
        rows.push(media());
        rows.push(h("div", { class: "row" }, h("label", {}, "Period"), colSeg(col, "time_window", [["day", "Today"], ["week", "This week"]], "list")));
      }
    } else if (IMPORTED.includes(L.provider)) {
      rows.push(h("div", { class: "row" }, h("label", {}, "Link"), colInput(L, "url", { placeholder: L.provider === "mdblist" ? "https://mdblist.com/lists/…" : "https://www.themoviedb.org/list/…" })));
      if (L.provider === "mdblist") rows.push(h("p", { class: "helptext" }, "Public lists need no key. For private lists, add your own MDBList API key in Silo under Admin → Integrations → Providers."));
    } else {
      const pm = provMeta(L.provider);
      const src = S.meta.sources.find((x) => x.key === pm.needs);
      if (src && !S.cfg.sources[src.key]?.enabled) {
        rows.push(h("p", { class: "warn" }, `${src.name} is off. Add your own key under `, h("a", { href: `/settings/${src.key}` }, `Settings → ${src.name}`), " and turn it on."));
      }
      const presets = pm.presets || {};
      if (Object.keys(presets).length > 1) rows.push(presetSel(presets, L.provider === "seerr" ? "Make" : "List"));
      if (L.preset === "list") {
        const ph = { trakt: "https://trakt.tv/users/name/lists/list-name", imdb: "https://www.imdb.com/list/ls012345678/",
          letterboxd: "https://letterboxd.com/name/list/list-name/" }[L.provider];
        rows.push(h("div", { class: "row" }, h("label", {}, "Link"), colInput(L, "url", { placeholder: ph }, true)));
        rows.push(h("p", { class: "helptext" }, L.provider === "letterboxd" ? "Public lists and watchlists. Letterboxd only has movies."
          : L.provider === "imdb" ? "Public lists and watchlists (/user/ur…/watchlist)." : "Public lists, official lists and watchlists."));
      }
      if (L.provider === "seerr") {
        const sts = h("select", {}, Object.entries(S.meta.lists?.seerr_status || {}).map(([v, t]) => h("option", { value: v, selected: L.status === v }, t)));
        sts.onchange = () => { L.status = sts.value; markDirty(); drawCollections(); };
        rows.push(h("div", { class: "row" }, h("label", {}, "Requests"), sts));
        if (L.preset === "per_user") rows.push(h("p", { class: "helptext" }, "Each person gets their own collection, named from this one. Put {user} in the name where their name goes, for example “{user}'s requests”."));
      }
      rows.push(h("div", { class: "row" }, h("label", {}, "For"), colSeg(col, "applies", [["movie", "Movies"], ["series", "Shows"], ["both", "Both"]])));
      rows.push(languagePicker(col, L.provider));
      rows.push(genrePicker(col, L.provider));
      rows.push(listOrder(col));
    }
    if (readByUs(col)) {
      missingOf(col);
      rows.push(h("div", { class: "row" }, h("label", {}, "Holds"), colSeg(col, "placeholders", [[false, "What's on Silo"], [true, "The whole list"]], "missing")));
      rows.push(h("p", { class: "helptext" }, col.missing.placeholders
        ? "Titles you don't have yet are in it too, as placeholders labelled under Missing titles below. They turn into the real title when it arrives."
        : "Only the list's titles you already have. The rest are listed under Not on Silo."));
      if (col.missing.placeholders && !(S.cfg.sources.placeholders || {}).enabled)
        rows.push(h("p", { class: "warn" }, "Titles you don't have need Coming soon placeholders, which aren't set up yet. Until then only what's on Silo goes in. ",
          h("a", { href: "/settings/placeholders" }, "Set up Coming soon")));
    }
    rows.push(listEvery(col));
    rows.push(h("div", { class: "row" }, h("label", {}, "Keep"), colInput(col, "limit", { type: "number", min: 0, step: 1, style: "width:90px" }),
      h("span", { class: "why" }, readByUs(col) ? (perUser(col) ? "titles each (0 keeps all)" : "titles (0 keeps all)") : "titles at most")));
    box.append(sec("List", ...rows,
      h("p", { class: "helptext" }, readByUs(col)
        ? (col.missing?.placeholders ? "Placarrd reads this list that often and keeps a collection on Silo of the whole list, in the order above, up to the number you keep. Today shows exactly what goes in."
          : "Placarrd reads this list that often and keeps a collection on Silo of the titles you already have, in the order above, up to the number you keep. Today shows exactly what goes in.")
        : "Silo reads this list itself that often and shows the titles you already have, in the list's order. Changing the source or libraries makes Silo import it again.")));
  }

  const tick = (obj, key, label, help) => h("label", { class: "check", title: help || "" },
    h("input", { type: "checkbox", checked: !!obj[key], onchange: (e) => { obj[key] = e.target.checked; markDirty(); drawCollections(); } }), label);
  col.rows ||= { home: false, library_pages: false, hero: false, size: 20, title: "" };
  col.window ||= { mode: "always", ranges: [], days: [] };
  const R = col.rows;
  const anyRow = R.home || R.library_pages;
  box.append(sec("On Silo",
    h("div", { class: "row" }, h("label", {}, "Libraries")), libraryPicker(col),
    h("div", { style: "margin-top:10px;display:grid;gap:8px" },
      tick(col, "show_in_tab", "Show on the library's Collections tab", "Off keeps it hidden on Silo, unless a row shows it."),
      col.kind === "rules" || readByUs(col) ? tick(col, "hide_empty", "Hide it while nothing matches") : null)));
  box.append(posterSection(col));
  if (readByUs(col)) box.append(missingSection(col, tick));
  if (perUser(col)) box.append(sec("Rows", h("p", { class: "helptext" }, "Collections made for each person show on the library's Collections tab. They don't get rows of their own.")));
  else box.append(sec("Rows",
    h("div", { style: "display:grid;gap:8px" },
      tick(R, "home", "A row on Home"),
      tick(R, "library_pages", "A row on its library pages"),
      anyRow ? tick(R, "hero", "Make it the hero banner at the top", "Silo has one hero banner per page, so this takes over from the current one.") : null),
    anyRow ? h("div", { class: "row", style: "margin-top:10px" }, h("label", {}, "Row name"), colInput(R, "title", { placeholder: col.name })) : null,
    anyRow ? h("div", { class: "row" }, h("label", {}, "Show"), colInput(R, "size", { type: "number", min: 1, max: 500, step: 1, style: "width:90px" }), h("span", { class: "why" }, "titles in the row")) : null,
    h("p", { class: "helptext" }, anyRow ? "Arrange where it sits among Silo's own rows in the Rows tab, after a sync." : "Everyone sees Home rows; each profile can still hide or move them for itself.")));
  box.append(sec("When it shows", windowEditor(col)));
}
/* ---- a collection on Silo already has this name: take it over, or rename (asked once, here) */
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
function posterSection(col) {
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
  return sec("Poster",
    h("div", { class: "row" }, h("label", {}, "Poster"), colSeg(col, "poster", [["auto", "Placarrd"], ["custom", "Your own"], ["silo", "Silo's"]])),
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
function genrePicker(col, provider) {
  col.genres = { include: [], exclude: [], ...(col.genres || {}) };
  const counts = {};
  for (const r of S.library || []) {
    if (col.applies !== "both" && r.kind !== col.applies) continue;
    for (const g of r.fields?.["silo.genres"] || []) counts[g] = (counts[g] || 0) + 1;
  }
  const options = Object.keys(counts);
  const box = (key, placeholder) => chipInput({ id: `genre-${key}`, picked: col.genres[key], options, counts, placeholder,
    onChange: (list) => { col.genres[key] = list; markDirty(); drawCollections(); } });
  const where = !provider ? "Silo's genres for each title." : provider === "trakt" || provider === "simkl"
    ? "The genres the list gives each title, else Silo's." : "Silo's genres for each title.";
  const any = col.genres.include.length || col.genres.exclude.length;
  return [h("div", { class: "row" }, h("label", {}, "Genres")),
    h("div", { class: "genre-pair" }, h("span", { class: "why" }, "Only"), box("include", "Any genre")),
    h("div", { class: "genre-pair" }, h("span", { class: "why" }, "Not"), box("exclude", "No genre left out")),
    h("p", { class: "helptext" }, (any ? "Titles in at least one genre from the first box and none from the second. " : "Every genre for now. ") + where + " Titles with no genre data are kept.")];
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
function languagePicker(col, provider) {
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
  const where = !provider ? "Silo's language for each title (or Radarr's or Sonarr's)."
    : provider === "trakt" || provider === "simkl" ? "The language the list gives each title, else Silo's (or Radarr's or Sonarr's)."
    : "This list doesn't say, so Silo's language for each title is used (or Radarr's or Sonarr's).";
  const said = !col.languages.length ? "No languages picked: any language. "
    : col.languages_mode === "not" ? "Leaves out titles whose original language is one of these. " : "Only titles whose original language is one of these. ";
  return [h("div", { class: "row" }, h("label", {}, "Language"),
      colSeg(col, "languages_mode", [["only", "Only these"], ["not", "Not these"]])),
    h("div", { class: "lang-pick" }, chips, h("div", { class: "lang-search" }, input, menu)),
    h("p", { class: "helptext" }, said + where)];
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
    ? h("p", { class: "helptext" }, `Placarrd itself runs every ${runs} hours (Settings → Schedule), so this list is read at those runs. Press “Read the list again” to read it now.`) : null;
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
function missingSection(col, tick) {
  const M = missingOf(col);
  const st = C.status[col.id] || {};
  const ph = S.cfg.sources.placeholders || {};
  const radarr = S.cfg.sources.radarr?.enabled, sonarr = S.cfg.sources.sonarr?.enabled;
  const wantsMovies = col.applies !== "series", wantsShows = col.applies !== "movie";
  const num = (key, max, after) => [colInput(M, key, { type: "number", min: 1, max, step: 1, style: "width:90px" }), h("span", { class: "why" }, after)];
  const labels = h("datalist", { id: "missingLabels" }, ["Not in library", "Request needed", "Missing", "Wanted", "Coming to the server"].map((t) => h("option", { value: t })));
  const out = [
    h("p", { class: "helptext", style: "margin-top:0" }, st.missing != null
      ? `${st.missing} title${st.missing === 1 ? "" : "s"} on the list ${st.missing === 1 ? "isn't" : "aren't"} on Silo at the last sync.` : "Titles on the list that aren't on Silo yet."),
    h("p", { class: "helptext" }, M.placeholders ? "The collection holds the whole list (List → Holds), so each of these gets a placeholder:"
      : "To show them in the collection as placeholders, set List → Holds to “The whole list”."),
  ];
  if (M.placeholders) {
    if (!ph.enabled) out.push(h("p", { class: "warn" }, "Placeholders need their folders set up first: ", h("a", { href: "/settings/placeholders" }, "Settings → Coming soon"), ". Turn it on there (you can switch off its own movies and shows)."));
    out.push(h("div", { class: "row" }, h("label", {}, "Label"), colInput(M, "label", { list: "missingLabels", placeholder: "Not in library" }), labels));
    out.push(h("div", { class: "row" }, h("label", {}, "At most"), ...num("max_placeholders", 100, "placeholders")));
    out.push(h("p", { class: "helptext" }, "They sit in the collection with the titles you have, and go when the real title arrives or leaves the list. Overlays can show the label with the “Why it's a placeholder” value (the Not in library overlay does)."
      + (st.placeholders ? ` ${st.placeholders.length} at the last sync.` : "")));
  }
  out.push(h("div", { class: "tick-row" }, tick(M, "grab", "Add them to Radarr and Sonarr")));
  if (M.grab) {
    const need = [wantsMovies && !radarr ? "Radarr" : null, wantsShows && !sonarr ? "Sonarr" : null].filter(Boolean);
    if (need.length) out.push(h("p", { class: "warn" }, `${need.join(" and ")} ${need.length > 1 ? "aren't" : "isn't"} set up in Settings, so ${need.length > 1 ? "nothing is" : need[0] === "Radarr" ? "movies aren't" : "shows aren't"} added.`));
    out.push(h("div", { class: "tick-row sub" }, tick(M, "search", "Search for them straight away")));
    out.push(h("div", { class: "row" }, h("label", {}, "At most"), ...num("max_per_run", 50, "added each run")));
    if (wantsMovies && radarr) out.push(arrPickers(M, "radarr", "Radarr"));
    if (wantsShows && sonarr) out.push(arrPickers(M, "sonarr", "Sonarr"));
    const n = Object.keys(st.grabbed || {}).length;
    out.push(h("p", { class: "helptext" }, "Only titles Radarr or Sonarr don't have already. Each is added once." + (n ? ` ${n} added so far.` : "")
      + (M.placeholders && M.search ? " Titles already out on digital (or aired, for shows) that get added here skip the placeholder, since they should download soon. If one still isn't on Silo 6 hours later, it gets one. Titles not out yet get one straight away." : "")));
  }
  return sec("Missing titles", ...out);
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
  const out = [h("div", { class: "row" }, h("label", {}, "Show it"), colSeg(col, "mode", [["always", "Always"], ["dates", "Between dates"], ["weekdays", "On certain days"]], "window"))];
  if (W_.mode === "dates") {
    W_.ranges ||= [];
    if (!W_.ranges.length) W_.ranges.push({ start: "01-12", end: "31-12" });
    W_.ranges.forEach((r, i) => out.push(h("div", { class: "row" }, h("label", {}, i ? "or" : "From"), dayMonth(r, "start"), h("span", { class: "why" }, "to"), dayMonth(r, "end"),
      W_.ranges.length > 1 ? h("button", { class: "tool", onclick: () => { W_.ranges.splice(i, 1); markDirty(); drawCollections(); } }, "Remove") : null)));
    out.push(h("button", { class: "btn ghost", style: "margin-top:8px", onclick: () => { W_.ranges.push({ start: "01-01", end: "07-01" }); markDirty(); drawCollections(); } }, "Add dates"));
    out.push(h("p", { class: "helptext" }, "Every year. A range can run over New Year (20 Dec to 2 Jan)."));
  }
  if (W_.mode === "weekdays") {
    const set = new Set(W_.days || []);
    out.push(h("div", { class: "lib-checks" }, DAY_NAMES.map((n, i) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: set.has(i), onchange: (e) => {
      if (e.target.checked) set.add(i); else set.delete(i); W_.days = [...set].sort(); markDirty(); drawColRail(); } }), n))));
  }
  if (W_.mode !== "always") out.push(h("p", { class: "helptext" }, "Outside these times the collection is hidden and its rows are switched off. Days follow the time zone in Settings."));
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
function posterGrid(items, col = null) {
  return h("div", { class: "col-grid" }, items.slice(0, 300).map((r) => h("figure", { title: `${r.title} (${r.year || "?"})` + (r.placeholder ? " · placeholder" : "") },
    col ? blockBtn(col, r) : null,
    r.placeholder ? h("div", { class: "ph-card" }, h("b", {}, r.title || "?"), r.year ? h("span", {}, String(r.year)) : null,
      h("i", {}, (curCol()?.missing?.label) || "Not in library"))
      : h("img", { loading: "lazy", src: `/api/poster/${encodeURIComponent(r.content_id)}?w=150`, alt: "" }),
    h("figcaption", {}, h("span", {}, r.title)))));
}
let listPrevT = null;
function drawListPreview(col, box, refresh = false) {
  const key = JSON.stringify([col.id, col.list, col.applies, col.libraries, col.limit, col.name, col.languages, col.languages_mode, col.sort, col.missing?.placeholders, col.genres, (C.block || []).length]);
  const paint = (res) => {
    if (curCol() !== col) return;
    box.innerHTML = "";
    const again = h("button", { class: "btn ghost", onclick: () => drawListPreview(col, box, true) }, "Read the list again");
    if (res.error && !res.items) {
      box.append(h("div", { class: "panel-head" }, "Today"), h("div", { class: "col-note" }, h("p", { class: "warn" }, `Couldn't read the list: ${res.error}`), again));
      return;
    }
    const when = res.read ? new Date(res.read * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
    box.append(h("div", { class: "panel-head" }, res.whole ? `Today · ${res.count + (res.placeholders || 0)} titles · ${res.placeholders || 0} placeholders`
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
}
async function openCollections() {
  drawCollections();
  loadSiloLibraries();
  drawColNewMenu();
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
  $("#newColBtn").onclick = (e) => { e.stopPropagation(); $$(".menu").forEach((x) => x !== $("#newColMenu") && x.classList.remove("open")); $("#newColMenu").classList.toggle("open"); };
  $$("#view-collections .rail-tools button[data-col]").forEach((b) => (b.onclick = () => colAction(b.dataset.col)));
  $("#colSyncBtn").onclick = () => syncCollections(false);
  $("#colDryBtn").onclick = () => syncCollections(true);
  $$("#colTabs button").forEach((b) => (b.onclick = () => { setColTab(b.dataset.tab); syncUrl(true); }));
}
