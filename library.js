/* Library: saved documents, folders, folder sharing and the passkey account.
   Unsaved texts live only in the document tabs (workspace.js). */
const libraryEl = id => document.getElementById(id);
const library = { folders: [], documents: [], loaded: false, query: "", results: null };
const OPEN_FOLDERS_KEY = "pf_open_folders";
const openFolders = new Set(readOpenFolders());

function readOpenFolders() {
  try { return JSON.parse(localStorage.getItem(OPEN_FOLDERS_KEY) || "[]"); } catch (_) { return []; }
}
function rememberOpenFolders() {
  try { localStorage.setItem(OPEN_FOLDERS_KEY, JSON.stringify([...openFolders])); } catch (_) { /* Optional convenience. */ }
}

// --- API ---

async function libraryApi(path, method = "GET", body) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/api" + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: "same-origin" });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.error?.message || data.message || `خطای ${response.status}`);
    error.status = response.status;
    error.code = data.error?.code;
    throw error;
  }
  return data;
}

// --- shared helpers ---

/* Every dialog closes when its backdrop is clicked, the same as Escape: a
   "cancel" event first (so a pending question resolves as cancelled), then
   close. Only a press that starts and ends outside the box counts, so
   selecting text and releasing outside does not close it. */
function outsideOpenDialog(event) {
  const dialog = event.target;
  if (!(dialog instanceof HTMLDialogElement) || !dialog.open) return null;
  const box = dialog.getBoundingClientRect();
  const outside = event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom;
  return outside ? dialog : null;
}
let dialogPressedOutside = null;
document.addEventListener("pointerdown", event => { dialogPressedOutside = outsideOpenDialog(event); });
document.addEventListener("click", event => {
  const dialog = outsideOpenDialog(event);
  const pressed = dialogPressedOutside;
  dialogPressedOutside = null;
  if (!dialog || dialog !== pressed) return;
  if (dialog.dispatchEvent(new Event("cancel", { cancelable: true }))) dialog.close();
});

const ROLE_LABELS = { owner: "مالک", read: "فقط خواندن", edit: "ویرایش متن‌ها", full: "مدیریت پوشه" };
const accessLabel = access => ROLE_LABELS[access] || access;
const canEditRole = role => role === "owner" || role === "edit" || role === "full";
const canManageRole = role => role === "owner" || role === "full";
const libraryDate = value => value ? new Date(value).toLocaleString("fa-IR", { dateStyle: "short", timeStyle: "short" }) : "بدون پایان";
const folderById = id => library.folders.find(folder => folder.id === id);
const documentRole = doc => doc.folderId ? folderById(doc.folderId)?.role ?? "read" : "owner";

function libraryNotice(message, error = false, target = "libraryMessage") {
  const el = libraryEl(target);
  el.textContent = message;
  el.classList.toggle("error", error);
}
let libraryToastTimer;
function libraryToast(message, error = false) {
  const toast = libraryEl("libraryToast");
  toast.textContent = message;
  toast.classList.toggle("error", error);
  toast.hidden = false;
  clearTimeout(libraryToastTimer);
  libraryToastTimer = setTimeout(() => { toast.hidden = true; }, 4000);
}

/**
 * Modal prompt: a confirmation, a text field (label) or a choice (options).
 * With `skipKey`, a "don't ask again" box is shown; once ticked and confirmed,
 * later calls with the same key resolve to true without opening the dialog.
 */
function libraryAsk({ title, description = "", label = "", value = "", options = null, confirm = "تأیید", destructive = false, maxLength = 200, skipKey = "" }) {
  if (skipKey && librarySkipped(skipKey)) return Promise.resolve(true);
  libraryEl("libraryDialogSkipLabel").hidden = !skipKey;
  libraryEl("libraryDialogSkip").checked = false;
  const dialog = libraryEl("libraryDialog");
  const form = libraryEl("libraryDialogForm");
  const previous = libraryEl("libraryDialogInput");
  const field = options ? document.createElement("select") : document.createElement("input");
  field.id = "libraryDialogInput";
  if (options) for (const option of options) field.add(new Option(option.label, option.value));
  else { field.type = "text"; field.maxLength = maxLength; field.value = value; field.required = !!label; }
  previous.replaceWith(field);
  if (options && value) field.value = value;
  libraryEl("libraryDialogFieldLabel").hidden = !label;
  libraryEl("libraryDialogTitle").textContent = title;
  libraryEl("libraryDialogDescription").textContent = description;
  libraryEl("libraryDialogDescription").hidden = !description;
  libraryEl("libraryDialogLabel").textContent = label;
  const submit = libraryEl("libraryDialogSubmit");
  submit.textContent = confirm;
  submit.classList.toggle("destructive", destructive);
  dialog.showModal();
  if (label) { field.focus(); if (!options) field.select(); }
  return new Promise(resolve => {
    const finish = result => {
      form.removeEventListener("submit", onSubmit);
      libraryEl("libraryDialogCancel").removeEventListener("click", onCancel);
      dialog.removeEventListener("cancel", onCancel);
      if (dialog.open) dialog.close();
      resolve(result);
    };
    const onSubmit = event => {
      event.preventDefault();
      if (skipKey && libraryEl("libraryDialogSkip").checked) {
        try { localStorage.setItem(`pf_skip_${skipKey}`, "1"); } catch (_) { /* Optional convenience. */ }
      }
      finish(label ? field.value.trim() : true);
    };
    const onCancel = event => { event.preventDefault(); finish(null); };
    form.addEventListener("submit", onSubmit);
    libraryEl("libraryDialogCancel").addEventListener("click", onCancel);
    dialog.addEventListener("cancel", onCancel);
  });
}

function librarySkipped(key) {
  try { return localStorage.getItem(`pf_skip_${key}`) === "1"; } catch (_) { return false; }
}

