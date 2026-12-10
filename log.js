/* Log reader tab. Paste what an app printed (usually one JSON object per
   line, with no wrapping array and no commas between them) and read it as a
   table or as pretty, coloured JSON. The same key always gets the same
   colour, so a field is easy to spot across lines. */

// --- parsing (no DOM; exercised by server/test/log.test.ts) ---

/** The index of the brace that closes the one at `start`, or -1. Strings are skipped. */
function logMatchBrace(text, start) {
  let depth = 0;
  let inString = false;
  for (let i = start; i < text.length; i++) {
    const ch = text[i];
    if (inString) {
      if (ch === "\\") i++;
      else if (ch === '"') inString = false;
    } else if (ch === '"') inString = true;
    else if (ch === "{" || ch === "[") depth++;
    else if (ch === "}" || ch === "]") {
      depth--;
      if (depth === 0) return ch === "}" ? i : -1;
      if (depth < 0) return -1;
    }
  }
  return -1;
}

const LOG_LEVEL_KEYS = ["level", "lvl", "severity", "loglevel", "log.level", "levelname"];
const LOG_TIME_KEYS = ["time", "timestamp", "ts", "@timestamp", "datetime", "date", "t"];
const LOG_MESSAGE_KEYS = ["message", "msg", "@message", "event"];

function logPick(data, keys) {
  if (!data) return undefined;
  for (const key of keys) {
    for (const name of Object.keys(data)) if (name.toLowerCase() === key && data[name] !== null && typeof data[name] !== "object") return data[name];
  }
  return undefined;
}

/** error | warn | info | debug | trace | other, from a level name or number (pino/bunyan numbers too). */
function logNormalizeLevel(value) {
  if (value === undefined || value === null || value === "") return "";
  if (typeof value === "number") return value >= 50 ? "error" : value >= 40 ? "warn" : value >= 30 ? "info" : value >= 20 ? "debug" : "trace";
  const name = String(value).toLowerCase();
  if (/^(err|error|fatal|panic|crit|critical|alert|emerg|emergency|severe|dpanic|e|f)$/.test(name)) return "error";
  if (/^(warn|warning|w)$/.test(name)) return "warn";
  if (/^(info|information|notice|i|n)$/.test(name)) return "info";
  if (/^(debug|dbg|d|fine)$/.test(name)) return "debug";
  if (/^(trace|verbose|v|finer|finest)$/.test(name)) return "trace";
  return name.slice(0, 12);
}

function logEntry(data, raw, prefix) {
  const plain = data === null;
  const levelValue = plain ? (raw.match(/\b(FATAL|PANIC|ERROR|ERR|WARN(?:ING)?|INFO|DEBUG|TRACE)\b/i) || [])[1] : logPick(data, LOG_LEVEL_KEYS);
  return {
    data,
    raw,
    prefix,
    level: logNormalizeLevel(levelValue),
    time: plain ? "" : String(logPick(data, LOG_TIME_KEYS) ?? ""),
    message: plain ? raw : String(logPick(data, LOG_MESSAGE_KEYS) ?? ""),
  };
}

/**
 * Splits pasted log text into entries. Handles one JSON object per line,
 * objects spread over several lines or glued together, a JSON array of
 * objects, text before the JSON on a line (kubectl/docker prefixes, kept as
 * `prefix`) and plain text lines (entries with `data: null`).
 */
