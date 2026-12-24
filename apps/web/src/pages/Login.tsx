import { Lock, Mail } from "lucide-react";
import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { AuthCard } from "@/components/AuthCard";
import { AuthField } from "@/components/AuthField";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/contexts/AuthContext";
import { requestErrorMessage } from "@/utils/requestError";

export default function Login() {
  const { login, register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const modeLabel = mode === "login" ? "Sign in" : "Create account";
  const buttonLabel = isSubmitting ? "Please wait…" : modeLabel;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setIsSubmitting(true);
    try {
      if (mode === "login") {
        await login(email, password);
      } else {
        await register(email, password);
      }
      const fromPath =
        (location.state as { from?: { pathname?: string } } | null)?.from
          ?.pathname ?? "/";
      navigate(fromPath, { replace: true });
    } catch (err: unknown) {
      setError(requestErrorMessage(err));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthCard
      subtitle={
        mode === "login" ? "Sign in to your account" : "Create a new account"
      }
    >
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <AuthField
          id="email"
          label="Email"
          icon={Mail}
          type="email"
          required
          autoComplete="username"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="you@example.com"
        />

        <AuthField
          id="password"
          label="Password"
          icon={Lock}
          type="password"
          required
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder={mode === "register" ? "Min. 8 characters" : "••••••••"}
        />

        {mode === "login" && (
          <p className="text-right text-sm">
            <Link
              to="/forgot-password"
              className="focus-ring rounded-sm text-primary hover:underline"
            >
              Forgot password?
            </Link>
          </p>
        )}

        {error && (
          <p role="alert" className="text-sm text-destructive-fg">
            {error}
          </p>
        )}

        <Button type="submit" className="w-full" disabled={isSubmitting}>
          {buttonLabel}
        </Button>
      </form>

      <p className="mt-4 text-center text-sm text-muted-foreground">
        {mode === "login"
          ? "Don't have an account?"
          : "Already have an account?"}{" "}
        <button
          type="button"
          className="text-primary hover:underline focus:outline-none"
          onClick={() => {
            setMode(mode === "login" ? "register" : "login");
            setError(null);
          }}
        >
          {mode === "login" ? "Sign up" : "Sign in"}
        </button>
      </p>
    </AuthCard>
  );
}