function libraryButton(label, action, className = "") {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  if (className) button.className = className;
  button.addEventListener("click", action);
  return button;
}
const libraryIcons = {
  more: '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',
  delete: '<path d="M3 6h18M8 6V4h8v2m3 0-1 14H6L5 6m5 4v7m4-7v7"/>',
  rename: '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L9 17l-4 1 1-4L16.5 3.5Z"/>',
  share: '<circle cx="18" cy="5" r="2"/><circle cx="6" cy="12" r="2"/><circle cx="18" cy="19" r="2"/><path d="m8 11 8-5M8 13l8 5"/>',
  move: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10H3V7Zm5 6h8m-3-3 3 3-3 3"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2"/>',
  leave: '<path d="M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4M10 17l-5-5 5-5M5 12h11"/>',
};
function libraryIconButton(icon, label, action) {
  const button = libraryButton("", event => { event.stopPropagation(); action(); }, `library-icon-button library-icon-${icon}`);
  button.title = label;
  button.setAttribute("aria-label", label);
  button.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${libraryIcons[icon]}</svg>`;
  return button;
}
// Row actions live behind one "⋯" button so they never cover the title; the
// menu lists each action with its icon and a plain label.
let libraryMenuEl = null;
let libraryMenuAnchor = null;
function closeLibraryMenu() {
  if (!libraryMenuEl || libraryMenuEl.hidden) return;
  libraryMenuEl.hidden = true;
  libraryMenuAnchor?.setAttribute("aria-expanded", "false");
  libraryMenuAnchor = null;
}
function openLibraryMenu(anchor, items) {
  if (libraryMenuAnchor === anchor) { closeLibraryMenu(); return; }
  closeLibraryMenu();
  if (!libraryMenuEl) {
    libraryMenuEl = document.createElement("div");
    libraryMenuEl.className = "library-menu";
    libraryMenuEl.setAttribute("role", "menu");
    libraryMenuEl.hidden = true;
    document.body.append(libraryMenuEl);
    document.addEventListener("pointerdown", event => {
      if (!libraryMenuEl.contains(event.target) && !libraryMenuAnchor?.contains(event.target)) closeLibraryMenu();
    });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && !libraryMenuEl.hidden) { event.stopPropagation(); closeLibraryMenu(); libraryMenuAnchor?.focus(); }
    }, true);
    window.addEventListener("resize", closeLibraryMenu);
    window.addEventListener("scroll", closeLibraryMenu, true);
  }
  libraryMenuEl.replaceChildren(...items.map(item => {
    const button = libraryButton("", () => { closeLibraryMenu(); item.action(); }, `library-menu-item${item.danger ? " danger" : ""}`);
    button.setAttribute("role", "menuitem");
    button.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${libraryIcons[item.icon]}</svg>`;
    libraryText(button, "span", item.label);
    return button;
  }));
  libraryMenuEl.hidden = false;
  libraryMenuAnchor = anchor;
  anchor.setAttribute("aria-expanded", "true");
  const box = anchor.getBoundingClientRect();
  const menu = libraryMenuEl.getBoundingClientRect();
  const top = box.bottom + 4 + menu.height > innerHeight ? box.top - 4 - menu.height : box.bottom + 4;
  libraryMenuEl.style.top = `${Math.max(8, top)}px`;
  libraryMenuEl.style.left = `${Math.min(Math.max(8, box.left), innerWidth - menu.width - 8)}px`;
  libraryMenuEl.querySelector("button")?.focus();
}
function libraryActions(title, items) {
  const actions = document.createElement("div"); actions.className = "library-row-actions";
  if (!items.length) return actions;
  const more = libraryIconButton("more", `کارهای «${title}»`, () => openLibraryMenu(more, items));
  more.setAttribute("aria-haspopup", "menu");
  more.setAttribute("aria-expanded", "false");
  actions.append(more);
  return actions;
}
function libraryText(parent, tag, value, className = "") {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  parent.append(node);
  return node;
}

// --- library tree ---

async function refreshLibrary() {
  const data = await libraryApi("/library");
  library.folders = data.folders;
  library.documents = data.documents;
  library.loaded = true;
  if (library.query.trim().length >= 2) scheduleSearch(); else renderLibrary();
  if (typeof workspaceLibraryChanged === "function") workspaceLibraryChanged();
}
async function refreshLibrarySafely() {
  try { await refreshLibrary(); } catch (error) { libraryNotice(error.message, true); }
}

// --- search (titles and text, on the server) ---

const foldPersian = text => text.replace(/ي/g, "ی").replace(/ك/g, "ک").toLowerCase();
let searchTimer;
let searchSeq = 0;

function scheduleSearch() {
  clearTimeout(searchTimer);
  const query = library.query.trim();
  if (query.length < 2) { library.results = null; renderLibrary(); return; }
  renderLibrary(); // title matches show right away; text matches follow
  const seq = ++searchSeq;
  searchTimer = setTimeout(async () => {
    try {
      const { results } = await libraryApi(`/library/search?q=${encodeURIComponent(query)}`);
      if (seq !== searchSeq) return;
      library.results = results;
      renderLibrary();
    } catch (error) { if (seq === searchSeq) libraryNotice(error.message, true); }
  }, 250);
}

/** Text with the first occurrence of the query marked. */
function highlighted(text, query) {
  const span = document.createElement("span");
  const at = foldPersian(text).indexOf(foldPersian(query));
  if (at < 0) { span.textContent = text; return span; }
  const mark = document.createElement("mark");
  mark.textContent = text.slice(at, at + query.length);
  span.append(text.slice(0, at), mark, text.slice(at + query.length));
  return span;
}

function renderSearchResults(root, query) {
  const box = document.createElement("section"); box.className = "library-section";
  libraryText(box, "h3", "نتیجه‌های جستجو");
  if (!library.results.length) libraryText(box, "p", "در عنوان و متن‌ها چیزی پیدا نشد.", "library-empty");
  const openIds = typeof workspaceOpenDocumentIds === "function" ? workspaceOpenDocumentIds() : new Set();
  for (const result of library.results) {
    const row = libraryButton("", () => workspaceOpenDocument(result.id), "library-result");
    if (openIds.has(result.id)) row.classList.add("is-open");
    const title = document.createElement("strong"); title.append(highlighted(result.title, query));
    const where = libraryText(row, "small", result.folderId ? folderById(result.folderId)?.name ?? "پوشه" : "بدون پوشه", "library-result-folder");
    row.prepend(title);
    where.after(Object.assign(document.createElement("span"), { className: "library-result-snippet" }));
    row.querySelector(".library-result-snippet").append(highlighted(result.snippet, query));
    row.setAttribute("aria-label", `باز کردن ${result.title}`);
    box.append(row);
  }
  root.append(box);
}

function renderLibrary() {
  const root = libraryEl("libraryTree");
  root.replaceChildren();
  const query = library.query.trim().toLowerCase();
  if (library.results && query.length >= 2) { renderSearchResults(root, library.query.trim()); return; }
  const matches = doc => !query || doc.title.toLowerCase().includes(query);
  const docsIn = folderId => library.documents.filter(doc => doc.folderId === folderId && matches(doc));
  const own = library.folders.filter(folder => folder.role === "owner");
  const shared = library.folders.filter(folder => folder.role !== "owner");
  const unfiled = docsIn(null);

  if (!library.folders.length && !library.documents.length) {
    libraryText(root, "p", library.loaded ? "هنوز چیزی ذخیره نکرده‌اید. متن را بنویسید و «ذخیره» را بزنید تا اینجا بیاید." : "در حال بارگذاری…", "library-empty");
    if (library.loaded) renderLibraryFooter(root);
    return;
  }

  const section = (title, folders, emptyText) => {
    const visible = query ? folders.filter(folder => docsIn(folder.id).length || folder.name.toLowerCase().includes(query)) : folders;
    if (!visible.length && !emptyText) return;
    const box = document.createElement("section"); box.className = "library-section";
    libraryText(box, "h3", title);
    if (!visible.length) libraryText(box, "p", emptyText, "library-empty");
    for (const folder of visible) box.append(renderFolder(folder, docsIn(folder.id), !!query));
    root.append(box);
  };
  section("پوشه‌های من", own, query ? "" : "برای منظم کردن متن‌ها پوشه بسازید یا هنگام ذخیره یکی انتخاب کنید.");
  section("اشتراکی با من", shared, "");

  if (unfiled.length || !query) {
    const box = document.createElement("section"); box.className = "library-section library-unfiled";
    libraryText(box, "h3", "بدون پوشه");
    const list = document.createElement("div"); list.className = "library-documents";
    renderDocuments(list, unfiled);
    box.append(list);
    makeDropTarget(box, null);
    root.append(box);
  }
  if (query && !root.querySelector(".library-doc")) libraryText(root, "p", "متنی با این عنوان پیدا نشد.", "library-empty");
  if (!query) renderLibraryFooter(root);
}