function parseLogText(text) {
  const source = String(text || "").replace(/^﻿/, "").replace(/\r\n?/g, "\n");
  const trimmed = source.trim();
  if (!trimmed) return [];
  if (trimmed[0] === "[") {
    try {
      const list = JSON.parse(trimmed);
      if (Array.isArray(list) && list.length && list.every(item => item && typeof item === "object" && !Array.isArray(item))) {
        return list.map(item => logEntry(item, JSON.stringify(item), ""));
      }
    } catch (_) { /* Not one array: read it piece by piece. */ }
  }
  const entries = [];
  let lineStart = 0;
  const flushText = end => {
    const rest = source.slice(lineStart, end).trim();
    // Leftover separators between objects ("," "[" "]") are not log lines.
    if (rest && !/^[\s,\[\]]*$/.test(rest)) entries.push(logEntry(null, rest, ""));
  };
  for (let i = 0; i < source.length; i++) {
    const ch = source[i];
    if (ch === "{") {
      const end = logMatchBrace(source, i);
      if (end > 0) {
        const raw = source.slice(i, end + 1);
        let data;
        try { data = JSON.parse(raw); } catch (_) { data = undefined; }
        if (data && typeof data === "object") {
          entries.push(logEntry(data, raw, source.slice(lineStart, i).trim()));
          i = end;
          lineStart = end + 1;
          continue;
        }
      }
    }
    if (ch === "\n") {
      flushText(i);
      lineStart = i + 1;
    }
  }
  flushText(source.length);
  return entries;
}

/** A value inside an object by a dotted path ("http.status"), or by the whole name if it contains dots. */
function logGet(data, path) {
  if (!data) return undefined;
  if (Object.prototype.hasOwnProperty.call(data, path)) return data[path];
  let value = data;
  for (const part of path.split(".")) {
    if (value === null || typeof value !== "object" || !Object.prototype.hasOwnProperty.call(value, part)) return undefined;
    value = value[part];
  }
  return value;
}

const logText = value => (value === undefined ? "" : value === null ? "null" : typeof value === "object" ? JSON.stringify(value) : String(value));

/**
 * Search: words match anywhere (all must match); `key:part` matches part of a
 * field, `key=value` the whole field, `key!=value`, `key>n`, `key>=n`,
 * `key<n`, `key<=n` compare; a leading `-` excludes. Quotes keep spaces.
 */
