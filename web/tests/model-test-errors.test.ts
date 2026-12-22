import assert from "node:assert/strict";
import test from "node:test";

import { formatModelTestError } from "../lib/model-test-errors";

const RAW = "[custom] Error: {'message': 'Incorrect API key provided.', 'type': 'invalid_request_error', 'code': 'invalid_api_key'}";

test("maps raw provider auth dictionaries to clear Chinese guidance", () => {
  for (const options of [{ zh: true }, { zh: true, code: "invalid_api_key" }, { zh: true, status: 401 }]) {
    const text = formatModelTestError(RAW, options);
    assert.match(text, /密钥/);
    assert.match(text, /重新测试/);
    assert.doesNotMatch(text, /Incorrect API key/);
    assert.doesNotMatch(text, /invalid_request_error/);
    assert.doesNotMatch(text, /\[custom\]/);
  }
});

test("maps 403, 404, timeout and 5xx failures to stable learner copy", () => {
  const cases: [unknown, { code?: string; status?: number; zh?: boolean }, RegExp, RegExp][] = [
    ["forbidden", { status: 403, zh: true }, /权限/, /Forbidden/],
    ["HTTP 404 not found", { status: 404, zh: true }, /找不到/, /HTTP 404/],
    ["request timed out", { zh: true }, /超时/, /timed out/],
    ["Error code: 503 - overloaded", { status: 503, zh: true }, /暂时不可用/, /overloaded/],
    ["rate limit exceeded", { code: "rate_limited", zh: true }, /限流/, /rate limit exceeded/],
    ["exceeded your current quota", { code: "quota_exceeded", zh: true }, /额度/, /quota/],
    [RAW, { zh: false }, /credentials/, /Incorrect API key/],
  ];
  for (const [raw, options, expected, forbidden] of cases) {
    const text = formatModelTestError(raw, options);
    assert.match(text, expected);
    assert.doesNotMatch(text, forbidden);
  }
});

test("never echoes unknown raw text back to the learner", () => {
  const text = formatModelTestError('{"weird":"provider stack trace"}', { zh: true });
  assert.match(text, /连接测试没有通过/);
  assert.doesNotMatch(text, /provider stack trace/);
  assert.match(formatModelTestError(undefined, { zh: false }), /connection test did not pass/);
});
