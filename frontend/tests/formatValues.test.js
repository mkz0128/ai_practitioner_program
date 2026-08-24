import test from "node:test";
import assert from "node:assert/strict";

import { formatChartValue, formatTableValue } from "../src/utils/formatValues.js";

test("year values never use thousands separators", () => {
  assert.equal(formatTableValue(2021, { type: "year" }), "2021");
});

test("percentage values always include a percent sign", () => {
  assert.equal(formatTableValue(81.24, { type: "percent" }), "81.24%");
  assert.equal(formatChartValue(81.24, "0.00%"), "81.24%");
});

test("RMB table values have a stable currency prefix", () => {
  assert.equal(formatTableValue(500000000, { type: "rmb" }), "RMB 500,000,000");
});