function parseLogQuery(query) {
  const tokens = String(query || "").match(/-?[^\s"]*"[^"]*"?|\S+/g) || [];
  return tokens.map(token => {
    const negate = token.length > 1 && token[0] === "-";
    const body = negate ? token.slice(1) : token;
    const field = body.match(/^([\w@$][\w.@$-]*?)(!=|>=|<=|=|:|>|<)(.*)$/);
    const unquote = value => value.replace(/^"|"$/g, "");
    if (field && field[3] !== "") return { negate, key: field[1], op: field[2], value: unquote(field[3]) };
    return { negate, text: unquote(body).toLowerCase() };
  }).filter(term => term.text !== "" || term.key);
}

function logTermMatches(entry, term) {
  if (term.text !== undefined) return `${entry.prefix} ${entry.raw}`.toLowerCase().includes(term.text);
  const actual = logGet(entry.data, term.key);
  if (actual === undefined) return term.op === "!=";
  const text = logText(actual).toLowerCase();
  const wanted = term.value.toLowerCase();
  switch (term.op) {
    case ":": return text.includes(wanted);
    case "=": return text === wanted;
    case "!=": return text !== wanted;
    default: {
      const a = Number(actual);
      const b = Number(term.value);
      if (Number.isNaN(a) || Number.isNaN(b)) return false;
      return term.op === ">" ? a > b : term.op === ">=" ? a >= b : term.op === "<" ? a < b : a <= b;
    }
  }
}

function logMatches(entry, terms) {
  return terms.every(term => logTermMatches(entry, term) !== term.negate);
}

/** Table columns: time and level first, then keys in the order they first appear; keys with one value everywhere go last. */
function logColumns(entries) {
  const seen = new Map();
  for (const entry of entries) {
    if (!entry.data) continue;
    for (const key of Object.keys(entry.data)) {
      const value = logText(entry.data[key]);
      const info = seen.get(key);
      if (!info) seen.set(key, { order: seen.size, first: value, same: true, count: 1 });
      else { info.count++; if (info.same && info.first !== value) info.same = false; }
    }
  }
  const objects = entries.filter(entry => entry.data).length;
  const rank = key => {
    const lower = key.toLowerCase();
    if (LOG_TIME_KEYS.includes(lower)) return 0;
    if (LOG_LEVEL_KEYS.includes(lower)) return 1;
    const info = seen.get(key);
    return objects > 1 && info.same && info.count === objects ? 3 : 2;
  };
  return [...seen.keys()].sort((a, b) => rank(a) - rank(b) || seen.get(a).order - seen.get(b).order);
}

/**
 * A hue per key name. Keys are numbered in the order they are first seen and
 * spread around the colour wheel by the golden angle, so neighbouring keys
 * never look alike and a key keeps its colour everywhere on the page.
 */
const logHues = new Map();
function logKeyHue(key) {
  if (!logHues.has(key)) logHues.set(key, Math.round((200 + logHues.size * 137.508) % 360));
  return logHues.get(key);
}

// --- view ---

const LOG_MODE_KEY = "pf_log_mode";
const LOG_PAGE = 300;
const logState = { content: null, entries: [], columns: [], query: "", terms: [], hidden: new Set(), limit: LOG_PAGE, open: new Set(), editing: false, mode: "table" };
try { if (localStorage.getItem(LOG_MODE_KEY) === "json") logState.mode = "json"; } catch (_) { /* Optional. */ }

const logEl = id => document.getElementById(id);
const logFa = n => Number(n).toLocaleString("fa-IR");
const logEscape = value => String(value).replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);

/** Escapes text and marks the words being searched for. */
function logMark(value) {
  const text = String(value);
  const words = logState.terms.filter(term => term.text && !term.negate).map(term => term.text);
  for (const term of logState.terms) if (term.key && !term.negate && (term.op === ":" || term.op === "=")) words.push(term.value.toLowerCase());
  if (!words.length) return logEscape(text);
  const lower = text.toLowerCase();
  let out = "";
  let at = 0;
  while (at < text.length) {
    let best = -1;
    let length = 0;
    for (const word of words) {
      const found = lower.indexOf(word, at);
      if (found >= 0 && (best < 0 || found < best || (found === best && word.length > length))) { best = found; length = word.length; }
    }
    if (best < 0 || !length) break;
    out += `${logEscape(text.slice(at, best))}<mark>${logEscape(text.slice(best, best + length))}</mark>`;
    at = best + length;
  }
  return out + logEscape(text.slice(at));
}

const logKey = (key, quoted = false) => `<span class="log-key" style="--kh:${logKeyHue(key)}">${quoted ? `"${logMark(JSON.stringify(key).slice(1, -1))}"` : logMark(key)}</span>`;

/** Pretty JSON as HTML: coloured keys, typed values, two-space indent. */
function logJsonHtml(value, indent = "") {
  if (value === null) return '<span class="log-null">null</span>';
  if (typeof value === "string") return `<span class="log-str">"${logMark(JSON.stringify(value).slice(1, -1))}"</span>`;
  if (typeof value === "number") return `<span class="log-num">${logMark(String(value))}</span>`;
  if (typeof value === "boolean") return `<span class="log-bool">${value}</span>`;
  const inner = `${indent}  `;
  if (Array.isArray(value)) {
    if (!value.length) return '<span class="log-punct">[]</span>';
    return `<span class="log-punct">[</span>\n${value.map(item => inner + logJsonHtml(item, inner)).join('<span class="log-punct">,</span>\n')}\n${indent}<span class="log-punct">]</span>`;
  }
  const keys = Object.keys(value);
  if (!keys.length) return '<span class="log-punct">{}</span>';
  return `<span class="log-punct">{</span>\n${keys.map(key => `${inner}${logKey(key, true)}<span class="log-punct">: </span>${logJsonHtml(value[key], inner)}`).join('<span class="log-punct">,</span>\n')}\n${indent}<span class="log-punct">}</span>`;
}

const LOG_LEVEL_NAMES = { error: "خطا", warn: "هشدار", info: "اطلاعات", debug: "دیباگ", trace: "ردیابی", "": "بدون سطح" };
const logLevelBadge = level => (level ? `<span class="log-level lv-${logEscape(level)}">${logEscape(level)}</span>` : "");

/** Status codes and latencies get a warning colour when they look bad. */
function logCellClass(key, value) {
  const type = value === null ? "log-null" : typeof value === "number" ? "log-num" : typeof value === "boolean" ? "log-bool" : typeof value === "object" ? "log-obj" : "log-str";
  const lower = key.toLowerCase();
  if (/status|code/.test(lower) && Number.isInteger(Number(value)) && Number(value) >= 100 && Number(value) < 600) {
    return `${type} ${Number(value) >= 500 ? "log-bad" : Number(value) >= 400 ? "log-warn" : "log-good"}`;
  }
  if (LOG_LEVEL_KEYS.includes(lower)) return "log-level-cell";
  return type;
}

function buildLogView() {
  const view = logEl("logView");
  if (view.dataset.built) return;
  view.dataset.built = "1";
  view.innerHTML = `
    <div class="log-head">
      <div class="log-title">
        <span class="log-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6h16M4 12h10M4 18h13"/><circle cx="19" cy="17" r="2.5"/></svg></span>
        <h2 id="logTitle">خواندن لاگ</h2>
        <span class="log-summary" id="logSummary" aria-live="polite"></span>
      </div>
      <div class="log-actions">
        <button type="button" class="log-btn" id="logPasteBtn" title="چسباندن لاگ از کلیپ‌بورد (جای متن فعلی)"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/></svg><span>چسباندن</span></button>
        <button type="button" class="log-btn" id="logEditBtn" aria-expanded="false" aria-controls="logInput"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg><span>متن لاگ</span></button>
        <button type="button" class="log-btn" id="logClearBtn" title="پاک کردن لاگ"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg><span>پاک کردن</span></button>
      </div>
    </div>
    <textarea id="logInput" class="log-input" dir="ltr" spellcheck="false" autocomplete="off" aria-label="متن لاگ" placeholder="لاگ را اینجا بچسبان؛ هر خط یک JSON، یا یک آرایهٔ JSON، یا متن ساده…"></textarea>
    <div class="log-bar" id="logBar">
      <label class="log-search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg><input id="logSearch" type="search" dir="ltr" autocomplete="off" spellcheck="false" aria-label="جستجو در لاگ" aria-describedby="logSearchHint" placeholder="status>=500   level:error   -healthz" /><kbd class="kbd">/</kbd></label>
      <div class="log-modes" role="group" aria-label="نمایش">
        <button type="button" data-mode="table" aria-pressed="true">جدول</button>
        <button type="button" data-mode="json" aria-pressed="false">JSON</button>
      </div>
    </div>
    <p class="log-hint" id="logSearchHint">نمونه: <code>trace_id</code> یا هر کلمه · <code>status&gt;=500</code> · <code>level:error</code> · <code>path=/api/healthz</code> · <code>-healthz</code> برای حذف · با زدن روی هر خانهٔ جدول، فیلترش اضافه یا برداشته می‌شود.</p>
    <div class="log-levels" id="logLevels" role="group" aria-label="سطح لاگ"></div>
    <div class="log-out" id="logOut"></div>`;

  const inputEl = logEl("logInput");
  inputEl.addEventListener("input", () => logSetContent(inputEl.value, false));
  // A paste into an empty box is the usual start: show the result right away.
  inputEl.addEventListener("paste", () => setTimeout(() => { if (logState.entries.length) logSetEditing(false); }, 0));
  logEl("logEditBtn").addEventListener("click", () => logSetEditing(!logState.editing));
  logEl("logClearBtn").addEventListener("click", () => { logSetContent("", true); logSetEditing(true); });
  logEl("logPasteBtn").addEventListener("click", logPasteFromClipboard);
  let searchTimer;
  logEl("logSearch").addEventListener("input", event => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { logState.query = event.target.value; logState.terms = parseLogQuery(logState.query); logState.limit = LOG_PAGE; renderLogOutput(); }, 120);
  });
  logEl("logSearch").addEventListener("keydown", event => {
    if (event.key === "Escape" && event.target.value) { event.preventDefault(); event.stopPropagation(); logSetQuery(""); }
  });
  view.querySelector(".log-modes").addEventListener("click", event => {
    const mode = event.target.closest("[data-mode]")?.dataset.mode;
    if (!mode || mode === logState.mode) return;
    logState.mode = mode;
    try { localStorage.setItem(LOG_MODE_KEY, mode); } catch (_) { /* Optional. */ }
    renderLogOutput();
  });
  logEl("logLevels").addEventListener("click", event => {
    const button = event.target.closest("[data-level]");
    if (!button) return;
    const level = button.dataset.level;
    if (logState.hidden.has(level)) logState.hidden.delete(level); else logState.hidden.add(level);
    logState.limit = LOG_PAGE;
    renderLogOutput();
  });
  logEl("logOut").addEventListener("click", logOutputClick);
}

