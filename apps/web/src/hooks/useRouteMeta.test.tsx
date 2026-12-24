import { cleanup, render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import { useRouteMeta } from "./useRouteMeta";

function Probe() {
  useRouteMeta();
  return null;
}

function visit(path: string): string | null | undefined {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Probe />
    </MemoryRouter>,
  );
  return document.querySelector('link[rel="canonical"]')?.getAttribute("href");
}

describe("useRouteMeta", () => {
  afterEach(() => {
    cleanup();
    document.head.innerHTML = "";
  });

  it("gives a listed route its own title and canonical URL", () => {
    expect(visit("/opportunities/")).toBe("https://app-idea-miner.elizabethannstein.com/opportunities");
    expect(document.title).toBe("Opportunity Scores - App-Idea Miner");
  });

  it("points a detail page at itself, not at the home page", () => {
    expect(visit("/clusters/42")).toBe("https://app-idea-miner.elizabethannstein.com/clusters/42");
  });

  it("uses the site root for the home page", () => {
    expect(visit("/")).toBe("https://app-idea-miner.elizabethannstein.com/");
  });
});
