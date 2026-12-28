/* Read aloud: the «خواندن» button above the output and its small player. The voice is Hezardastan's, run in a Web
   Worker (tts-worker.js) by Pyodide, so the text is never sent anywhere. Pieces are played as soon as they are made. */

const TTS_SPEED_KEY = "pf_tts_speed";
const TTS_RATE = 24000;
const TTS_SOURCES = "https://alifazl3.github.io/hezardastan/how.html#sources";
const tts = { worker: null, ready: false, id: 0, context: null, next: 0, sources: [], pieces: [], count: 0, played: 0, made: 0, state: "idle", text: "", speed: 1 };
try { const s = Number(localStorage.getItem(TTS_SPEED_KEY)); if (s >= 0.5 && s <= 2) tts.speed = s; } catch (_) { /* Optional. */ }

const ttsEl = id => document.getElementById(id);
const ttsFa = n => Number(n).toLocaleString("fa-IR");

const TTS_ICONS = {
  play: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.4-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5Z"/></svg>',
  pause: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>',
  stop: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="1.5"/></svg>',
  download: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg>',
};

/**
 * The words to read: the selection inside the output if there is one, else the whole output without code, formulas,
 * diagrams, HTML pages and buttons, block by block so that headings end their sentence.
 */
function ttsText() {
  const preview = ttsEl("preview");
  const selection = window.getSelection();
  if (selection && !selection.isCollapsed && preview.contains(selection.anchorNode) && selection.toString().trim()) return selection.toString();
  const clone = preview.cloneNode(true);
  clone.querySelectorAll("pre, code, .code-copy, .lang, .json-bar, .jsonview, .mermaid-block, .html-view, .katex, .katex-display, button, .empty, svg, style, script").forEach(el => el.remove());
  const blocks = [];
  clone.querySelectorAll("h1, h2, h3, h4, h5, h6, .md-h, .title, p, li, blockquote, tr, .paragraph").forEach(el => {
    if (el.querySelector("p, li, .paragraph, tr, .md-h")) return;     // only innermost blocks
    // A table row is one sentence, its cells separated by commas.
    const text = (el.tagName === "TR" ? [...el.children].map(cell => cell.textContent.trim()).filter(Boolean).join("، ") : el.textContent).replace(/\s+/g, " ").trim();
    if (text) blocks.push(/[.!?؟…:؛،]$/.test(text) ? text : `${text}.`);
  });
  return blocks.length ? blocks.join("\n") : clone.textContent.replace(/\s+/g, " ").trim();
}

function ttsWorker() {
  if (tts.worker) return tts.worker;
  tts.worker = new Worker("/tts-worker.js");
  tts.worker.onmessage = event => ttsMessage(event.data);
  tts.worker.onerror = () => ttsFail("موتور صدا باز نشد.");
  return tts.worker;
}

function ttsMessage(m) {
  if (m.type === "progress") {
    const share = m.total ? m.loaded / m.total : 0;
    if (m.stage === "model") ttsStatus("آماده کردن صدا…", 1);
    else ttsStatus(`دریافت صدا ${ttsFa(Math.round(share * 100))}٪ · فقط بار اول، حدود ${ttsFa(Math.round(m.total / 1e6))} مگابایت`, share);
  } else if (m.type === "ready") {
    tts.ready = true;
  } else if (m.id !== tts.id) {
    return;                                                     // a reading that was stopped
  } else if (m.type === "plan") {
    tts.count = m.count;
    if (!m.count) ttsFail("در این متن واژهٔ خواندنی فارسی نیست.");
  } else if (m.type === "piece") {
    ttsQueue(m);
  } else if (m.type === "done") {
    tts.finished = true;
    ttsEl("ttsDownload").hidden = !tts.pieces.length;
    ttsCheckEnd();
  } else if (m.type === "error") {
    ttsFail(/in this text has no Persian|NothingToPronounce/.test(m.message) ? "در این متن واژهٔ خواندنی فارسی نیست." : "خواندن این متن نشد.");
  }
}

