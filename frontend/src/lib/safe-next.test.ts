import { describe, expect, it } from "vitest";

import { safeNext } from "./safe-next";

// After logging in, people go back to `next`. Only paths on this site may
// be used, or a link could send them to an attacker's page.
describe("safeNext", () => {
  it.each([
    ["/", "/"],
    ["/students", "/students"],
    ["/classes/abc/attendance?date=2027-02-10", "/classes/abc/attendance?date=2027-02-10"],
    ["/fees?year=1&term=2", "/fees?year=1&term=2"],
  ])("keeps the path %s", (value, expected) => {
    expect(safeNext(value)).toBe(expected);
  });

  it("drops the part after # (it never reaches the server anyway)", () => {
    expect(safeNext("/students#top")).toBe("/students");
  });

  it.each([
    [null],
    [undefined],
    [""],
    ["students"],
    ["https://evil.example/steal"],
    ["//evil.example/steal"],
    ["/\\evil.example"],
    ["javascript:alert(1)"],
    [" /students"],
  ])("refuses %s and goes home instead", (value) => {
    expect(safeNext(value)).toBe("/");
  });

  it("resolves dot segments without leaving the site", () => {
    expect(safeNext("/students/../../../etc")).toBe("/etc");
  });
});
