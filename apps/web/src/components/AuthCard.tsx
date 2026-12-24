import { Lightbulb } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

interface AuthCardProps {
  subtitle: string;
  children: ReactNode;
}

/** Centred logo, subtitle and card shared by the sign-in and password pages. */
export function AuthCard({ subtitle, children }: Readonly<AuthCardProps>) {
  return (
    <div className="min-h-[calc(100vh-4rem)] flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-sm">
        {/* Logo / title */}
        <div className="text-center mb-8">
          <Link to="/" className="inline-flex flex-col items-center gap-3">
            <div className="grid h-14 w-14 place-items-center rounded-2xl border border-primary/20 bg-gradient-to-br from-primary/25 via-primary/15 to-transparent text-primary shadow-raised">
              <Lightbulb className="h-7 w-7" />
            </div>
            <span className="text-xl font-bold tracking-tight">
              App-Idea Miner
            </span>
          </Link>
          <p className="mt-2 text-sm text-muted-foreground">{subtitle}</p>
        </div>

        {/* Card */}
        <div className="card p-6 shadow-raised">{children}</div>
      </div>
    </div>
  );
}
