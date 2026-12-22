/* HTML in the output. A whole HTML text (a pasted page, an opened .html
   file, a bare HTML fragment) or a ```html block shows as the page it
   describes, next to its source. The page is drawn in a sandboxed frame:
   no scripts, forms, pop-ups or navigation of this page, because shared
   links show other people's HTML to whoever opens them. */

// --- detection and frame document (no DOM; exercised by server/test/htmlview.test.ts) ---

const HTML_TAGS = new Set(("a abbr address article aside audio b bdi bdo blockquote body br button caption center cite code col colgroup " +
  "dd del details dfn div dl dt em fieldset figcaption figure font footer form h1 h2 h3 h4 h5 h6 head header hr html i img input " +
  "ins kbd label legend li main mark meta nav noscript ol optgroup option p picture pre q s section select small source span " +
  "strong style sub summary sup table tbody td template textarea tfoot th thead time title tr u ul video link").split(" "));

/**
 * True when the whole text is HTML: a document (doctype or <html>), or a
 * fragment that starts with a known HTML tag, ends with a tag and closes at
 * least one element. Markdown with a little inline HTML is not taken.
 */
function looksLikeHtml(text) {
  const source = String(text || "").trim();
  if (!source.startsWith("<")) return false;
  const head = source.replace(/^(?:<!--[\s\S]*?-->\s*)+/, "");
  if (/^<!doctype\s+html[\s>]/i.test(head) || /^<html[\s>]/i.test(head)) return true;
  const first = head.match(/^<([a-z][a-z0-9]*)[\s/>]/i);
  if (!first || !HTML_TAGS.has(first[1].toLowerCase())) return false;
  if (!/>$/.test(source) || /^```/m.test(source)) return false;
  const closed = [...source.matchAll(/<\/([a-z][a-z0-9]*)\s*>/gi)].some(match => HTML_TAGS.has(match[1].toLowerCase()));
  return closed;
}

/* What the framed page may load: pictures, styles, fonts and media over
   https. No scripts, no frames, no fetches; forms have nowhere to go. */
const HTML_FRAME_CSP = "default-src 'none'; img-src https: data: blob:; style-src 'unsafe-inline' https:; font-src https: data:; media-src https: data:; form-action 'none'";
const HTML_FONT_CSS = "https://cdn.jsdelivr.net/npm/vazirmatn@33.0.3/Vazirmatn-Variable-font-face.css";

/**
 * The document the frame shows. A full page keeps its own look (on white,
 * as its author expects); a fragment gets the app's font and theme colours.
 * Either way the security policy goes first in <head>.
 */
function htmlFrameDocument(source, theme = {}) {
  const meta = `<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${HTML_FRAME_CSP}"><meta name="referrer" content="no-referrer">`;
  const text = String(source || "");
  const isPage = /<html[\s>]/i.test(text) || /<!doctype\s+html/i.test(text) || /<(head|body)[\s>]/i.test(text);
  if (!isPage) {
    const color = theme.text || "#111";
    const link = theme.link || "#1d64c2";
    const style = `<style>body{margin:0;padding:16px 18px;font-family:Vazirmatn,ui-sans-serif,system-ui,sans-serif;font-size:16px;line-height:1.9;color:${color};background:transparent;overflow-wrap:anywhere}a{color:${link}}img,video{max-width:100%;height:auto}table{border-collapse:collapse}td,th{border:1px solid color-mix(in srgb,${color} 25%,transparent);padding:6px 10px}pre{white-space:pre-wrap}</style>`;
    return `<!doctype html><html dir="auto"><head>${meta}<link rel="stylesheet" href="${HTML_FONT_CSS}">${style}</head><body>${text}</body></html>`;
  }
  // Put the policy at the top of <head>, keeping the doctype first.
  const page = text.replace(/<html(?![^>]*\sdir=)([\s>])/i, '<html dir="auto"$1');
  const headAt = page.match(/<head(\s[^>]*)?>/i);
  if (headAt) return page.slice(0, headAt.index + headAt[0].length) + meta + page.slice(headAt.index + headAt[0].length);
  const htmlAt = page.match(/<html(\s[^>]*)?>/i);
  if (htmlAt) return `${page.slice(0, htmlAt.index + htmlAt[0].length)}<head>${meta}</head>${page.slice(htmlAt.index + htmlAt[0].length)}`;
  const doctype = page.match(/^\s*(?:<!--[\s\S]*?-->\s*)*<!doctype[^>]*>/i);
  if (doctype) return `${doctype[0]}<head>${meta}</head>${page.slice(doctype[0].length)}`;
  return `<head>${meta}</head>${page}`;
}

/** A tab title for an HTML text: its <title>, else its first heading, else its first words. */
function htmlTitle(source) {
  const strip = value => value.replace(/<[^>]*>/g, " ").replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/\s+/g, " ").trim();
  const title = source.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
  if (title && strip(title[1])) return strip(title[1]);
  const heading = source.match(/<h[1-6][^>]*>([\s\S]*?)<\/h[1-6]>/i);
  if (heading && strip(heading[1])) return strip(heading[1]);
  return strip(source.replace(/<(script|style|head)[\s\S]*?<\/\1>/gi, " "));
}

