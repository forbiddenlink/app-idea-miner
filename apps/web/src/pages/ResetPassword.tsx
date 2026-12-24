import axios from "axios";
import { Lock } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { AuthCard } from "@/components/AuthCard";
import { AuthField } from "@/components/AuthField";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import { requestErrorMessage } from "@/utils/requestError";

type Stage = "form" | "bad-link" | "done";

// The emailed link carries the token in the fragment, which browsers never
// send to a server.
function tokenFromHash(hash: string): string | null {
  return new URLSearchParams(hash.slice(1)).get("token");
}

export default function ResetPassword() {
  const { hash, pathname } = useLocation();
  const navigate = useNavigate();
  const [token, setToken] = useState(() => tokenFromHash(hash));
  const [stage, setStage] = useState<Stage>(token ? "form" : "bad-link");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Keep the token in memory only: take it out of the address bar and history.
  // Also runs when a second link is opened in the same tab.
  useEffect(() => {
    const linkToken = tokenFromHash(hash);
    if (!linkToken) return;
    setToken(linkToken);
    setStage("form");
    setError(null);
    navigate(pathname, { replace: true });
  }, [hash, pathname, navigate]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    setIsSubmitting(true);
    try {
      await apiClient.resetPassword(token, password);
      setToken(null);
      setPassword("");
      setStage("done");
    } catch (err: unknown) {
      if (axios.isAxiosError(err) && err.response?.status === 400) {
        setToken(null);
        setStage("bad-link");
      } else {
        setError(requestErrorMessage(err));
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthCard subtitle="Choose a new password">
      {stage === "form" && (
        <form onSubmit={handleSubmit} className="space-y-4" noValidate>
          <AuthField
            id="password"
            label="New password"
            icon={Lock}
            type="password"
            required
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Min. 8 characters"
          />

          {error && (
            <p role="alert" className="text-sm text-destructive-fg">
              {error}
            </p>
          )}

          <Button type="submit" className="w-full" disabled={isSubmitting}>
            {isSubmitting ? "Please wait…" : "Change password"}
          </Button>
        </form>
      )}

      {stage === "bad-link" && (
        <div className="space-y-4">
          <p role="alert" className="text-sm text-destructive-fg">
            This reset link is invalid or has expired. Links work once, for 30
            minutes.
          </p>
          <Button asChild className="w-full">
            <Link to="/forgot-password">Request a new link</Link>
          </Button>
        </div>
      )}

      {/* Always mounted, so screen readers announce the text when it appears */}
      <div role="status">
        {stage === "done" && (
          <p className="mb-4 text-sm">
            Your password was changed. Sign in with the new one.
          </p>
        )}
      </div>
      {stage === "done" && (
        <Button asChild className="w-full">
          <Link to="/login">Sign in</Link>
        </Button>
      )}
    </AuthCard>
  );
}
