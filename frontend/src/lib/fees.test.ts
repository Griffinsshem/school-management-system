import { describe, expect, it } from "vitest";

import {
  MAX_FEE_AMOUNT,
  billPath,
  describeBalance,
  describeFeesError,
  feesPath,
  formatBalance,
  formatDate,
  formatDayOf,
  formatKes,
  formatReceiptNumber,
  parseAmount,
  payByRange,
  paymentsDayPath,
  termLabel,
} from "./fees";

describe("formatKes", () => {
  it("writes whole shillings with thousands separators", () => {
    expect(formatKes(15000)).toBe("KES 15,000");
    expect(formatKes(1_000_000)).toBe("KES 1,000,000");
    expect(formatKes(0)).toBe("KES 0");
  });

  it("puts the minus sign before KES", () => {
    expect(formatKes(-5000)).toBe("-KES 5,000");
  });
});

describe("parseAmount", () => {
  it.each([
    ["15000", 15000],
    ["15,000", 15000],
    [" 15 000 ", 15000],
    ["1", 1],
    [String(MAX_FEE_AMOUNT), MAX_FEE_AMOUNT],
  ])("reads %j as %d", (text, expected) => {
    expect(parseAmount(text)).toBe(expected);
  });

  it.each([
    ["", "Enter an amount."],
    ["   ", "Enter an amount."],
    ["15000.50", "Enter a whole number of shillings, without cents."],
    ["KES 500", "Enter a whole number of shillings, without cents."],
    ["1e5", "Enter a whole number of shillings, without cents."],
    ["0", "Enter an amount above 0."],
    ["-500", "Enter an amount above 0."],
    [String(MAX_FEE_AMOUNT + 1), "An amount can be at most KES 1,000,000."],
  ])("refuses %j: %s", (text, message) => {
    expect(parseAmount(text)).toBe(message);
  });

  it("accepts negative adjustments only when asked, never 0", () => {
    expect(parseAmount("-5 000", { allowNegative: true })).toBe(-5000);
    expect(parseAmount("0", { allowNegative: true })).toBe("An adjustment cannot be 0.");
    expect(parseAmount(`-${MAX_FEE_AMOUNT + 1}`, { allowNegative: true })).toBe(
      "An amount can be at most KES 1,000,000.",
    );
  });
});

describe("balances", () => {
  it("describes what is owed, paid or overpaid", () => {
    expect(describeBalance(7000)).toBe("KES 7,000 still owed");
    expect(describeBalance(0)).toBe("Fully paid");
    expect(describeBalance(-500)).toBe("Overpaid by KES 500 (credit)");
  });

  it("shows credit in tables without a minus sign", () => {
    expect(formatBalance(7000)).toBe("KES 7,000");
    expect(formatBalance(-500)).toBe("KES 500 credit");
  });
});

describe("dates", () => {
  it("shows calendar dates without a time-zone shift", () => {
    expect(formatDate("2027-02-09")).toBe("9 Feb 2027");
    expect(formatDate("2026-12-31")).toBe("31 Dec 2026");
  });

  it("shows the day of a moment in Kenya time", () => {
    // 22:30 UTC is already the next day in Nairobi (UTC+3).
    expect(formatDayOf("2027-02-09T22:30:00Z")).toBe("10 Feb 2027");
    expect(formatDayOf("2027-02-09T20:59:00Z")).toBe("9 Feb 2027");
  });

  it("allows pay-by dates from 90 days before the term to its last day", () => {
    expect(payByRange({ starts_on: "2027-01-06", ends_on: "2027-04-02" })).toEqual({
      min: "2026-10-08",
      max: "2027-04-02",
    });
  });
});

describe("labels and paths", () => {
  it("pads receipt numbers to six digits", () => {
    expect(formatReceiptNumber(12)).toBe("000012");
    expect(formatReceiptNumber(1234567)).toBe("1234567");
  });

  it("names terms", () => {
    expect(termLabel({ number: 3 }, { name: "2026" })).toBe("Term 3, 2026");
  });

  it("builds addresses, with the query only when needed", () => {
    expect(billPath("b1")).toBe("/fees/bills/b1");
    expect(paymentsDayPath()).toBe("/fees/payments");
    expect(paymentsDayPath("2027-02-09")).toBe("/fees/payments?date=2027-02-09");
    expect(feesPath()).toBe("/fees");
  });
});

describe("describeFeesError", () => {
  const error = { code: "x", message: "Nope.", request_id: "req-1" };

  it("shows expected refusals as they are", () => {
    for (const status of [403, 404, 409]) {
      expect(describeFeesError(status, error)).toBe("Nope.");
    }
  });

  it("joins field messages without pydantic's prefix", () => {
    const invalid = {
      ...error,
      details: [
        { field: "a", message: "Value error, Too big." },
        { field: "b", message: "Too small." },
      ],
    };
    expect(describeFeesError(422, invalid)).toBe("Too big. Too small.");
  });

  it("adds the support reference to unexpected errors", () => {
    expect(describeFeesError(500, error)).toBe("Nope. (Reference: req-1)");
  });
});