/** Plays a piece right after the one before it, with its pause. */
function ttsQueue(m) {
  tts.made = m.index + 1;
  if (!m.samples.length) { ttsCheckEnd(); return; }
  tts.pieces.push({ samples: m.samples, before: m.before });
  const context = tts.context;
  const buffer = context.createBuffer(1, m.samples.length, TTS_RATE);
  buffer.copyToChannel(m.samples, 0);
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.connect(context.destination);
  const at = Math.max(tts.next, context.currentTime + 0.05) + (tts.sources.length ? m.before : 0);
  source.start(at);
  tts.next = at + buffer.duration;
  tts.sources.push(source);
  source.onended = () => { tts.played++; ttsCheckEnd(); ttsShowReading(); };
  if (tts.state === "loading") ttsSetState("playing");
  ttsShowReading();
}

function ttsShowReading() {
  if (tts.state !== "playing" && tts.state !== "paused") return;
  const now = Math.min(tts.played + 1, Math.max(tts.count, 1));
  const label = tts.state === "paused" ? "مکث" : "در حال خواندن";
  ttsStatus(tts.count > 1 ? `${label} · تکهٔ ${ttsFa(now)} از ${ttsFa(tts.count)}` : label, tts.count ? tts.played / tts.count : 0);
}

function ttsCheckEnd() {
  if (tts.finished && tts.played >= tts.sources.length && tts.state === "playing") {
    ttsSetState("ended");
    ttsStatus("تمام شد", 1);
  }
}

function ttsStatus(text, share) {
  ttsEl("ttsStatus").textContent = text;
  if (share !== undefined) ttsEl("ttsProgress").style.setProperty("--tts-done", `${Math.round(Math.min(Math.max(share, 0), 1) * 1000) / 10}%`);
}

function ttsFail(text) {
  ttsSetState("ended");
  ttsStatus(text, 0);
}

function ttsSetState(state) {
  tts.state = state;
  ttsEl("readAloudBtn")?.setAttribute("aria-pressed", String(state === "playing" || state === "loading" || state === "paused"));
  const toggle = ttsEl("ttsToggle");
  if (!toggle) return;
  const playing = state === "playing" || state === "loading";
  toggle.innerHTML = playing ? TTS_ICONS.pause : TTS_ICONS.play;
  toggle.setAttribute("aria-label", playing ? "مکث" : state === "paused" ? "ادامه" : "خواندن از اول");
  toggle.title = toggle.getAttribute("aria-label");
  ttsEl("ttsPlayer").dataset.state = state;
}

function ttsBuildPlayer() {
  if (ttsEl("ttsPlayer")) return;
  const player = document.createElement("section");
  player.id = "ttsPlayer";
  player.className = "tts-player";
  player.setAttribute("aria-label", "خواندن متن");
  player.hidden = true;
  player.innerHTML = `
    <div class="tts-row">
      <button type="button" class="tts-btn tts-main" id="ttsToggle" aria-label="مکث">${TTS_ICONS.pause}</button>
      <button type="button" class="tts-btn" id="ttsStop" aria-label="توقف" title="توقف">${TTS_ICONS.stop}</button>
      <div class="tts-info">
        <span class="tts-status" id="ttsStatus" aria-live="polite"></span>
        <span class="tts-progress" id="ttsProgress" aria-hidden="true"><span></span></span>
      </div>
      <label class="tts-speed" title="سرعت خواندن"><span class="visually-hidden">سرعت</span>
        <select id="ttsSpeed">${[0.75, 1, 1.25, 1.5, 2].map(s => `<option value="${s}"${s === tts.speed ? " selected" : ""}>×${ttsFa(s)}</option>`).join("")}</select>
      </label>
      <button type="button" class="tts-btn" id="ttsDownload" aria-label="دانلود صدا (WAV)" title="دانلود صدا (WAV)" hidden>${TTS_ICONS.download}</button>
      <button type="button" class="tts-btn tts-close" id="ttsClose" aria-label="بستن" title="بستن">×</button>
    </div>
    <p class="tts-note">صدای ساختگی <a href="${TTS_SOURCES}" target="_blank" rel="noopener">هزاردستان</a>، ساخته‌شده روی همین دستگاه؛ متن به جایی فرستاده نمی‌شود. فقط برای کار شخصی و پژوهشی؛ آن را به نام هیچ آدم واقعی‌ای پخش نکنید.</p>`;
  document.body.append(player);
  ttsEl("ttsToggle").addEventListener("click", ttsToggle);
  ttsEl("ttsStop").addEventListener("click", () => { ttsStop(); ttsStatus("متوقف شد", 0); });
  ttsEl("ttsClose").addEventListener("click", ttsClose);
  ttsEl("ttsDownload").addEventListener("click", ttsDownload);
  ttsEl("ttsSpeed").addEventListener("change", event => {
    tts.speed = Number(event.target.value);
    try { localStorage.setItem(TTS_SPEED_KEY, String(tts.speed)); } catch (_) { /* Optional. */ }
    if (tts.state === "playing" || tts.state === "paused" || tts.state === "loading") ttsRead(tts.text);   // the new speed from the start
  });
}

