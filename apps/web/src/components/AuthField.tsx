import type { LucideIcon } from "lucide-react";
import type { InputHTMLAttributes } from "react";

interface AuthFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  id: string;
  label: string;
  icon: LucideIcon;
}

/** Labelled input with a leading icon, for the sign-in and password pages. */
export function AuthField({
  id,
  label,
  icon: Icon,
  ...inputProps
}: Readonly<AuthFieldProps>) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium mb-1">
        {label}
      </label>
      <div className="relative">
        <Icon className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
        <input
          id={id}
          className="w-full rounded-lg border border-border bg-background pl-9 pr-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
          {...inputProps}
        />
      </div>
    </div>
  );
}
