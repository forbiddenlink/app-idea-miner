import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import ErrorBoundary from "./ErrorBoundary";

const Broken = () => {
  throw new Error("boom");
};

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.restoreAllMocks();
});

it("shows the next page after a crash when the reset key changes", () => {
  const { rerender } = render(
    <ErrorBoundary resetKey="/broken">
      <Broken />
    </ErrorBoundary>,
  );
  expect(screen.queryByText("Working page")).toBeNull();

  rerender(
    <ErrorBoundary resetKey="/ok">
      <p>Working page</p>
    </ErrorBoundary>,
  );
  expect(screen.getByText("Working page")).toBeInTheDocument();
});