/** Keeps the tab's text and the parsed entries in step. */
function logSetContent(text, updateBox) {
  const tab = typeof activeTab === "function" ? activeTab() : null;
  if (tab && tab.kind === "log" && tab.content !== text) {
    tab.content = text;
    if (typeof persistWorkspace === "function") persistWorkspace();
  }
  if (updateBox) logEl("logInput").value = text;
  if (text === logState.content) return;
  logState.content = text;
  logState.entries = parseLogText(text);
  logState.columns = logColumns(logState.entries);
  logState.columns.forEach(logKeyHue);
  logState.open.clear();
  logState.hidden.clear();
  logState.limit = LOG_PAGE;
  renderLogOutput();
}

function logSetEditing(editing) {
  logState.editing = editing || !logState.entries.length;
  const view = logEl("logView");
  view.classList.toggle("log-editing", logState.editing);
  view.classList.toggle("log-empty", !logState.entries.length);
  logEl("logEditBtn").setAttribute("aria-expanded", String(logState.editing));
  logEl("logEditBtn").querySelector("span").textContent = logState.editing && logState.entries.length ? "بستن متن لاگ" : "متن لاگ";
  if (logState.editing) logEl("logInput").focus({ preventScroll: true });
}

async function logPasteFromClipboard() {
  try {
    const text = await navigator.clipboard.readText();
    if (!text.trim()) return;
    logSetContent(text, true);
    logSetEditing(false);
  } catch (_) {
    logSetEditing(true);
    logEl("logSummary").textContent = "دسترسی به کلیپ‌بورد نشد؛ با Ctrl/⌘+V در کادر بچسبان.";
  }
}

