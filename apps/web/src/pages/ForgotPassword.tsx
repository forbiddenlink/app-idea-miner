import { Mail } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { AuthCard } from "@/components/AuthCard";
import { AuthField } from "@/components/AuthField";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/services/api";
import { requestErrorMessage } from "@/utils/requestError";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSent, setIsSent] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setIsSent(false);
    setIsSubmitting(true);
    try {
      await apiClient.requestPasswordReset(email);
      setIsSent(true);
    } catch (err: unknown) {
      setError(requestErrorMessage(err));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthCard subtitle="Reset your password">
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

        {/* Always mounted, so screen readers announce the text when it appears */}
        <div role="status" className="text-sm text-muted-foreground">
          {isSent && (
            <p>
              If that address has an account, a reset link is on its way. It
              expires in 30 minutes. If nothing arrives, check your spam folder,
              then try again after 5 minutes.
            </p>
          )}
        </div>

        {error && (
          <p role="alert" className="text-sm text-destructive-fg">
            {error}
          </p>
        )}

        <Button type="submit" className="w-full" disabled={isSubmitting}>
          {isSubmitting ? "Please wait…" : "Send reset link"}
        </Button>
      </form>

      <p className="mt-4 text-center text-sm">
        <Link
          to="/login"
          className="focus-ring rounded-sm text-primary hover:underline"
        >
          Back to sign in
        </Link>
      </p>
    </AuthCard>
  );
}
