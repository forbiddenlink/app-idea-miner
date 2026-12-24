import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Login from "./Login";

const mockLogin = vi.fn();
const mockRegister = vi.fn();

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({
    login: mockLogin,
    register: mockRegister,
  }),
}));

describe("Login", () => {
  beforeEach(() => {
    mockLogin.mockReset();
    mockRegister.mockReset();
    mockLogin.mockResolvedValue(undefined);
    mockRegister.mockResolvedValue(undefined);
  });

  it("redirects to original destination after successful login", async () => {
    render(
      <MemoryRouter
        initialEntries={[
          {
            pathname: "/login",
            state: { from: { pathname: "/saved" } },
          },
        ]}
      >
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/saved" element={<div>Saved Route</div>} />
          <Route path="/" element={<div>Home Route</div>} />
        </Routes>
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByLabelText(/email/i), {
      target: { value: "user@example.com" },
    });
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => expect(mockLogin).toHaveBeenCalled());
    await waitFor(() =>
      expect(screen.getByText("Saved Route")).toBeInTheDocument(),
    );
  });

  it("redirects to home after register when no redirect state exists", async () => {
    render(
      <MemoryRouter initialEntries={["/login"]}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/" element={<div>Home Route</div>} />
        </Routes>
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole("button", { name: /sign up/i }));
    fireEvent.change(screen.getByLabelText(/email/i), {
      target: { value: "new@example.com" },
    });
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));

    await waitFor(() => expect(mockRegister).toHaveBeenCalled());
    await waitFor(() =>
      expect(screen.getByText("Home Route")).toBeInTheDocument(),
    );
  });

  function rejectWith(status: number, detail: unknown) {
    return new AxiosError("Request failed", "ERR_BAD_REQUEST", undefined, undefined, {
      status,
      data: { detail },
    } as AxiosResponse);
  }

  function submitRegister(password: string) {
    render(
      <MemoryRouter initialEntries={["/login"]}>
        <Routes>
          <Route path="/login" element={<Login />} />
        </Routes>
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: /sign up/i }));
    fireEvent.change(screen.getByLabelText(/email/i), {
      target: { value: "user@example.com" },
    });
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: password },
    });
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
  }

  it("shows FastAPI validation messages instead of crashing on a 422", async () => {
    mockRegister.mockRejectedValue(
      rejectWith(422, [
        {
          type: "value_error",
          loc: ["body", "password"],
          msg: "Value error, Password must be at least 8 characters",
          input: "short",
        },
      ]),
    );
    submitRegister("short");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Password must be at least 8 characters",
    );
  });

  it("shows a string detail as-is", async () => {
    mockRegister.mockRejectedValue(rejectWith(400, "Email already registered"));
    submitRegister("password123");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Email already registered",
    );
  });

  it("offers a password reset only when signing in", () => {
    render(
      <MemoryRouter initialEntries={["/login"]}>
        <Login />
      </MemoryRouter>,
    );
    expect(
      screen.getByRole("link", { name: "Forgot password?" }),
    ).toHaveAttribute("href", "/forgot-password");
    fireEvent.click(screen.getByRole("button", { name: /sign up/i }));
    expect(
      screen.queryByRole("link", { name: "Forgot password?" }),
    ).not.toBeInTheDocument();
  });
});