function logSetQuery(query) {
  logState.query = query;
  logState.terms = parseLogQuery(query);
  logState.limit = LOG_PAGE;
  logEl("logSearch").value = query;
  renderLogOutput();
}

/** Adds `key=value` to the search (or removes it when it is already there). */
function logToggleFilter(key, value) {
  const text = logText(value);
  const needsQuotes = /[\s"]/.test(text) || text === "";
  const token = `${key}=${needsQuotes ? `"${text.replace(/"/g, "")}"` : text}`;
  const parts = (logState.query.match(/-?[^\s"]*"[^"]*"?|\S+/g) || []);
  const at = parts.indexOf(token);
  if (at >= 0) parts.splice(at, 1); else parts.push(token);
  logSetQuery(parts.join(" "));
}

function logOutputClick(event) {
  const more = event.target.closest(".log-more");
  if (more) { logState.limit += LOG_PAGE; renderLogOutput(); return; }
  const copy = event.target.closest(".log-copy");
  if (copy) { logCopyEntry(copy); return; }
  const toggle = event.target.closest(".log-toggle");
  if (toggle) {
    const index = Number(toggle.dataset.index);
    if (logState.open.has(index)) logState.open.delete(index); else logState.open.add(index);
    renderLogOutput();
    return;
  }
  const cell = event.target.closest("td[data-key]");
  if (cell && !window.getSelection()?.toString()) {
    const entry = logState.entries[Number(cell.parentElement.dataset.index)];
    logToggleFilter(cell.dataset.key, logGet(entry.data, cell.dataset.key));
  }
}

async function logCopyEntry(button) {
  const entry = logState.entries[Number(button.dataset.index)];
  const text = entry.data ? JSON.stringify(entry.data, null, 2) : entry.raw;
  try {
    await navigator.clipboard.writeText(text);
    button.classList.add("copied");
    button.textContent = "کپی شد";
    setTimeout(() => { button.classList.remove("copied"); button.textContent = "کپی"; }, 1200);
  } catch (_) { /* Clipboard unavailable. */ }
}

function renderLogLevels() {
  const counts = new Map();
  for (const entry of logState.entries) counts.set(entry.level, (counts.get(entry.level) || 0) + 1);
  const box = logEl("logLevels");
  const order = ["error", "warn", "info", "debug", "trace"];
  const levels = [...counts.keys()].sort((a, b) => (order.indexOf(a) + 1 || 9) - (order.indexOf(b) + 1 || 9) || a.localeCompare(b));
  box.hidden = levels.length < 2;
  box.innerHTML = levels.map(level => {
    const shown = !logState.hidden.has(level);
    const name = LOG_LEVEL_NAMES[level] ?? level;
    return `<button type="button" class="log-chip lv-${logEscape(level || "none")}" data-level="${logEscape(level)}" aria-pressed="${shown}" title="${shown ? "پنهان کردن" : "نمایش"} ${logEscape(name)}"><span class="log-chip-dot" aria-hidden="true"></span>${logEscape(name)} <span class="log-chip-count">${logFa(counts.get(level))}</span></button>`;
  }).join("");
}

function renderLogTable(list) {
  const columns = logState.columns;
  const hasPrefix = list.some(entry => entry.prefix);
  const head = `<tr><th class="log-th-index" scope="col">#</th><th class="log-th-toggle" scope="col"><span class="visually-hidden">باز کردن</span></th>${hasPrefix ? '<th scope="col" class="log-th-prefix">prefix</th>' : ""}${columns.map(key => `<th scope="col">${logKey(key)}</th>`).join("")}${columns.length ? "" : '<th scope="col">text</th>'}</tr>`;
  const span = columns.length + (hasPrefix ? 1 : 0) + 2 + (columns.length ? 0 : 1);
  const rows = list.map(({ entry, index }) => {
    const open = logState.open.has(index);
    let cells;
    if (entry.data) {
      cells = columns.map(key => {
        if (!Object.prototype.hasOwnProperty.call(entry.data, key)) return '<td class="log-missing"></td>';
        const value = entry.data[key];
        const text = logText(value);
        const cls = logCellClass(key, value);
        const inner = cls === "log-level-cell" ? logLevelBadge(logNormalizeLevel(value)) || logMark(text) : logMark(text);
        return `<td data-key="${logEscape(key)}" class="${cls}" title="${logEscape(text.length > 300 ? `${text.slice(0, 300)}…` : text)}">${inner}</td>`;
      }).join("");
      if (!columns.length) cells = `<td>${logMark(entry.raw)}</td>`;
    } else {
      cells = `<td class="log-plain" colspan="${Math.max(columns.length, 1)}">${logMark(entry.raw)}</td>`;
    }
    const prefix = hasPrefix ? `<td class="log-prefix">${logMark(entry.prefix)}</td>` : "";
    const row = `<tr class="log-row lv-${logEscape(entry.level || "none")}${open ? " open" : ""}" data-index="${index}"><td class="log-index">${index + 1}</td><td class="log-toggle-cell"><button type="button" class="log-toggle" data-index="${index}" aria-expanded="${open}" aria-label="جزئیات خط ${index + 1}">${open ? "▾" : "▸"}</button></td>${prefix}${cells}</tr>`;
    if (!open) return row;
    const detail = entry.data ? logJsonHtml(entry.data) : logMark(entry.raw);
    return `${row}<tr class="log-detail-row"><td colspan="${span}"><div class="log-detail"><button type="button" class="log-copy" data-index="${index}">کپی</button><pre dir="ltr">${detail}</pre></div></td></tr>`;
  }).join("");
  return `<div class="log-table-wrap" dir="ltr"><table class="log-table" dir="ltr"><thead>${head}</thead><tbody>${rows}</tbody></table></div>`;
}

function renderLogCards(list) {
  return `<div class="log-cards" dir="ltr">${list.map(({ entry, index }) => {
    const head = `<div class="log-card-head"><span class="log-index">#${index + 1}</span>${logLevelBadge(entry.level)}${entry.time ? `<span class="log-card-time">${logMark(entry.time)}</span>` : ""}${entry.data && entry.message ? `<span class="log-card-msg">${logMark(entry.message)}</span>` : ""}<button type="button" class="log-copy" data-index="${index}">کپی</button></div>`;
    const prefix = entry.prefix ? `<div class="log-card-prefix">${logMark(entry.prefix)}</div>` : "";
    const body = entry.data ? logJsonHtml(entry.data) : logMark(entry.raw);
    return `<article class="log-card lv-${logEscape(entry.level || "none")}${entry.data ? "" : " log-card-plain"}">${head}${prefix}<pre>${body}</pre></article>`;
  }).join("")}</div>`;
}

function renderLogOutput() {
  const view = logEl("logView");
  if (!view?.dataset.built) return;
  const total = logState.entries.length;
  view.classList.toggle("log-empty", !total);
  for (const button of view.querySelectorAll(".log-modes [data-mode]")) button.setAttribute("aria-pressed", String(button.dataset.mode === logState.mode));
  renderLogLevels();
  const out = logEl("logOut");
  const summary = logEl("logSummary");
  if (!total) { out.innerHTML = ""; summary.textContent = ""; return; }
  const matches = [];
  logState.entries.forEach((entry, index) => {
    if (!logState.hidden.has(entry.level) && logMatches(entry, logState.terms)) matches.push({ entry, index });
  });
  const json = logState.entries.filter(entry => entry.data).length;
  const filtered = matches.length !== total;
  summary.textContent = `${filtered ? `${logFa(matches.length)} از ` : ""}${logFa(total)} خط${json && json !== total ? ` · ${logFa(json)} JSON` : ""}`;
  if (!matches.length) { out.innerHTML = '<p class="log-none">خطی با این جستجو پیدا نشد.</p>'; return; }
  const list = matches.slice(0, logState.limit);
  const rest = matches.length - list.length;
  out.innerHTML = (logState.mode === "json" ? renderLogCards(list) : renderLogTable(list))
    + (rest > 0 ? `<button type="button" class="log-btn log-more">نمایش ${logFa(Math.min(rest, LOG_PAGE))} خط دیگر (${logFa(rest)} مانده)</button>` : "");
}

/** Called by switchTab when the log tab is shown. */
function showLog() {
  buildLogView();
  const tab = typeof activeTab === "function" ? activeTab() : null;
  const text = tab && tab.kind === "log" ? tab.content : "";
  logSetContent(text, true);
  logSetEditing(!logState.entries.length);
  renderLogOutput();
}

// "/" and Ctrl/⌘+F jump to the search box while the log tab is open.
document.addEventListener("keydown", event => {
  if (!document.querySelector(".app")?.classList.contains("tab-log")) return;
  const field = document.activeElement;
  const typing = field && (field.tagName === "INPUT" || field.tagName === "TEXTAREA" || field.isContentEditable);
  const find = (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.code === "KeyF";
  const slash = !typing && !event.ctrlKey && !event.metaKey && !event.altKey && (event.key === "/" || event.code === "Slash" || event.code === "KeyF");
  if (!find && !slash) return;
  if (!logState.entries.length) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  logEl("logSearch").focus();
  logEl("logSearch").select();
}, true);
