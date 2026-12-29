import { describe, expect, it } from "vitest";

import { safeHttpUrl } from "./safeUrl";

describe("safeHttpUrl", () => {
  it.each(["https://example.com/a?b=1", "http://example.com"])("keeps %s", (url) => {
    expect(safeHttpUrl(url)).toBe(url);
  });

  it.each([
    "javascript:alert(1)",
    " JavaScript:alert(1)",
    "java\nscript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "/relative",
    "",
    null,
    undefined,
  ])("drops %s", (url) => {
    expect(safeHttpUrl(url)).toBeUndefined();
  });
});