function renderLibraryFooter(root) {
  renderTrash(root);
  root.append(libraryButton("لینک‌های اشتراک", openMyLinks, "library-links-button"));
}

// --- trash ---

const trash = { open: false, documents: null };

function renderTrash(root) {
  const box = document.createElement("details");
  box.className = "library-section library-trash";
  box.open = trash.open;
  const summary = document.createElement("summary");
  summary.textContent = trash.documents?.length ? `سطل زباله (${trash.documents.length.toLocaleString("fa-IR")})` : "سطل زباله";
  box.append(summary);
  box.addEventListener("toggle", () => {
    // Re-rendering an open box fires "toggle" too; only react to real changes.
    if (box.open === trash.open) return;
    trash.open = box.open;
    if (box.open) loadTrash();
  });
  const list = document.createElement("div"); list.className = "library-documents";
  if (!trash.documents) libraryText(list, "p", "در حال بارگذاری…", "library-empty");
  else if (!trash.documents.length) libraryText(list, "p", "سطل زباله خالی است. متن‌های حذف‌شده ۳۰ روز اینجا می‌مانند.", "library-empty");
  for (const doc of trash.documents ?? []) {
    const row = document.createElement("div"); row.className = "library-doc library-trash-doc";
    const info = document.createElement("div"); info.className = "library-doc-title";
    libraryText(info, "span", doc.title, "library-doc-name");
    libraryText(info, "small", `حذف: ${libraryDate(doc.deletedAt)}`, "library-doc-date");
    const actions = document.createElement("div"); actions.className = "library-trash-actions";
    actions.append(
      libraryButton("بازیابی", () => restoreDocument(doc), "library-small-button"),
      libraryButton("حذف همیشگی", () => purgeDocument(doc), "library-small-button danger"),
    );
    row.append(info, actions);
    list.append(row);
  }
  box.append(list);
  root.append(box);
}

async function loadTrash() {
  try {
    trash.documents = (await libraryApi("/library/trash")).documents;
    renderLibrary();
  } catch (error) { libraryNotice(error.message, true); }
}

async function restoreDocument(doc) {
  try {
    const restored = await libraryApi(`/documents/${doc.id}/restore`, "POST");
    if (restored.folderId) { openFolders.add(restored.folderId); rememberOpenFolders(); }
    await refreshLibrary();
    await loadTrash();
    libraryToast(`«${doc.title}» بازیابی شد.`);
  } catch (error) { libraryToast(error.message, true); }
}

async function purgeDocument(doc) {
  if (!await libraryAsk({ title: "حذف همیشگی", description: `«${doc.title}» و همهٔ نسخه‌های قبلی آن برای همیشه حذف شود؟ این کار برگشت ندارد.`, confirm: "حذف همیشگی", destructive: true })) return;
  try {
    await libraryApi(`/documents/${doc.id}/permanent`, "DELETE");
    await loadTrash();
  } catch (error) { libraryToast(error.message, true); }
}

// --- my share links ---

const EXPIRY_CHOICES = [["", "تغییر انقضا…"], ["never", "بدون انقضا"], ["1", "۱ روز از حالا"], ["7", "۷ روز از حالا"], ["30", "۳۰ روز از حالا"]];

async function openMyLinks() {
  const dialog = libraryEl("myLinksDialog");
  if (!dialog.open) { myLinksSelected.clear(); dialog.showModal(); }
  const list = libraryEl("myLinksList");
  if (!list.childElementCount) libraryText(list, "p", "در حال بارگذاری…", "library-empty");
  try {
    renderMyLinks((await libraryApi("/shares")).shares);
  } catch (error) { list.replaceChildren(); libraryText(list, "p", error.message, "library-empty"); }
}

function closeMyLinks() {
  myLinksSelected.clear();
  if (libraryEl("myLinksDialog").open) libraryEl("myLinksDialog").close();
  libraryEl("myLinksList").replaceChildren();
}

/** Links ticked in "my links" for a bulk delete; kept across a refresh while they still exist. */
const myLinksSelected = new Set();
let myLinksShown = [];

function renderMyLinks(shares) {
  const list = libraryEl("myLinksList");
  list.replaceChildren();
  myLinksShown = shares;
  for (const id of [...myLinksSelected]) if (!shares.some(share => share.id === id)) myLinksSelected.delete(id);
  libraryEl("myLinksBulk").hidden = !shares.length;
  updateMyLinksBulk();
  if (!shares.length) { libraryText(list, "p", "هنوز لینکی نساخته‌اید. با دکمهٔ «اشتراک» برای متن لینک بسازید.", "library-empty"); return; }
  for (const share of shares) {
    const expired = share.expiresAt && new Date(share.expiresAt) <= new Date();
    const url = location.origin + share.url;
    const row = document.createElement("div"); row.className = "share-row my-link-row";
    const pick = Object.assign(document.createElement("input"), { type: "checkbox", className: "my-link-pick", checked: myLinksSelected.has(share.id) });
    pick.setAttribute("aria-label", `انتخاب «${share.title || "بدون عنوان"}»`);
    pick.addEventListener("change", () => {
      if (pick.checked) myLinksSelected.add(share.id); else myLinksSelected.delete(share.id);
      row.classList.toggle("selected", pick.checked);
      updateMyLinksBulk();
    });
    row.classList.toggle("selected", pick.checked);
    row.append(pick);
    const info = document.createElement("div"); info.className = "share-row-info";
    const open = libraryText(info, "a", share.title || "بدون عنوان", "my-link-title");
    Object.assign(open, { href: url, target: "_blank", rel: "noopener", title: "باز کردن لینک در زبانهٔ تازه" });
    libraryText(info, "small", [
      libraryDate(share.createdAt),
      `${share.viewCount.toLocaleString("fa-IR")} بازدید`,
      expired ? "منقضی‌شده" : share.expiresAt ? `تا ${libraryDate(share.expiresAt)}` : "بدون انقضا",
    ].join(" · "), expired ? "my-link-meta expired" : "my-link-meta");
    const actions = document.createElement("div"); actions.className = "my-link-actions";
    const expiry = document.createElement("select");
    expiry.setAttribute("aria-label", `انقضای لینک «${share.title}»`);
    for (const [value, label] of EXPIRY_CHOICES) expiry.append(new Option(label, value));
    expiry.addEventListener("change", () => setLinkExpiry(share, expiry.value));
    if (share.linked) {
      const live = document.createElement("label"); live.className = "share-live";
      live.title = "با هر ذخیرهٔ متن، لینک هم به‌روز می‌شود";
      const box = Object.assign(document.createElement("input"), { type: "checkbox", checked: share.live });
      box.addEventListener("change", () => setLinkLive(share, box));
      live.append(box, " همیشه آخرین نسخه");
      actions.append(live);
    }
    actions.append(
      libraryButton("کپی", event => copyMyLink(url, event.currentTarget), "share-row-action"),
      expiry,
      libraryButton("حذف", () => deleteMyLink(share), "share-row-action danger"),
    );
    row.append(info, actions);
    list.append(row);
  }
}

