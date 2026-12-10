import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { test } from "node:test";
import { createContext, runInContext } from "node:vm";

// Only the parsing half of log.js; the view half needs a DOM.
const context = createContext({});
runInContext(readFileSync(resolve(__dirname, "../../log.js"), "utf8").split("// --- view ---")[0], context);
const call = (expr: string) => JSON.parse(runInContext(`JSON.stringify(${expr})`, context));
const parse = (text: string) => call(`parseLogText(${JSON.stringify(text)})`);
const matches = (text: string, query: string) => call(`parseLogText(${JSON.stringify(text)}).filter(e => logMatches(e, parseLogQuery(${JSON.stringify(query)}))).length`);

const lines = [
  '{"level":"info","method":"GET","path":"/api/healthz","status":200,"latency_ms":0.05,"time":"2026-12-10T18:24:23Z","message":"HTTP REQUEST"}',
  '{"level":"error","method":"GET","path":"/api/v1/users/me/quota","status":500,"latency_ms":17.2,"time":"2026-12-10T18:24:56Z","message":"HTTP REQUEST"}',
  '{"level":"info","method":"POST","path":"/api/v1/calls","status":201,"latency_ms":4.2,"time":"2026-12-10T18:25:02Z","message":"HTTP REQUEST"}',
].join("\n");

test("one JSON object per line, with no array or commas, becomes one entry each", () => {
  const entries = parse(lines);
  assert.equal(entries.length, 3);
  assert.equal(entries[1].data.status, 500);
  assert.equal(entries[1].level, "error");
  assert.equal(entries[0].time, "2026-12-10T18:24:23Z");
  assert.equal(entries[0].message, "HTTP REQUEST");
});

test("glued, pretty-printed, array-wrapped and comma-separated objects all parse", () => {
  assert.equal(parse('{"a":1}{"a":2} {"a":3}').length, 3);
  assert.equal(parse('{\n  "a": 1,\n  "b": {"c": "}"}\n}\n{"a":2}').length, 2);
  assert.equal(parse('[{"a":1},{"a":2}]').length, 2);
  assert.equal(parse('{"a":1},\n{"a":2},').length, 2);
});

test("prefixes before the JSON are kept, plain lines stay as text", () => {
  const entries = parse('2026-12-10T18:24:23Z stdout F {"msg":"hi","level":30}\npanic: something ERROR broke\n\n{not json}');
  assert.equal(entries.length, 3);
  assert.equal(entries[0].prefix, "2026-12-10T18:24:23Z stdout F");
  assert.equal(entries[0].level, "info");
  assert.equal(entries[1].data, null);
  assert.equal(entries[1].level, "error");
  assert.equal(entries[2].raw, "{not json}");
});

test("search: words, fields, comparisons and exclusions", () => {
  assert.equal(matches(lines, "quota"), 1);
  assert.equal(matches(lines, "status>=500"), 1);
  assert.equal(matches(lines, "status<300"), 2);
  assert.equal(matches(lines, "level:err"), 1);
  assert.equal(matches(lines, "level=info -healthz"), 1);
  assert.equal(matches(lines, "method!=GET"), 1);
  assert.equal(matches(lines, 'message="HTTP REQUEST"'), 3);
  assert.equal(matches(lines, "missing=1"), 0);
});

test("columns put time and level first and constant fields last; key colours are stable", () => {
  const columns = call(`logColumns(parseLogText(${JSON.stringify(lines)}))`);
  assert.deepEqual(columns.slice(0, 2), ["time", "level"]);
  assert.deepEqual(columns.slice(-1), ["message"]);
  assert.equal(call('logKeyHue("trace_id")'), call('logKeyHue("trace_id")'));
  assert.notEqual(call('logKeyHue("trace_id")'), call('logKeyHue("path")'));
});
