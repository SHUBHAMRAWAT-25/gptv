"use client";

import { ShieldOff } from "lucide-react";

/**
 * Full-viewport message when WFA / proxy did not provide a user (loginId is null from /api/user).
 */
export function AccessDeniedPage() {
  return (
    <div
      className="flex min-h-screen flex-col items-center justify-center bg-background px-6 text-center"
      role="alert"
      aria-live="polite"
    >
      <ShieldOff
        className="mb-6 h-16 w-16 text-muted-foreground"
        aria-hidden
      />
      <h1 className="text-balance text-xl font-semibold tracking-tight text-foreground sm:text-2xl">
        You don&apos;t have access to this website
      </h1>
      <p className="mt-3 max-w-md text-pretty text-sm text-muted-foreground sm:text-base">
        This application requires an authenticated corporate session. If you believe this is a
        mistake, try signing in again from the company portal or contact your administrator.
      </p>
    </div>
  );
}