function updateMyLinksBulk() {
  const count = myLinksSelected.size;
  const all = libraryEl("myLinksSelectAll");
  all.checked = count > 0 && count === myLinksShown.length;
  all.indeterminate = count > 0 && count < myLinksShown.length;
  const button = libraryEl("myLinksDeleteSelected");
  button.disabled = !count;
  button.textContent = count ? `حذف ${count.toLocaleString("fa-IR")} لینک انتخاب‌شده` : "حذف انتخاب‌شده‌ها";
}

function selectAllMyLinks(on) {
  myLinksSelected.clear();
  if (on) for (const share of myLinksShown) myLinksSelected.add(share.id);
  renderMyLinks(myLinksShown);
}

async function deleteSelectedMyLinks() {
  const ids = [...myLinksSelected];
  if (!ids.length) return;
  const n = ids.length.toLocaleString("fa-IR");
  if (!await libraryAsk({ title: "حذف لینک‌های انتخاب‌شده", description: `${n} لینک حذف شود؟ کسانی که این لینک‌ها را دارند دیگر نمی‌توانند متن‌ها را ببینند. متن‌های خودتان در زبانه‌ها و کتابخانه سر جایشان می‌مانند.`, confirm: `حذف ${n} لینک`, destructive: true })) return;
  await bulkDeleteMyLinks({ ids });
}

async function deleteAllMyLinks() {
  if (!await libraryAsk({ title: "حذف همهٔ لینک‌ها", description: "همهٔ لینک‌های اشتراکی که ساخته‌اید حذف شوند؟ هیچ‌کدام دیگر باز نمی‌شود و این کار برگشت ندارد. متن‌های خودتان در زبانه‌ها و کتابخانه سر جایشان می‌مانند.", confirm: "حذف همه", destructive: true })) return;
  await bulkDeleteMyLinks({ all: true });
}

async function bulkDeleteMyLinks(body) {
  try {
    const { deleted } = await libraryApi("/shares", "DELETE", body);
    myLinksSelected.clear();
    await openMyLinks();
    libraryToast(`${deleted.toLocaleString("fa-IR")} لینک حذف شد.`);
  } catch (error) { libraryToast(error.message, true); }
}

async function copyMyLink(url, button) {
  try { await navigator.clipboard.writeText(url); } catch (_) { libraryToast(url); return; }
  button.textContent = "کپی شد";
  setTimeout(() => { button.textContent = "کپی"; }, 1500);
}

async function setLinkLive(share, box) {
  try {
    await libraryApi(`/shares/${share.id}`, "PATCH", { live: box.checked });
    await openMyLinks();
  } catch (error) { box.checked = !box.checked; libraryToast(error.message, true); }
}

async function setLinkExpiry(share, value) {
  if (!value) return;
  try {
    await libraryApi(`/shares/${share.id}`, "PATCH", { expiresInDays: value === "never" ? null : Number(value) });
    await openMyLinks();
  } catch (error) { libraryToast(error.message, true); }
}

async function deleteMyLink(share) {
  if (!await libraryAsk({ title: "حذف لینک", description: `لینک «${share.title}» حذف شود؟ کسی که لینک را دارد دیگر نمی‌تواند متن را ببیند. متن خودتان در زبانه‌ها و کتابخانه سر جایش می‌ماند.`, confirm: "حذف لینک", destructive: true })) return;
  try {
    await libraryApi(`/shares/${share.id}`, "DELETE");
    await openMyLinks();
    libraryToast("لینک حذف شد.");
  } catch (error) { libraryToast(error.message, true); }
}

// --- version history ---

let historyDoc = null;

async function openHistory(doc) {
  historyDoc = doc;
  const dialog = libraryEl("historyDialog");
  libraryEl("historyTitle").textContent = `تاریخچهٔ «${doc.title}»`;
  const list = libraryEl("historyList");
  list.replaceChildren();
  libraryText(list, "p", "در حال بارگذاری…", "library-empty");
  dialog.showModal();
  try {
    const { versions } = await libraryApi(`/documents/${doc.id}/versions`);
    list.replaceChildren();
    if (!versions.length) libraryText(list, "p", "هنوز نسخهٔ قبلی‌ای ثبت نشده است. هر بار که متن یا عنوان را ذخیره کنید، نسخهٔ قبلی اینجا نگه داشته می‌شود.", "library-empty");
    const editable = canEditRole(documentRole(doc));
    for (const version of versions) {
      const row = document.createElement("div"); row.className = "share-row";
      const info = document.createElement("div"); info.className = "share-row-info";
      libraryText(info, "strong", `نسخهٔ ${version.version.toLocaleString("fa-IR")} · ${version.title}`);
      libraryText(info, "small", `${libraryDate(version.savedAt)} · ${version.length.toLocaleString("fa-IR")} حرف`);
      row.append(info, libraryButton("مشاهده", () => viewVersion(doc, version), "share-row-action"));
      if (editable) row.append(libraryButton("بازگرداندن", () => restoreVersion(doc, version), "share-row-action"));
      list.append(row);
    }
  } catch (error) { list.replaceChildren(); libraryText(list, "p", error.message, "library-empty"); }
}

function closeHistory() {
  historyDoc = null;
  if (libraryEl("historyDialog").open) libraryEl("historyDialog").close();
}

/** Opens an earlier version as a separate, unsaved tab. */
async function viewVersion(doc, version) {
  try {
    const full = await libraryApi(`/documents/${doc.id}/versions/${version.version}`);
    closeHistory();
    if (placeText(full.content)) libraryToast(`نسخهٔ ${version.version.toLocaleString("fa-IR")} از «${doc.title}» در زبانهٔ تازه باز شد.`);
  } catch (error) { libraryToast(error.message, true); }
}

/** Saves an earlier version as the newest one; the current text becomes a version too. */
async function restoreVersion(doc, version) {
  if (!await libraryAsk({ title: "بازگرداندن نسخه", description: `متن فعلی با نسخهٔ ${version.version.toLocaleString("fa-IR")} جایگزین شود؟ متن فعلی هم در تاریخچه می‌ماند و می‌توانید دوباره به آن برگردید.`, confirm: "بازگرداندن" })) return;
  try {
    const [old, current] = await Promise.all([
      libraryApi(`/documents/${doc.id}/versions/${version.version}`),
      libraryApi(`/documents/${doc.id}`),
    ]);
    const updated = await libraryApi(`/documents/${doc.id}`, "PATCH", { title: old.title, content: old.content, version: current.version });
    workspaceDocumentUpdated(updated);
    closeHistory();
    await refreshLibrary();
    libraryToast("نسخهٔ قبلی بازگردانده شد.");
  } catch (error) { libraryToast(conflictMessage(error), true); }
}

