import { describe, expect, it } from "vitest";

import {
  classMarksPath,
  defaultTerm,
  formatScore,
  parseScore,
  parseWeight,
  percent,
  subjectMarksPath,
  weighting,
} from "./assessments";
import { formatResult, gradeFor, wholePercent, type Scale } from "./grading";
import { commentProblem, MAX_COMMENT_LENGTH } from "./report-cards";

// Scores and grades shown while a teacher types. The API decides the real
// grade; these must agree with backend/app/grading.py so the page never
// shows one grade and saves another.

describe("parseScore", () => {
  it.each([
    ["", null],
    ["  ", null],
    ["12", 12],
    [" 12.5 ", 12.5],
    ["0", 0],
    ["50", 50],
  ])("reads %j as %j", (text, expected) => {
    expect(parseScore(text, 50)).toBe(expected);
  });

  it.each(["12.55", "-1", "1,5", "abc", ".5", "12."])("refuses %j", (text) => {
    expect(parseScore(text, 50)).toEqual({
      error: "Use a number with at most one decimal place, such as 12 or 12.5.",
    });
  });

  it("refuses scores above the maximum", () => {
    expect(parseScore("50.1", 50)).toEqual({ error: "The highest score is 50." });
  });
});

describe("scores as people read them", () => {
  it("formats scores and percentages", () => {
    expect(formatScore(12)).toBe("12");
    expect(formatScore(12.5)).toBe("12.5");
    expect(percent(25, 50)).toBe("50%");
    expect(percent(1, 3)).toBe("33%");
  });
});

describe("parseWeight and weighting", () => {
  it("reads weights from 1 to 100, or none", () => {
    expect(parseWeight("")).toBeNull();
    expect(parseWeight(" 40 ")).toBe(40);
    for (const bad of ["0", "101", "12.5", "-3", "x"]) {
      expect(parseWeight(bad)).toEqual({
        error: "A weight is a whole number from 1 to 100, or left empty.",
      });
    }
  });

  it("weights a term only when every assessment has a weight and they make 100", () => {
    expect(weighting([{ weight: 40 }, { weight: 60 }])).toEqual({
      weighted: true,
      total: 100,
      any: true,
    });
    expect(weighting([{ weight: 40 }, { weight: 50 }]).weighted).toBe(false);
    expect(weighting([{ weight: 100 }, { weight: null }])).toEqual({
      weighted: false,
      total: 100,
      any: true,
    });
    expect(weighting([])).toEqual({ weighted: false, total: 0, any: false });
  });
});

describe("defaultTerm", () => {
  const terms = [
    { number: 1, starts_on: "2027-01-06", ends_on: "2027-04-02" },
    { number: 2, starts_on: "2027-04-26", ends_on: "2027-07-30" },
    { number: 3, starts_on: "2027-08-23", ends_on: "2027-10-29" },
  ] as Parameters<typeof defaultTerm>[0];

  it("prefers the term containing today", () => {
    expect(defaultTerm(terms, "2027-05-01")).toBe(2);
    expect(defaultTerm(terms, "2027-04-26")).toBe(2);
  });

  it("falls back to the last term that has started, then the first", () => {
    expect(defaultTerm(terms, "2027-04-10")).toBe(1);
    expect(defaultTerm(terms, "2027-12-01")).toBe(3);
    expect(defaultTerm(terms, "2026-12-01")).toBe(1);
    expect(defaultTerm([], "2027-01-01")).toBeNull();
  });
});

describe("grades", () => {
  const kcse: Scale = {
    kind: "kcse",
    bands: [
      { grade: "A", min_percent: 80, points: 12 },
      { grade: "B", min_percent: 60, points: 9 },
      { grade: "C", min_percent: 40, points: 6 },
      { grade: "E", min_percent: 0, points: 1 },
    ],
  };

  it("rounds halves up, exactly, as the server does", () => {
    // 39.5% would round down with floating-point division done naively.
    expect(wholePercent(39.5, 100)).toBe(40);
    expect(wholePercent(15.8, 40)).toBe(40); // 39.5%
    expect(wholePercent(15.7, 40)).toBe(39); // 39.25%
    expect(wholePercent(0, 50)).toBe(0);
    expect(wholePercent(50, 50)).toBe(100);
  });

  it("gives the first band whose minimum the percentage reaches", () => {
    expect(gradeFor(80, 100, kcse)).toEqual({ percent: 80, grade: "A", points: 12 });
    expect(gradeFor(79.4, 100, kcse).grade).toBe("B");
    expect(gradeFor(15.8, 40, kcse).grade).toBe("C");
    expect(gradeFor(0, 100, kcse).grade).toBe("E");
    expect(formatResult(gradeFor(80, 100, kcse))).toBe("80% A");
  });
});

describe("paths with an optional term", () => {
  it("adds ?term= only when a term is given", () => {
    expect(classMarksPath("c1")).toBe("/classes/c1/marks");
    expect(classMarksPath("c1", 2)).toBe("/classes/c1/marks?term=2");
    expect(subjectMarksPath("c1", "s1", 3)).toBe("/classes/c1/subjects/s1/marks?term=3");
  });
});

describe("commentProblem", () => {
  it("allows empty comments (they clear the comment) and normal ones", () => {
    expect(commentProblem("")).toBeNull();
    expect(commentProblem("Works hard.")).toBeNull();
  });

  it("refuses comments of only spaces", () => {
    expect(commentProblem("  \n ")).toBe(
      "A comment cannot be only spaces. Leave it empty to clear it.",
    );
  });

  it("counts Windows line endings as one character, as the API does", () => {
    // 750 characters as typed, 499 once each "\r\n" counts as one and the
    // last line break is trimmed.
    const text = "a\r\n".repeat(MAX_COMMENT_LENGTH / 2);
    expect(text.length).toBeGreaterThan(MAX_COMMENT_LENGTH);
    expect(commentProblem(text)).toBeNull();
    expect(commentProblem("x".repeat(MAX_COMMENT_LENGTH + 1))).toBe(
      `A comment can be at most ${MAX_COMMENT_LENGTH} characters (this one has ${MAX_COMMENT_LENGTH + 1}).`,
    );
  });
});
