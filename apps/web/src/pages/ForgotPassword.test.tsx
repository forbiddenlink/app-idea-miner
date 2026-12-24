import { fireEvent, render, screen } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/services/api";
import ForgotPassword from "./ForgotPassword";

const request = vi.spyOn(apiClient, "requestPasswordReset");

function submit(email: string) {
  render(
    <MemoryRouter>
      <ForgotPassword />
    </MemoryRouter>,
  );
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: email } });
  fireEvent.click(screen.getByRole("button", { name: "Send reset link" }));
}

describe("ForgotPassword", () => {
  beforeEach(() => {
    request.mockReset();
    request.mockResolvedValue(undefined);
  });

  it("confirms without saying whether the account exists", async () => {
    submit("user@example.com");
    expect(
      await screen.findByText(/If that address has an account/),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/30 minutes/);
    expect(request).toHaveBeenCalledWith("user@example.com");
  });

  it("shows the server's message when the request fails", async () => {
    request.mockRejectedValue(
      new AxiosError("Request failed", "ERR", undefined, undefined, {
        status: 429,
        data: { detail: "Rate limit exceeded: 5 requests per 60 seconds" },
      } as AxiosResponse),
    );
    submit("user@example.com");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Rate limit exceeded",
    );
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it("links back to sign in", () => {
    submit("user@example.com");
    expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute(
      "href",
      "/login",
    );
  });
});