function renderFolder(folder, docs, expandForSearch) {
  const row = document.createElement("section"); row.className = "library-folder";
  row.dataset.folderId = folder.id;
  const heading = document.createElement("div"); heading.className = "library-folder-heading";
  const contents = document.createElement("div"); contents.className = "library-documents library-folder-items";
  contents.id = `library-folder-${folder.id}`;
  renderDocuments(contents, docs);
  const open = expandForSearch || openFolders.has(folder.id);
  contents.hidden = !open;

  const toggle = libraryButton("", () => {
    const expanded = contents.hidden;
    contents.hidden = !expanded;
    toggle.setAttribute("aria-expanded", String(expanded));
    if (expanded) openFolders.add(folder.id); else openFolders.delete(folder.id);
    rememberOpenFolders();
  }, "library-folder-toggle");
  toggle.setAttribute("aria-expanded", String(open));
  toggle.setAttribute("aria-controls", contents.id);
  toggle.title = folder.name;
  toggle.innerHTML = '<span class="library-folder-chevron" aria-hidden="true">▸</span><span class="library-folder-name"></span><span class="library-badges"></span><span class="library-folder-count"></span>';
  toggle.querySelector(".library-folder-name").textContent = folder.name;
  const badges = toggle.querySelector(".library-badges");
  if (folder.role !== "owner") libraryText(badges, "span", accessLabel(folder.role), "library-badge");
  else if (folder.memberCount) libraryText(badges, "span", `${folder.memberCount.toLocaleString("fa-IR")} نفر`, "library-badge shared").title = "این پوشه با دیگران به اشتراک گذاشته شده است";
  toggle.querySelector(".library-folder-count").textContent = folder.documentCount.toLocaleString("fa-IR");

  const actions = libraryActions(folder.name, [
    folder.role === "owner" && { icon: "share", label: "اشتراک پوشه", action: () => openFolderShare(folder) },
    canManageRole(folder.role) && { icon: "rename", label: "تغییر نام", action: () => renameFolder(folder) },
    canManageRole(folder.role) && { icon: "delete", label: "حذف پوشه", action: () => deleteFolder(folder), danger: true },
    folder.role !== "owner" && { icon: "leave", label: "خروج از پوشه", action: () => leaveFolder(folder), danger: true },
  ].filter(Boolean));
  heading.append(toggle, actions);
  row.append(heading, contents);
  if (canEditRole(folder.role)) makeDropTarget(row, folder.id);
  return row;
}

function renderDocuments(root, docs) {
  if (!docs.length) { libraryText(root, "p", "خالی است.", "library-empty"); return; }
  const openIds = typeof workspaceOpenDocumentIds === "function" ? workspaceOpenDocumentIds() : new Set();
  for (const doc of docs) {
    const role = documentRole(doc);
    const row = document.createElement("div"); row.className = "library-doc";
    row.dataset.documentId = doc.id;
    if (openIds.has(doc.id)) row.classList.add("is-open");
    const main = libraryButton("", () => workspaceOpenDocument(doc.id), "library-doc-title");
    libraryText(main, "span", doc.title, "library-doc-name");
    libraryText(main, "small", libraryDate(doc.updatedAt), "library-doc-date");
    main.title = `${doc.title} — آخرین تغییر: ${libraryDate(doc.updatedAt)}`;
    main.setAttribute("aria-label", `باز کردن ${doc.title}`);
    const actions = libraryActions(doc.title, [
      { icon: "share", label: "لینک عمومی", action: () => shareDocumentSnapshot(doc) },
      role === "owner" && { icon: "move", label: "انتقال به پوشه", action: () => moveDocument(doc) },
      { icon: "history", label: "تاریخچهٔ نسخه‌ها", action: () => openHistory(doc) },
      { icon: "copy", label: role === "owner" ? "ساخت کپی" : "کپی در کتابخانهٔ من", action: () => copyDocument(doc) },
      canEditRole(role) && { icon: "rename", label: "تغییر نام", action: () => renameDocument(doc) },
      canEditRole(role) && { icon: "delete", label: "حذف", action: () => deleteDocument(doc), danger: true },
    ].filter(Boolean));
    row.draggable = true;
    row.addEventListener("dragstart", event => {
      draggedDocument = doc;
      event.dataTransfer.setData("application/x-pf-document", doc.id);
      event.dataTransfer.effectAllowed = "copyMove";
      row.classList.add("dragging");
    });
    row.addEventListener("dragend", () => { draggedDocument = null; row.classList.remove("dragging"); });
    row.append(main, actions);
    root.append(row);
  }
}

let draggedDocument = null;

/** Own documents move between own folders; anything else dropped becomes a copy. */
const dropMoves = (doc, folderId) => documentRole(doc) === "owner" && (!folderId || folderById(folderId)?.role === "owner");

