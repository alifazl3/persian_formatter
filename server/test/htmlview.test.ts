import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { test } from "node:test";
import { createContext, runInContext } from "node:vm";

// Only the detection and frame-document half of htmlview.js; the view half needs a DOM.
const context = createContext({});
runInContext(readFileSync(resolve(__dirname, "../../htmlview.js"), "utf8").split("// --- view ---")[0], context);
const isHtml = (text: string) => runInContext(`looksLikeHtml(${JSON.stringify(text)})`, context) as boolean;
const frame = (text: string) => runInContext(`htmlFrameDocument(${JSON.stringify(text)}, { text: "#eee", link: "#0f0", dark: true })`, context) as string;

test("whole HTML texts are recognised: pages, files with comments, fragments", () => {
  assert.equal(isHtml("<!DOCTYPE html>\n<html><body><h1>سلام</h1></body></html>"), true);
  assert.equal(isHtml("<!-- saved page -->\n<html lang=\"fa\">\n<p>x</p>\n</html>"), true);
  assert.equal(isHtml("<p>سلام <b>دنیا</b></p>\n\n<ul><li>یک</li></ul>"), true);
  assert.equal(isHtml("  <div class=\"card\">\n  <img src=\"a.png\">\n</div>  "), true);
});

test("Markdown, prose and code that merely contain tags are not taken as HTML", () => {
  assert.equal(isHtml("# عنوان\n\n<b>پررنگ</b>"), false);
  assert.equal(isHtml("متن با <b>تگ</b>"), false);
  assert.equal(isHtml("<p align=\"center\">لوگو</p>\n\n## نصب\n\nnpm i"), false);
  assert.equal(isHtml("<Component prop={x} />"), false);
  assert.equal(isHtml("<p>\n```js\nx\n```\n</p>"), false);
  assert.equal(isHtml("<br>"), false);
  assert.equal(isHtml(""), false);
});

test("the frame's security policy is in <head>, ahead of the page's own content", () => {
  const page = frame("<!DOCTYPE html><html><head><title>t</title><script>alert(1)</script></head><body>x</body></html>");
  assert.match(page, /^<!DOCTYPE html><html dir="auto"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'/);
  assert.ok(page.indexOf("Content-Security-Policy") < page.indexOf("<script>"));
  assert.doesNotMatch(page, /script-src/, "default-src 'none' covers scripts");
  const noHead = frame("<!doctype html><html dir=\"ltr\"><body>x</body></html>");
  assert.match(noHead, /^<!doctype html><html dir="ltr"><head><meta charset/);
  const bodyOnly = frame("<body><p>x</p></body>");
  assert.match(bodyOnly, /^<head><meta charset/);
});

test("fragments get the app's font, theme text colour and automatic direction", () => {
  const doc = frame("<p>سلام</p>");
  assert.match(doc, /^<!doctype html><html dir="auto"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy"/);
  assert.match(doc, /color:#eee/);
  assert.match(doc, /<body><p>سلام<\/p><\/body><\/html>$/);
});

test("HTML tab titles come from <title>, a heading or the text", () => {
  const title = (text: string) => runInContext(`htmlTitle(${JSON.stringify(text)})`, context) as string;
  assert.equal(title("<!DOCTYPE html><html><head><title> صفحهٔ من </title></head><body><h1>x</h1></body></html>"), "صفحهٔ من");
  assert.equal(title("<div><h2>عنوان <b>اصلی</b></h2><p>x</p></div>"), "عنوان اصلی");
  assert.equal(title("<style>p{}</style><p>سلام &amp; خداحافظ</p>"), "سلام & خداحافظ");
});
