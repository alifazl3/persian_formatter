/* Find and replace in the editor (#input). Persian-aware matching: Arabic
   ي/ك/ى count as Persian ی/ک, and a zero-width non-joiner (half-space) is
   ignored, so «میروم» finds «می‌روم» and the other way round. Replacements go
   through the browser's own editing, so Ctrl/⌘+Z undoes them. */
const find = { matches: [], current: -1 };
const FIND_SAME = { "ي": "ی", "ى": "ی", "ك": "ک" };
const FIND_SKIP = new Set(["‌", "‏", "‎", "ـ"]); // ZWNJ, RLM, LRM, tatweel

const findEl = id => document.getElementById(id);
const findFa = n => n.toLocaleString("fa-IR");

/** The text with skippable characters removed and letters folded, plus each kept character's original index. */
function findFold(text, caseSensitive) {
  let folded = "";
  const at = [];
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (FIND_SKIP.has(ch)) continue;
    let out = FIND_SAME[ch] || ch;
    if (!caseSensitive) { const lower = out.toLowerCase(); if (lower.length === 1) out = lower; }
    folded += out;
    at.push(i);
  }
  return { folded, at };
}

function findMatches(text, query, caseSensitive) {
  const needle = findFold(query, caseSensitive).folded;
  if (!needle) return [];
  const { folded, at } = findFold(text, caseSensitive);
  const matches = [];
  for (let from = folded.indexOf(needle); from !== -1; from = folded.indexOf(needle, from + needle.length)) {
    matches.push({ start: at[from], end: at[from + needle.length - 1] + 1 });
  }
  return matches;
}

// --- the bar ---

function openFind() {
  const shell = findEl("inputShell");
  if (shell.classList.contains("collapsed")) expandInput();
  shell.classList.add("finding");
  findEl("findBar").hidden = false;
  // A short single-line selection in the editor becomes the search.
  const picked = input.value.slice(input.selectionStart, input.selectionEnd);
  if (picked && picked.length <= 100 && !picked.includes("\n")) findEl("findQuery").value = picked;
  const field = findEl("findQuery");
  field.focus();
  field.select();
  refreshFind(input.selectionStart);
}

function closeFind(focusEditor = true) {
  findEl("findBar").hidden = true;
  findEl("inputShell").classList.remove("finding");
  find.matches = [];
  find.current = -1;
  findEl("findMark").replaceChildren();
  if (focusEditor) input.focus();
}

const findOpen = () => !findEl("findBar").hidden;

/** Recounts the matches; the current one is the first at or after `from` (the caret by default). */
function refreshFind(from = input.selectionStart) {
  find.matches = findMatches(input.value, findEl("findQuery").value, findEl("findCase").checked);
  find.current = find.matches.length ? Math.max(0, find.matches.findIndex(m => m.start >= from)) : -1;
  if (find.current === -1 && find.matches.length) find.current = 0;
  showFindCount();
}

function showFindCount() {
  drawFindMark();
  const count = findEl("findCount");
  const query = findEl("findQuery").value;
  count.classList.toggle("none", !!query && !find.matches.length);
  count.textContent = !query ? "" : find.matches.length ? `${findFa(find.current + 1)} از ${findFa(find.matches.length)}` : "پیدا نشد";
  for (const id of ["findPrev", "findNext", "findReplace", "findReplaceAll"]) findEl(id).disabled = !find.matches.length;
}

/** Lays the hidden copy of the editor out like the editor itself, text up to `end` with the match wrapped in a span. */
function findMeasure(match) {
  const mirror = findEl("findMirror");
  const style = getComputedStyle(input);
  mirror.style.width = `${input.clientWidth}px`;
  for (const prop of ["font", "lineHeight", "padding", "letterSpacing", "wordSpacing", "tabSize", "direction"]) mirror.style[prop] = style[prop];
  const mark = document.createElement("span");
  mark.textContent = input.value.slice(match.start, match.end);
  mirror.replaceChildren(input.value.slice(0, match.start), mark, input.value.slice(match.end, match.end + 200));
  return { mirror, mark };
}