function makeDropTarget(element, folderId) {
  const accepts = event => event.dataTransfer?.types?.includes("application/x-pf-document") && draggedDocument?.folderId !== folderId;
  element.addEventListener("dragover", event => {
    if (!accepts(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = draggedDocument && !dropMoves(draggedDocument, folderId) ? "copy" : "move";
    element.classList.add("drop-target");
  });
  element.addEventListener("dragleave", event => {
    if (!element.contains(event.relatedTarget)) element.classList.remove("drop-target");
  });
  element.addEventListener("drop", event => {
    element.classList.remove("drop-target");
    if (!accepts(event)) return;
    event.preventDefault();
    event.stopPropagation();
    const doc = library.documents.find(item => item.id === event.dataTransfer.getData("application/x-pf-document"));
    if (!doc || doc.folderId === folderId) return;
    if (dropMoves(doc, folderId)) moveDocumentTo(doc, folderId);
    else copyDocument(doc, folderId, true);
  });
}

// --- document actions ---

async function renameDocument(doc) {
  const title = await libraryAsk({ title: "تغییر نام متن", label: "نام تازه", value: doc.title, confirm: "ذخیرهٔ نام" });
  if (!title || title === doc.title) return;
  try {
    const updated = await libraryApi(`/documents/${doc.id}`, "PATCH", { title, version: doc.version });
    workspaceDocumentUpdated(updated);
    await refreshLibrary();
  } catch (error) { libraryToast(conflictMessage(error), true); await refreshLibrarySafely(); }
}

async function moveDocument(doc) {
  const options = [{ label: "بدون پوشه", value: "" }, ...library.folders.filter(folder => folder.role === "owner").map(folder => ({ label: folder.name, value: folder.id }))];
  const choice = await libraryAsk({ title: "انتقال متن", label: "پوشهٔ مقصد", value: doc.folderId || "", options, confirm: "انتقال" });
  if (choice === null || (choice || null) === doc.folderId) return;
  await moveDocumentTo(doc, choice || null);
}

async function moveDocumentTo(doc, folderId) {
  const folder = folderId && folderById(folderId);
  const source = doc.folderId && folderById(doc.folderId);
  // Moving into or out of a shared folder changes who can see the text.
  const notes = [];
  if (source?.memberCount) notes.push(`اعضای «${source.name}» دیگر این متن را نمی‌بینند.`);
  if (folder?.memberCount) notes.push(`پوشهٔ «${folder.name}» با ${folder.memberCount.toLocaleString("fa-IR")} نفر به اشتراک گذاشته شده است و آن‌ها این متن را خواهند دید.`);
  if (notes.length && !await libraryAsk({ title: `انتقال «${doc.title}»`, description: notes.join(" "), confirm: "انتقال" })) return;
  try {
    const updated = await libraryApi(`/documents/${doc.id}`, "PATCH", { folderId, version: doc.version });
    workspaceDocumentUpdated(updated);
    if (folderId) { openFolders.add(folderId); rememberOpenFolders(); }
    await refreshLibrary();
    libraryToast(folderId ? `به «${folder?.name ?? "پوشه"}» منتقل شد.` : "به «بدون پوشه» منتقل شد.");
  } catch (error) { libraryToast(conflictMessage(error), true); await refreshLibrarySafely(); }
}

async function deleteDocument(doc) {
  const folder = doc.folderId && folderById(doc.folderId);
  const shared = folder && (folder.role !== "owner" || folder.memberCount);
  if (!await libraryAsk({ title: "حذف متن", description: `«${doc.title}» به سطل زباله برود؟${shared ? " برای همهٔ اعضای پوشه هم حذف می‌شود." : ""} تا ۳۰ روز از سطل زباله قابل بازیابی است.`, confirm: "حذف", destructive: true })) return;
  try {
    await libraryApi(`/documents/${doc.id}?version=${doc.version}`, "DELETE");
    workspaceDocumentRemoved(doc.id);
    trash.documents = null;
    if (trash.open) loadTrash();
    await refreshLibrary();
    libraryToast("متن به سطل زباله رفت.");
  } catch (error) { libraryToast(conflictMessage(error), true); await refreshLibrarySafely(); }
}

function conflictMessage(error) {
  return error.code === "VERSION_CONFLICT" ? "این متن همین حالا جای دیگری تغییر کرد؛ فهرست به‌روز شد، دوباره امتحان کنید." : error.message;
}

/**
 * Saves an independent copy of a document in a folder the user can write to.
 * Documents in someone else's folder cannot be moved out (they stay the
 * owner's), so copying is how a member keeps their own version.
 */
async function copyDocument(doc, folderId = undefined, dropped = false) {
  try {
    const full = await libraryApi(`/documents/${doc.id}`);
    const mine = documentRole(doc) === "owner";
    const choice = await askSaveDestination({
      title: mine ? `${full.title} (کپی)` : full.title,
      folderId,
      description: dropped && !mine
        ? "این متن مال صاحب پوشهٔ اشتراکی است و جابه‌جا نمی‌شود؛ یک نسخهٔ مستقل از آن ذخیره می‌شود و اصل متن سر جایش می‌ماند."
        : "یک نسخهٔ مستقل ذخیره می‌شود؛ تغییرات بعدی آن روی متن اصلی اثری ندارد.",
      confirm: "ذخیرهٔ کپی",
    });
    if (!choice) return;
    let target = choice.folderId;
    if (choice.newFolderName) target = (await libraryApi("/folders", "POST", { name: choice.newFolderName })).id;
    await libraryApi("/documents", "POST", { title: choice.title, content: full.content, folderId: target });
    if (target) { openFolders.add(target); rememberOpenFolders(); }
    await refreshLibrary();
    libraryToast("کپی ذخیره شد.");
  } catch (error) { libraryToast(error.message, true); }
}

/** A public, independent snapshot (/s/:id) of a saved document. */
async function shareDocumentSnapshot(doc) {
  try {
    if (!await libraryAsk({ title: "ساخت لینک عمومی", description: "یک نسخهٔ مستقل و عمومی از این متن ساخته می‌شود که هرکس با لینک می‌تواند ببیند. تغییر یا حذف بعدی متن، روی آن نسخه اثری ندارد.", confirm: "ساخت لینک" })) return;
    const full = await libraryApi(`/documents/${doc.id}`);
    const result = await libraryApi("/shares", "POST", { content: full.content });
    const url = `${location.origin}/s/${result.id}`;
    showShareToast(url);
    try { await navigator.clipboard.writeText(url); } catch (_) { /* The link stays visible for manual copy. */ }
  } catch (error) { libraryToast(error.message, true); }
}

// --- folder actions ---

async function createFolder(name) {
  name = name || await libraryAsk({ title: "پوشهٔ جدید", label: "نام پوشه", maxLength: 100, confirm: "ساخت پوشه" });
  if (!name) return null;
  try {
    const folder = await libraryApi("/folders", "POST", { name });
    openFolders.add(folder.id); rememberOpenFolders();
    await refreshLibrarySafely();
    return folder;
  } catch (error) { libraryToast(error.message, true); return null; }
}

async function renameFolder(folder) {
  const name = await libraryAsk({ title: "تغییر نام پوشه", label: "نام تازه", value: folder.name, maxLength: 100, confirm: "ذخیرهٔ نام" });
  if (!name || name === folder.name) return;
  try { await libraryApi(`/folders/${folder.id}`, "PATCH", { name }); await refreshLibrary(); }
  catch (error) { libraryToast(error.message, true); }
}

async function deleteFolder(folder) {
  const shared = folder.role !== "owner" || folder.memberCount;
  const choice = await libraryAsk({
    title: `حذف پوشهٔ «${folder.name}»`,
    description: `${shared ? "این پوشه برای همهٔ اعضای آن حذف می‌شود. " : ""}با متن‌های داخل آن چه کنیم؟`,
    label: "متن‌های داخل پوشه",
    options: [
      { label: "نگه‌داشتن در «بدون پوشه»", value: "keep" },
      { label: "انتقال به سطل زباله همراه پوشه", value: "delete" },
    ],
    value: "keep", confirm: "حذف پوشه", destructive: true,
  });
  if (!choice) return;
  try {
    await libraryApi(`/folders/${folder.id}${choice === "delete" ? "?documents=delete" : ""}`, "DELETE");
    if (choice === "delete") for (const doc of library.documents) if (doc.folderId === folder.id) workspaceDocumentRemoved(doc.id);
    openFolders.delete(folder.id); rememberOpenFolders();
    await refreshLibrary();
    libraryToast("پوشه حذف شد.");
  } catch (error) { libraryToast(error.message, true); }
}

async function leaveFolder(folder) {
  if (!await libraryAsk({ title: "خروج از پوشه", description: `پوشهٔ «${folder.name}» از کتابخانهٔ شما برداشته شود؟ برای بازگشت، لینک تازه از مالک لازم است.`, confirm: "خروج", destructive: true })) return;
  try {
    await libraryApi(`/folders/${folder.id}/membership`, "DELETE");
    for (const doc of library.documents) if (doc.folderId === folder.id) workspaceDocumentRemoved(doc.id);
    await refreshLibrary();
  } catch (error) { libraryToast(error.message, true); }
}

// --- folder sharing dialog (owner only) ---

let shareDialogFolder = null;

async function openFolderShare(folder) {
  shareDialogFolder = folder;
  libraryEl("folderShareTitle").textContent = `اشتراک پوشهٔ «${folder.name}»`;
  libraryEl("folderShareResult").hidden = true;
  libraryEl("folderShareLabel").value = "";
  libraryEl("folderShareMessage").textContent = "";
  libraryEl("folderShareDialog").showModal();
  await loadFolderShare();
}

async function loadFolderShare() {
  const folder = shareDialogFolder;
  if (!folder) return;
  try {
    const [{ links }, { members }] = await Promise.all([
      libraryApi(`/folders/${folder.id}/links`),
      libraryApi(`/folders/${folder.id}/members`),
    ]);
    renderShareLinks(links);
    renderShareMembers(members);
  } catch (error) { libraryNotice(error.message, true, "folderShareMessage"); }
}

function renderShareLinks(links) {
  const root = libraryEl("folderShareLinks");
  root.replaceChildren();
  if (!links.length) { libraryText(root, "p", "هنوز لینکی ساخته نشده است.", "library-empty"); return; }
  for (const link of links) {
    const expired = link.expiresAt && new Date(link.expiresAt) <= new Date();
    const used = link.singleUse && link.useCount > 0;
    const row = document.createElement("div"); row.className = "share-row";
    const info = document.createElement("div"); info.className = "share-row-info";
    libraryText(info, "strong", link.label || "لینک بدون نام");
    libraryText(info, "small", [accessLabel(link.access), link.singleUse ? "یک‌بارمصرف" : "چندبارمصرف", `${link.useCount.toLocaleString("fa-IR")} نفر وارد شده`, expired ? "منقضی‌شده" : `تا ${libraryDate(link.expiresAt)}`, used ? "مصرف‌شده" : ""].filter(Boolean).join(" · "));
    row.append(info, libraryButton("لغو", () => revokeLink(link), "share-row-action"));
    root.append(row);
  }
}

function renderShareMembers(members) {
  const root = libraryEl("folderShareMembers");
  root.replaceChildren();
  if (!members.length) { libraryText(root, "p", "هنوز کسی به این پوشه وارد نشده است.", "library-empty"); return; }
  for (const member of members) {
    const row = document.createElement("div"); row.className = "share-row";
    const info = document.createElement("div"); info.className = "share-row-info";
    libraryText(info, "strong", member.registered ? "کاربر با حساب" : "کاربر مهمان");
    libraryText(info, "small", [accessLabel(member.access), member.linkLabel ? `با لینک «${member.linkLabel}»` : "لینک ورود حذف شده", `ورود: ${libraryDate(member.joinedAt)}`].join(" · "));
    row.append(info, libraryButton("حذف", () => removeMember(member), "share-row-action"));
    root.append(row);
  }
}

async function createFolderLink(event) {
  event.preventDefault();
  const folder = shareDialogFolder;
  const access = libraryEl("folderShareAccess").value;
  const submit = libraryEl("folderShareCreate");
  submit.disabled = true;
  try {
    if (access === "full" && !await libraryAsk({ title: "دسترسی مدیریت پوشه", description: "دارندهٔ این لینک می‌تواند نام پوشه را عوض کند و آن را حذف کند. ادامه می‌دهید؟", confirm: "ساخت لینک" })) return;
    const result = await libraryApi(`/folders/${folder.id}/links`, "POST", {
      access,
      singleUse: libraryEl("folderShareUses").value === "single",
      label: libraryEl("folderShareLabel").value.trim(),
      expiresInDays: Number(libraryEl("folderShareExpiry").value),
    });
    const url = `${location.origin}/f/${result.token}`;
    libraryEl("folderShareUrl").value = url;
    libraryEl("folderShareOpen").href = url;
    libraryEl("folderShareResult").hidden = false;
    libraryEl("folderShareUrl").select();
    try { await navigator.clipboard.writeText(url); libraryNotice("لینک ساخته و کپی شد. این آدرس فقط همین حالا نمایش داده می‌شود.", false, "folderShareMessage"); }
    catch (_) { libraryNotice("لینک ساخته شد؛ آن را کپی کنید. این آدرس فقط همین حالا نمایش داده می‌شود.", false, "folderShareMessage"); }
    await loadFolderShare();
  } catch (error) { libraryNotice(error.message, true, "folderShareMessage"); }
  finally { submit.disabled = false; }
}

async function copyFolderLink() {
  const field = libraryEl("folderShareUrl");
  field.select();
  try { await navigator.clipboard.writeText(field.value); libraryNotice("لینک کپی شد.", false, "folderShareMessage"); }
  catch (_) { document.execCommand("copy"); }
}

async function revokeLink(link) {
  if (!await libraryAsk({ title: "لغو لینک", description: `لینک «${link.label || "بدون نام"}» لغو شود؟ کسانی که با این لینک وارد شده‌اند هم دسترسی‌شان را از دست می‌دهند.`, confirm: "لغو لینک", destructive: true })) return;
  try { await libraryApi(`/folders/${shareDialogFolder.id}/links/${link.id}`, "DELETE"); await loadFolderShare(); await refreshLibrarySafely(); }
  catch (error) { libraryNotice(error.message, true, "folderShareMessage"); }
}

async function removeMember(member) {
  if (!await libraryAsk({ title: "حذف عضو", description: "دسترسی این فرد به پوشه برداشته شود؟ اگر لینک هنوز معتبر باشد، می‌تواند دوباره با آن وارد شود؛ برای جلوگیری، لینک را هم لغو کنید.", confirm: "حذف دسترسی", destructive: true })) return;
  try { await libraryApi(`/folders/${shareDialogFolder.id}/members/${member.id}`, "DELETE"); await loadFolderShare(); await refreshLibrarySafely(); }
  catch (error) { libraryNotice(error.message, true, "folderShareMessage"); }
}

function closeFolderShare() {
  shareDialogFolder = null;
  if (libraryEl("folderShareDialog").open) libraryEl("folderShareDialog").close();
}

// --- opening a shared folder link (/f/:token) ---

async function openFolderLink(token) {
  const docId = new URLSearchParams(location.search).get("item");
  history.replaceState(null, "", "/");
  try {
    const preview = await libraryApi(`/folder-links/${token}`);
    let role = preview.role;
    if (!role) {
      const accepted = await libraryAsk({
        title: `پوشهٔ «${preview.name}»`,
        description: `این پوشه با شما به اشتراک گذاشته شده است (${accessLabel(preview.access)}). با پذیرفتن، پوشه در بخش «اشتراکی با من» کتابخانهٔ شما می‌ماند.${preview.singleUse ? " این لینک یک‌بارمصرف است و با پذیرفتن مصرف می‌شود." : ""}`,
        confirm: "افزودن به کتابخانه",
      });
      if (!accepted) return;
      role = (await libraryApi(`/folder-links/${token}/join`, "POST")).role;
    }
    openFolders.add(preview.folderId); rememberOpenFolders();
    await refreshLibrary();
    libraryEl("libraryBackdrop").scrollIntoView({ behavior: "smooth", block: "nearest" });
    libraryToast(role === "owner" ? "این پوشهٔ خودتان است." : `پوشهٔ «${preview.name}» در کتابخانهٔ شماست.`);
    if (docId) await workspaceOpenDocument(docId);
  } catch (error) { libraryToast(error.message, true); }
}

// --- account (passkey) ---

function b64decode(value) { return Uint8Array.from(atob(value.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0)); }
function b64encode(value) { return btoa(String.fromCharCode(...new Uint8Array(value))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
function accountEmail() { const value = libraryEl("accountEmail").value.trim(); if (!value) throw new Error("ایمیل را وارد کنید."); return value; }
async function refreshIdentity() {
  const identity = await libraryApi("/identity");
  libraryEl("accountDialog").classList.toggle("authenticated", !!identity.email);
  libraryEl("accountSummary").textContent = identity.email || "لاگین";
  libraryEl("accountState").textContent = identity.email ? `واردشده با ${identity.email}` : "بدون ورود هم می‌توانید متن‌ها را ذخیره کنید؛ آن‌ها در همین مرورگر می‌مانند. برای دسترسی از دستگاه‌های دیگر، با ایمیل و passkey ادامه دهید.";
  libraryEl("logoutBtn").hidden = !identity.email;
  // Signed out: keep whatever the person already started typing.
  if (identity.email) libraryEl("accountEmail").value = identity.email;
  accountIdentityEmail = identity.email || null;
  if (!accountIdentityEmail) libraryEl("passkeySection").hidden = true;
  window.setAdminAccess?.(!!identity.admin);
}
async function openAccount() {
  libraryEl("accountMessage").textContent = "";
  libraryEl("accountDialog").showModal();
  try { await refreshIdentity(); await loadPasskeys(); } catch (error) { libraryNotice(error.message, true, "accountMessage"); }
  if (libraryEl("accountDialog").open && !libraryEl("accountDialog").classList.contains("authenticated")) libraryEl("accountEmail").focus();
}
function closeAccount() { if (libraryEl("accountDialog").open) libraryEl("accountDialog").close(); }
/** Runs navigator.credentials.create for /auth/register/options and returns the body /verify expects. */
async function createPasskeyResponse(options) {
  options.challenge = b64decode(options.challenge);
  options.user.id = b64decode(options.user.id);
  options.excludeCredentials = (options.excludeCredentials || []).map(c => ({ ...c, id: b64decode(c.id) }));
  const credential = await navigator.credentials.create({ publicKey: options });
  if (!credential) throw new Error("درخواست passkey لغو شد.");
  return { id: credential.id, type: credential.type, response: { clientDataJSON: b64encode(credential.response.clientDataJSON), attestationObject: b64encode(credential.response.attestationObject) } };
}

/** Browsers report a cancelled or refused passkey prompt as NotAllowedError; say that plainly. */
function passkeyErrorMessage(error) {
  if (error?.name === "NotAllowedError") return "ساخت passkey لغو شد یا اجازه داده نشد.";
  if (error?.name === "InvalidStateError") return "این دستگاه از قبل یک passkey برای این حساب دارد. دستگاه یا گوشی دیگری را انتخاب کنید.";
  return error?.message || "passkey ساخته نشد.";
}

async function passkeyFlow() {
  if (!window.PublicKeyCredential || !navigator.credentials) { libraryNotice("این مرورگر از passkey پشتیبانی نمی‌کند یا صفحه با اتصال امن باز نشده است.", true, "accountMessage"); return; }
  const buttons = [...libraryEl("accountDialog").querySelectorAll("button")]; buttons.forEach(b => b.disabled = true);
  try {
    const email = accountEmail();
    let mode = "login";
    let options;
    try { options = await libraryApi("/auth/login/options", "POST", { email }); }
    catch (error) {
      if (error.code !== "ACCOUNT_NOT_FOUND") throw error;
      mode = "register";
      options = await libraryApi("/auth/register/options", "POST", { email });
    }
    let response;
    if (mode === "register") response = await createPasskeyResponse(options);
    else {
      options.challenge = b64decode(options.challenge);
      options.allowCredentials = options.allowCredentials.map(c => ({ ...c, id: b64decode(c.id) }));
      const credential = await navigator.credentials.get({ publicKey: options });
      if (!credential) throw new Error("درخواست passkey لغو شد.");
      response = { id: credential.id, type: credential.type, response: {
        clientDataJSON: b64encode(credential.response.clientDataJSON),
        authenticatorData: b64encode(credential.response.authenticatorData),
        signature: b64encode(credential.response.signature),
      } };
    }
    await libraryApi(`/auth/${mode}/verify`, "POST", response);
    await refreshIdentity(); await refreshLibrary();
    closeAccount();
    libraryToast("حساب آماده است.");
  } catch (error) { libraryNotice(passkeyErrorMessage(error), true, "accountMessage"); }
  finally { buttons.forEach(b => b.disabled = false); }
}

// --- the account's passkeys ---

let accountIdentityEmail = null;

async function loadPasskeys() {
  const section = libraryEl("passkeySection");
  section.hidden = !accountIdentityEmail;
  if (!accountIdentityEmail) return;
  const list = libraryEl("passkeyList");
  try {
    const { passkeys } = await libraryApi("/auth/passkeys");
    list.replaceChildren();
    libraryEl("passkeyWarning").hidden = passkeys.length !== 1;
    passkeys.forEach((key, index) => {
      const row = document.createElement("div"); row.className = "share-row";
      const info = document.createElement("div"); info.className = "share-row-info";
      libraryText(info, "strong", key.label || `passkey ${(index + 1).toLocaleString("fa-IR")}`);
      libraryText(info, "small", [`ساخته‌شده ${libraryDate(key.createdAt)}`, key.lastUsedAt ? `آخرین ورود ${libraryDate(key.lastUsedAt)}` : "هنوز با آن وارد نشده‌اید"].join(" · "));
      const remove = libraryButton("حذف", () => removePasskey(key, index), "share-row-action danger");
      if (passkeys.length === 1) { remove.disabled = true; remove.title = "آخرین passkey حساب را نمی‌شود حذف کرد."; }
      remove.setAttribute("aria-label", `حذف ${key.label || "passkey"}`);
      row.append(info, remove);
      list.append(row);
    });
  } catch (error) { list.replaceChildren(); libraryText(list, "p", error.message, "library-empty"); }
}

async function addPasskey() {
  if (!window.PublicKeyCredential || !navigator.credentials) { libraryNotice("این مرورگر از passkey پشتیبانی نمی‌کند یا صفحه با اتصال امن باز نشده است.", true, "accountMessage"); return; }
  const button = libraryEl("addPasskeyBtn");
  button.disabled = true;
  libraryEl("accountMessage").textContent = "";
  try {
    const options = await libraryApi("/auth/register/options", "POST", { email: accountIdentityEmail });
    await libraryApi("/auth/register/verify", "POST", await createPasskeyResponse(options));
    await loadPasskeys();
    libraryNotice("passkey تازه اضافه شد. حالا از آن دستگاه هم می‌توانید وارد شوید.", false, "accountMessage");
  } catch (error) { libraryNotice(passkeyErrorMessage(error), true, "accountMessage"); }
  finally { button.disabled = false; }
}

async function removePasskey(key, index) {
  const name = key.label || `passkey ${(index + 1).toLocaleString("fa-IR")}`;
  if (!await libraryAsk({ title: "حذف passkey", description: `«${name}» حذف شود؟ بعد از آن با این passkey نمی‌توانید وارد حساب شوید. passkeyهای دیگر و متن‌هایتان سر جایشان می‌مانند.`, confirm: "حذف passkey", destructive: true })) return;
  try {
    await libraryApi(`/auth/passkeys/${encodeURIComponent(key.id)}`, "DELETE");
    await loadPasskeys();
    libraryToast("passkey حذف شد.");
  } catch (error) { libraryNotice(error.code === "LAST_PASSKEY" ? "آخرین passkey حساب را نمی‌شود حذف کرد." : error.message, true, "accountMessage"); }
}
async function logoutAccount() {
  try {
    await libraryApi("/auth/logout", "POST");
    // Saved documents belong to the account; keep only unsaved drafts here.
    workspaceForgetSavedDocuments();
    libraryEl("accountEmail").value = "";
    await refreshIdentity(); await refreshLibrary();
    closeAccount(); libraryToast("خارج شدید.");
  } catch (error) { libraryNotice(error.message, true, "accountMessage"); }
}

// --- startup ---

async function initLibrary() {
  libraryEl("librarySearch").addEventListener("input", event => { library.query = event.target.value; library.results = null; scheduleSearch(); });
  libraryEl("folderShareForm").addEventListener("submit", createFolderLink);
  renderLibrary();
  try {
    await refreshIdentity();
    const match = location.pathname.match(/^\/f\/([A-Za-z0-9_-]+)$/);
    if (match) await openFolderLink(match[1]);
    else await refreshLibrary();
  } catch (error) { libraryNotice(error.message, true); }
}
const libraryReady = initLibrary();
