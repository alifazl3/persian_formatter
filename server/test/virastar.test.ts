import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { test } from "node:test";
import { createContext, runInContext } from "node:vm";

const context = createContext({});
runInContext(readFileSync(resolve(__dirname, "../../virastar.js"), "utf8"), context);
const clean = (text: string) => runInContext(`persianCleanup(${JSON.stringify(text)})`, context) as { text: string; changes: Record<string, number>; total: number };
const Z = "‌";

test("Arabic letters and digits become Persian", () => {
  assert.equal(clean("علي يك كتاب ٣ دارد").text, "علی یک کتاب ۳ دارد");
});

test("half-spaces after می/نمی and before plural and comparative suffixes", () => {
  assert.equal(clean("ما می رویم و نمی دانیم").text, `ما می${Z}رویم و نمی${Z}دانیم`);
  assert.equal(clean("کتاب ها و بزرگ تر و بهترین ترین").text, `کتاب${Z}ها و بزرگ${Z}تر و بهترین${Z}ترین`);
  assert.equal(clean("کمی بیشتر").text, "کمی بیشتر", "می inside a word is not a prefix");
});

test("punctuation spacing and Latin punctuation between Persian words", () => {
  assert.equal(clean("سلام , خوبی ?").text, "سلام، خوبی؟");
  assert.equal(clean("تمام شد .").text, "تمام شد.");
  assert.equal(clean("اول،دوم؛سوم").text, "اول، دوم؛ سوم");
});

test("code, inline code, math and links are untouched", () => {
  const code = "```\nvar ي = 'می رود'\n```";
  assert.equal(clean(code).text, code);
  assert.equal(clean("دستور `ls -la , ?` را بزن").text, "دستور `ls -la , ?` را بزن");
  assert.equal(clean("فرمول $a , b$ و لینک https://x.ir/می رود").text, "فرمول $a , b$ و لینک https://x.ir/می رود");
});

test("Latin text is never changed", () => {
  const latin = "Hello , world ? I am  here. version 2.1, ok";
  assert.equal(clean(latin).text, latin);
  assert.equal(clean(latin).total, 0);
});

test("changes are counted by kind and clean text is stable", () => {
  const result = clean("علي می رود , کتاب ها");
  assert.equal(result.changes.arabic, 1);
  assert.equal(result.changes.zwnj, 2);
  assert.equal(result.changes.punctuation, 1);
  assert.equal(clean(result.text).total, 0, "running twice changes nothing more");
});

// JSON round trip: objects made inside the vm context have another prototype.
const digits = (text: string, to: "fa" | "en") => JSON.parse(runInContext(`JSON.stringify(convertDigits(${JSON.stringify(text)}, ${JSON.stringify(to)}))`, context)) as { text: string; count: number };

test("digits to Persian: Persian text, dates and list numbers", () => {
  assert.deepEqual(digits("سال 1404 و ساعت 10:30", "fa"), { text: "سال ۱۴۰۴ و ساعت ۱۰:۳۰", count: 3 });
  assert.equal(digits("1. اول\n2. دوم", "fa").text, "۱. اول\n۲. دوم");
  assert.equal(digits("تاریخ 1404/09/19", "fa").text, "تاریخ ۱۴۰۴/۰۹/۱۹");
});

test("digits to Persian: numbers that belong to Latin text stay", () => {
  assert.equal(digits("ویروس COVID-19 و H2O و v2.0", "fa").text, "ویروس COVID-19 و H2O و v2.0");
  assert.equal(digits("گوشی iPhone 15 را خرید و 3 تا", "fa").text, "گوشی iPhone 15 را خرید و ۳ تا");
});

test("digits to English: Persian and Arabic digits", () => {
  assert.deepEqual(digits("سال ۱۴۰۴ و ٣ کتاب", "en"), { text: "سال 1404 و 3 کتاب", count: 2 });
});

test("digits: code, math and links are untouched", () => {
  const text = "عدد 12 و `x = 34` و $5+6$ و https://x.ir/page/78 و ```\n90\n```";
  assert.equal(digits(text, "fa").text, "عدد ۱۲ و `x = 34` و $5+6$ و https://x.ir/page/78 و ```\n90\n```");
  assert.equal(digits("عدد ۱۲ و `۳۴`", "en").text, "عدد 12 و `۳۴`");
});

test("digits: nothing to convert", () => {
  assert.deepEqual(digits("فقط متن", "fa"), { text: "فقط متن", count: 0 });
});
