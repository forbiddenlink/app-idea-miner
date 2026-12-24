import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { StrictMode } from "react";
import { BrowserRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/services/api";
import ResetPassword from "./ResetPassword";

const reset = vi.spyOn(apiClient, "resetPassword");

function rejectWith(status: number, detail: unknown) {
  return new AxiosError("Request failed", "ERR", undefined, undefined, {
    status,
    data: { detail },
  } as AxiosResponse);
}

// A real BrowserRouter, so the address bar itself can be checked.
function open(path: string) {
  globalThis.history.replaceState(null, "", path);
  render(
    <StrictMode>
      <BrowserRouter>
        <ResetPassword />
      </BrowserRouter>
    </StrictMode>,
  );
}

function submit(password: string) {
  fireEvent.change(screen.getByLabelText("New password"), {
    target: { value: password },
  });
  fireEvent.click(screen.getByRole("button", { name: "Change password" }));
}

describe("ResetPassword", () => {
  beforeEach(() => {
    reset.mockReset();
    reset.mockResolvedValue(undefined);
  });

  it("takes the token out of the address bar and still submits it", async () => {
    open("/reset-password#token=aaa.bbb.ccc");
    await waitFor(() => expect(globalThis.location.hash).toBe(""));
    expect(globalThis.location.href).not.toContain("aaa");

    submit("password123");
    expect(await screen.findByText(/Your password was changed/)).toBeInTheDocument();
    expect(reset).toHaveBeenCalledWith("aaa.bbb.ccc", "password123");
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/login",
    );
  });

  it("offers a new link when the token is missing", () => {
    open("/reset-password");
    expect(screen.getByRole("alert")).toHaveTextContent("invalid or has expired");
    expect(screen.getByRole("link", { name: "Request a new link" })).toHaveAttribute(
      "href",
      "/forgot-password",
    );
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
  });

  it("offers a new link when the server refuses the token", async () => {
    reset.mockRejectedValue(rejectWith(400, "This reset link is invalid or has expired"));
    open("/reset-password#token=old");
    submit("password123");
    expect(
      await screen.findByRole("link", { name: "Request a new link" }),
    ).toBeInTheDocument();
  });

  it("keeps the form and the token after a password rule error", async () => {
    reset.mockRejectedValueOnce(
      rejectWith(422, [
        { msg: "Value error, Password must be at least 8 characters" },
      ]),
    );
    open("/reset-password#token=good");
    submit("short");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Password must be at least 8 characters",
    );
    submit("password123");
    expect(await screen.findByText(/Your password was changed/)).toBeInTheDocument();
    expect(reset).toHaveBeenLastCalledWith("good", "password123");
  });

  it("accepts a second link opened in the same tab", async () => {
    open("/reset-password");
    act(() => {
      globalThis.location.hash = "#token=fresh";
    });
    expect(await screen.findByLabelText("New password")).toBeInTheDocument();
    await waitFor(() => expect(globalThis.location.hash).toBe(""));
  });
});
