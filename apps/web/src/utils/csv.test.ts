import { describe, expect, it } from "vitest";

import { toCsvCell } from "./csv";

describe("toCsvCell", () => {
  it.each(["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", "\n=1"])(
    "stops a spreadsheet from running %j",
    (text) => {
      expect(toCsvCell(text)).toBe(`"'${text}"`);
    },
  );

  it("doubles quotes inside a cell", () => {
    expect(toCsvCell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`);
  });

  it("keeps ordinary text, negative numbers and empty values as they are", () => {
    expect(toCsvCell("a = b")).toBe('"a = b"');
    expect(toCsvCell(-0.5)).toBe('"-0.5"');
    expect(toCsvCell(null)).toBe('""');
    expect(toCsvCell(undefined)).toBe('""');
  });
});
