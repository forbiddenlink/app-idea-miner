// A spreadsheet runs a cell that starts with one of these as a formula.
const FORMULA_PREFIX = /^[=+\-@\t\r\n]/;

/** Quote one CSV cell, and make a spreadsheet show scraped text instead of running it. */
export const toCsvCell = (value: unknown): string => {
  const text = value == null ? "" : String(value);
  const safe =
    typeof value === "string" && FORMULA_PREFIX.test(text) ? `'${text}` : text;
  return `"${safe.replaceAll('"', '""')}"`;
};