// --- view ---

const HTML_EYE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>';
const HTML_CODE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>';

/** The block's markup; the frame gets its document in mountHtmlViews. */
function renderHtmlBlock(source, whole = false) {
  return `
    <div class="block">
      <div class="html-view" data-mode="view"${whole ? " data-whole" : ""} data-src="${escapeAttr(source)}" contenteditable="false">
        <div class="html-view-bar">
          <span class="html-view-label">HTML</span>
          <span class="html-view-note">نمایش امن؛ اسکریپت‌ها اجرا نمی‌شوند</span>
          <div class="html-view-modes" role="group" aria-label="نمایش HTML">
            <button type="button" data-html-mode="view" aria-pressed="true">${HTML_EYE}<span>نمایش</span></button>
            <button type="button" data-html-mode="code" aria-pressed="false">${HTML_CODE}<span>کد</span></button>
          </div>
        </div>
        <iframe class="html-view-frame" sandbox="allow-same-origin" referrerpolicy="no-referrer" title="نمایش HTML"></iframe>
        <pre class="code" data-lang="html" hidden><span class="lang"></span>${CODE_COPY_BTN}<code>${escapeHtml(source)}</code></pre>
      </div>
    </div>`;
}

function htmlThemeColors() {
  const style = getComputedStyle(document.documentElement);
  const theme = document.documentElement.getAttribute("data-theme") || "dark";
  return { text: style.getPropertyValue("--text").trim(), link: style.getPropertyValue("--accent").trim(), dark: !["light", "reading"].includes(theme) };
}

/** Grows the frame to its page, so the output scrolls as one. */
function fitHtmlFrame(frame) {
  const doc = frame.contentDocument;
  if (!doc?.documentElement) return;
  // The content's own height, not the frame's: scrollHeight never shrinks below the frame.
  const body = doc.body;
  const bodyBottom = body ? body.getBoundingClientRect().bottom + (parseFloat(doc.defaultView.getComputedStyle(body).marginBottom) || 0) : 0;
  const height = Math.ceil(Math.max(doc.documentElement.getBoundingClientRect().height, bodyBottom));
  frame.style.height = `${Math.min(Math.max(height, 60), 20000)}px`;
}

function htmlFrameLoaded(frame) {
  const doc = frame.contentDocument;
  if (!doc) return;
  fitHtmlFrame(frame);
  frame.htmlObserver?.disconnect();
  if (window.ResizeObserver && doc.documentElement) {
    frame.htmlObserver = new ResizeObserver(() => fitHtmlFrame(frame));
    frame.htmlObserver.observe(doc.documentElement);
    if (doc.body) frame.htmlObserver.observe(doc.body);
  }
  // Links open in a new browser tab, never inside the frame or over this page.
  doc.addEventListener("click", event => {
    const link = event.target.closest?.("a[href]");
    if (!link) return;
    event.preventDefault();
    const href = link.getAttribute("href") || "";
    if (href.startsWith("#")) { doc.getElementById(href.slice(1))?.scrollIntoView(); return; }
    let url;
    try { url = new URL(href); } catch (_) { return; }
    if (url.protocol === "https:" || url.protocol === "http:" || url.protocol === "mailto:") window.open(url.href, "_blank", "noopener,noreferrer");
  });
  doc.addEventListener("submit", event => event.preventDefault());
}

/** Fills every new HTML frame in the output; `force` redraws them (theme change). */
function mountHtmlViews(force = false) {
  const views = document.querySelectorAll("#preview .html-view");
  if (!views.length) return;
  const theme = htmlThemeColors();
  for (const view of views) {
    const frame = view.querySelector(".html-view-frame");
    if (frame.dataset.mounted && !force) continue;
    frame.dataset.mounted = "1";
    const whole = /<html[\s>]|<!doctype\s+html|<(head|body)[\s>]/i.test(view.dataset.src);
    frame.classList.toggle("page", whole);
    frame.addEventListener("load", () => htmlFrameLoaded(frame));
    frame.srcdoc = htmlFrameDocument(view.dataset.src, theme);
  }
}

function setHtmlViewMode(view, mode) {
  view.dataset.mode = mode;
  view.querySelector(".html-view-frame").hidden = mode !== "view";
  view.querySelector("pre.code").hidden = mode !== "code";
  for (const button of view.querySelectorAll("[data-html-mode]")) button.setAttribute("aria-pressed", String(button.dataset.htmlMode === mode));
  if (mode === "view") fitHtmlFrame(view.querySelector(".html-view-frame"));
}

document.addEventListener("click", event => {
  const button = event.target.closest?.(".html-view [data-html-mode]");
  if (button) setHtmlViewMode(button.closest(".html-view"), button.dataset.htmlMode);
});