/** Stops the sound and the worker's current reading; the downloaded voice stays loaded. */
function ttsStop() {
  tts.id++;
  tts.worker?.postMessage({ type: "stop" });
  for (const source of tts.sources) { source.onended = null; try { source.stop(); } catch (_) { /* Not started. */ } }
  tts.sources = [];
  if (tts.context && tts.context.state === "suspended") tts.context.resume();
  ttsSetState("ended");
}

function ttsClose() {
  ttsStop();
  ttsEl("ttsPlayer").hidden = true;
  ttsEl("readAloudBtn").focus();
}

function ttsToggle() {
  if (tts.state === "playing" || tts.state === "loading") {
    tts.context.suspend();
    ttsSetState("paused");
    ttsShowReading();
  } else if (tts.state === "paused") {
    tts.context.resume();
    ttsSetState("playing");
    ttsShowReading();
  } else {
    ttsRead(tts.text || ttsText());
  }
}

function ttsRead(text) {
  ttsStop();
  if (!text.trim()) return;
  ttsBuildPlayer();
  ttsEl("ttsPlayer").hidden = false;
  // Made inside the click, as browsers require; 24 kHz is the voice's own rate.
  if (!tts.context || tts.context.state === "closed") {
    const Context = window.AudioContext || window.webkitAudioContext;
    try { tts.context = new Context({ sampleRate: TTS_RATE }); } catch (_) { tts.context = new Context(); }
  }
  tts.context.resume();
  Object.assign(tts, { id: tts.id + 1, text, source: ttsEl("input")?.value, pieces: [], sources: [], count: 0, played: 0, made: 0, next: 0, finished: false });
  ttsEl("ttsDownload").hidden = true;
  ttsSetState("loading");
  ttsStatus(tts.ready ? "آماده کردن…" : "آماده کردن صدا…", 0);
  ttsWorker().postMessage({ type: "speak", id: tts.id, text, speed: tts.speed });
}

/** The «خواندن» button: starts, or pauses and resumes what is being read. */
function readAloud() {
  if (tts.state === "playing" || tts.state === "loading" || tts.state === "paused") {
    ttsEl("ttsPlayer").hidden = false;
    ttsToggle();
    return;
  }
  ttsRead(ttsText());
}

/** Everything read so far as one 16-bit WAV file, with its pauses. */
function ttsDownload() {
  const parts = tts.pieces;
  const gaps = parts.map((p, k) => (k ? Math.round(p.before * TTS_RATE) : 0));
  const length = parts.reduce((n, p, k) => n + p.samples.length + gaps[k], 0);
  const data = new DataView(new ArrayBuffer(44 + length * 2));
  const text = (at, s) => { for (let i = 0; i < s.length; i++) data.setUint8(at + i, s.charCodeAt(i)); };
  text(0, "RIFF"); data.setUint32(4, 36 + length * 2, true); text(8, "WAVE"); text(12, "fmt ");
  data.setUint32(16, 16, true); data.setUint16(20, 1, true); data.setUint16(22, 1, true); data.setUint32(24, TTS_RATE, true);
  data.setUint32(28, TTS_RATE * 2, true); data.setUint16(32, 2, true); data.setUint16(34, 16, true); text(36, "data"); data.setUint32(40, length * 2, true);
  let at = 44;
  parts.forEach((p, k) => {
    at += gaps[k] * 2;
    for (const v of p.samples) { data.setInt16(at, Math.max(-1, Math.min(1, v)) * 32767, true); at += 2; }
  });
  const url = URL.createObjectURL(new Blob([data], { type: "audio/wav" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = "persian-formatter-voice.wav";
  document.body.append(a);
  a.click();
  setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 1500);
}

/** Called by render(): a new text (another tab, an edit) ends the reading of the old one. */
function ttsOutputChanged() {
  const now = ttsEl("input")?.value;
  if (now === tts.source) return;
  tts.source = now;
  tts.text = "";
  if (tts.state !== "idle" && tts.state !== "ended") { ttsStop(); ttsStatus("متن عوض شد؛ دوباره بزنید.", 0); }
}