/** Draws the highlight over the current match, following the editor's scroll. */
function drawFindMark() {
  const layer = findEl("findMark");
  const match = find.matches[find.current];
  layer.replaceChildren();
  if (!findOpen() || !match) return;
  const { mirror, mark } = findMeasure(match);
  const origin = mirror.getBoundingClientRect();
  const left = input.offsetLeft + input.clientLeft, top = input.offsetTop + input.clientTop;
  for (const rect of mark.getClientRects()) {
    const box = document.createElement("span");
    box.style.cssText = `left:${left + rect.left - origin.left}px;top:${top + rect.top - origin.top - input.scrollTop}px;width:${rect.width}px;height:${rect.height}px`;
    layer.append(box);
  }
  // Keep the boxes inside the editor's visible area.
  layer.style.clipPath = `inset(${top}px ${layer.clientWidth - left - input.clientWidth}px ${layer.clientHeight - top - input.clientHeight}px ${left}px)`;
  mirror.replaceChildren();
}

/** Selects the current match in the editor, scrolls it to the middle and returns focus to `back`. */
function selectFindMatch(back = findEl("findQuery")) {
  const match = find.matches[find.current];
  if (!match) return;
  input.focus({ preventScroll: true });
  input.setSelectionRange(match.start, match.end);
  const { mirror, mark } = findMeasure(match);
  input.scrollTop = Math.max(0, mark.offsetTop - input.clientHeight / 2);
  mirror.replaceChildren();
  const box = input.getBoundingClientRect();
  if (box.top < 0 || box.top > innerHeight - 120) input.scrollIntoView({ block: "center" });
  back?.focus({ preventScroll: true });
  drawFindMark();
}

function stepFind(direction) {
  if (!find.matches.length) refreshFind();
  if (!find.matches.length) return;
  find.current = (find.current + direction + find.matches.length) % find.matches.length;
  showFindCount();
  selectFindMatch();
}

/** Replaces the editor's current selection with `text` as one undoable edit. */
function findInsert(start, end, text) {
  input.focus({ preventScroll: true });
  input.setSelectionRange(start, end);
  if (!document.execCommand("insertText", false, text)) {
    input.setRangeText(text, start, end, "end");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
}

function replaceFindMatch() {
  const match = find.matches[find.current];
  if (!match) return;
  const replacement = findEl("findWith").value;
  // Already written the right way (e.g. «می‌روم» when fixing «میروم»): just move on.
  if (input.value.slice(match.start, match.end) !== replacement) findInsert(match.start, match.end, replacement);
  refreshFind(match.start + replacement.length);
  if (find.matches.length) selectFindMatch(findEl("findWith"));
  else findEl("findWith").focus();
}

function replaceAllFind() {
  refreshFind();
  if (!find.matches.length) return;
  const replacement = findEl("findWith").value;
  // Matches already written as the replacement are left alone and not counted.
  const changing = find.matches.filter(match => input.value.slice(match.start, match.end) !== replacement);
  if (!changing.length) { libraryToast("همهٔ موارد از قبل همین‌طور نوشته شده‌اند."); return; }
  let text = "", last = 0;
  for (const match of changing) { text += input.value.slice(last, match.start) + replacement; last = match.end; }
  text += input.value.slice(last);
  findInsert(0, input.value.length, text);
  input.setSelectionRange(0, 0);
  refreshFind(0);
  libraryToast(`${findFa(changing.length)} مورد جایگزین شد.`);
  findEl("findWith").focus();
}

// --- wiring ---

findEl("findQuery").addEventListener("input", () => { refreshFind(input.selectionStart); if (find.matches.length) selectFindMatch(); });
findEl("findCase").addEventListener("change", () => { refreshFind(input.selectionStart); findEl("findQuery").focus(); });
findEl("findQuery").addEventListener("keydown", event => {
  if (event.key === "Enter") { event.preventDefault(); stepFind(event.shiftKey ? -1 : 1); }
});
findEl("findWith").addEventListener("keydown", event => {
  if (event.key === "Enter") { event.preventDefault(); if (event.ctrlKey || event.metaKey) replaceAllFind(); else replaceFindMatch(); }
});
findEl("findBar").addEventListener("keydown", event => {
  if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); closeFind(); }
});
input.addEventListener("scroll", drawFindMark);
window.addEventListener("resize", drawFindMark);
// Typing in the editor while the bar is open keeps the count right.
input.addEventListener("input", () => { if (findOpen()) refreshFind(input.selectionStart); });
// Ctrl/⌘+F inside the editor (or the bar) opens this bar instead of the browser's.
document.addEventListener("keydown", event => {
  if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.code !== "KeyF") return;
  if (document.activeElement !== input && !findEl("findBar").contains(document.activeElement)) return;
  event.preventDefault();
  openFind();
});
