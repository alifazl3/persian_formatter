/* Text from an image: the «عکس به متن» button, and images dropped, uploaded or pasted. Ketab OCR reads them in a Web
   Worker (ocr-worker.js), on this device; the image is never sent anywhere. The text opens in a new tab. */

const ocr = { worker: null, id: 0, ready: false, file: null, url: null };
const ocrEl = id => document.getElementById(id);
const ocrFa = n => Number(n).toLocaleString("fa-IR");

function ocrWorker() {
  if (ocr.worker) return ocr.worker;
  ocr.worker = new Worker("/ocr-worker.js");
  ocr.worker.onmessage = event => ocrMessage(event.data);
  ocr.worker.onerror = () => ocrFail("موتور خواندن عکس باز نشد.");
  return ocr.worker;
}

function ocrBuildDialog() {
  if (ocrEl("ocrDialog")) return;
  const dialog = document.createElement("dialog");
  dialog.id = "ocrDialog";
  dialog.className = "ocr-dialog";
  dialog.setAttribute("aria-labelledby", "ocrTitle");
  dialog.innerHTML = `
    <div class="ocr-head"><h2 id="ocrTitle">خواندن متن از عکس</h2><button type="button" class="ocr-close" id="ocrClose" aria-label="بستن">×</button></div>
    <div class="ocr-picture"><img id="ocrImage" alt="عکسی که خوانده می‌شود"></div>
    <p class="ocr-status" id="ocrStatus" aria-live="polite"></p>
    <span class="ocr-progress" id="ocrProgress" aria-hidden="true"><span></span></span>
    <p class="ocr-note">روی همین دستگاه خوانده می‌شود و عکس به جایی فرستاده نمی‌شود. برای متن چاپی فارسی و انگلیسی است و دست‌خط را خوب نمی‌خواند. خواننده: <a href="https://huggingface.co/iw4p/ketab-ocr" target="_blank" rel="noopener">Ketab OCR</a>.</p>
    <div class="ocr-actions"><button type="button" class="ocr-btn" id="ocrCancel">انصراف</button></div>`;
  document.body.append(dialog);
  const stop = () => { ocr.id++; dialog.close(); };
  ocrEl("ocrClose").addEventListener("click", stop);
  ocrEl("ocrCancel").addEventListener("click", stop);
  dialog.addEventListener("close", () => { ocr.id++; if (ocr.url) { URL.revokeObjectURL(ocr.url); ocr.url = null; } });
}

function ocrStatus(text, share, busy = true) {
  ocrEl("ocrStatus").textContent = text;
  const bar = ocrEl("ocrProgress");
  bar.classList.toggle("busy", busy && share === undefined);
  bar.style.setProperty("--ocr-done", `${Math.round(Math.min(Math.max(share ?? 0, 0), 1) * 1000) / 10}%`);
}

function ocrFail(text) {
  if (!ocrEl("ocrDialog")?.open) return;
  ocrStatus(text, 0, false);
  ocrEl("ocrCancel").textContent = "بستن";
}

function ocrMessage(m) {
  if (m.type === "ready") { ocr.ready = true; return; }
  if (m.id !== undefined && m.id !== ocr.id) return;                  // a reading that was cancelled
  if (m.type === "progress") {
    if (m.stage === "reading") ocrStatus("پیدا کردن و خواندن خط‌ها…");
    else if (m.stage === "model") ocrStatus("آماده کردن خواننده…");
    else if (m.total) ocrStatus(`دریافت خواننده ${ocrFa(Math.round((m.loaded / m.total) * 100))}٪ · فقط بار اول، حدود ${ocrFa(Math.round(m.total / 1e6) + 35)} مگابایت`, m.loaded / m.total);
  } else if (m.type === "result") {
    const dialog = ocrEl("ocrDialog");
    if (!m.text.trim()) { ocrFail("متنی در این عکس پیدا نشد."); return; }
    dialog.close();
    const name = ocr.file?.name ? ` «${ocr.file.name}»` : "";
    if (placeText(m.text)) {
      collapseInput();
      scrollToTop();
      libraryToast(`${ocrFa(m.lines.length)} خط از عکس${name} خوانده شد. متن را با عکس مقایسه و بازبینی کنید.`);
    }
  } else if (m.type === "error") {
    ocrFail(/cannot identify image|UnidentifiedImageError/.test(m.message) ? "این فایل را نمی‌شود به‌عنوان عکس باز کرد." : "خواندن این عکس نشد.");
  }
}

/** Reads the text in an image file (or Blob) and opens it in a new tab. */
async function ocrImageFile(file) {
  if (!file) return;
  if (file.size > 25 * 1024 * 1024) { libraryToast("عکس بزرگ‌تر از ۲۵ مگابایت است.", true); return; }
  ocrBuildDialog();
  const dialog = ocrEl("ocrDialog");
  ocr.file = file;
  if (ocr.url) URL.revokeObjectURL(ocr.url);
  ocr.url = URL.createObjectURL(file);
  ocrEl("ocrImage").src = ocr.url;
  ocrEl("ocrCancel").textContent = "انصراف";
  if (!dialog.open) dialog.showModal();
  ocr.id++;
  ocrStatus(ocr.ready ? "پیدا کردن و خواندن خط‌ها…" : "آماده کردن خواننده…");
  const image = await file.arrayBuffer();
  ocrWorker().postMessage({ type: "read", id: ocr.id, image }, [image]);
}

/** The «عکس به متن» button (key O): pick an image; on a phone the camera is offered too. */
function ocrPick() {
  let picker = ocrEl("ocrFileInput");
  if (!picker) {
    picker = document.createElement("input");
    picker.type = "file";
    picker.accept = "image/*";
    picker.id = "ocrFileInput";
    picker.hidden = true;
    picker.addEventListener("change", () => { ocrImageFile(picker.files[0]); picker.value = ""; });
    document.body.append(picker);
  }
  picker.click();
}

const ocrIsImage = file => file && /^image\//.test(file.type);

// An image pasted anywhere (Ctrl/⌘+V) is read rather than ignored.
document.addEventListener("paste", event => {
  const item = [...(event.clipboardData?.items || [])].find(i => i.kind === "file" && /^image\//.test(i.type));
  if (!item || (event.clipboardData.getData("text/plain") || "").trim()) return;   // text wins when both are there
  event.preventDefault();
  ocrImageFile(item.getAsFile());
}, true);
