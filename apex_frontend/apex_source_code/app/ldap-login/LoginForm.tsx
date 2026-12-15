"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Eye, EyeOff, Loader2, Lock, User } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { safeNextPath } from "@/ldap/paths";
import { log } from "@/ldap/safe-log";
import { useSessionTimeout } from "@/hooks/use-session-timeout";

type LoginResponse = {
  user?: { username?: string };
  error?: string;
};

type LoginMethodProps = {
  ldapLoginEnabled: boolean;
  ssoLoginEnabled: boolean;
  wfaLoginEnabled: boolean;
};

export function LoginForm({
  ldapLoginEnabled,
  ssoLoginEnabled,
  wfaLoginEnabled,
}: LoginMethodProps) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isAuthenticated, setIsAuthenticated] = useState(false);

  const nextPath = safeNextPath(searchParams.get("next"));
  const ssoError = searchParams.get("error");
  const ssoMessage =
    ssoError === "saml"
      ? "Microsoft sign-in failed. Please try again or use your password."
      : ssoError === "saml_config"
        ? "Microsoft sign-in is not configured. Check TENANT_ID, NEXT_PUBLIC_BASE_URL, and JWT_SECRET."
        : ssoError === "sso_disabled"
          ? "Microsoft sign-in is currently disabled."
          : null;
  const intro = ldapLoginEnabled
    ? "Enter your company credentials"
    : ssoLoginEnabled
      ? "Sign in with your Microsoft account"
      : wfaLoginEnabled
        ? "Access is provided through your corporate network."
        : "Sign-in is currently unavailable.";

  // Initialize session timeout hook
  useSessionTimeout(isAuthenticated, () => {
    setIsAuthenticated(false);
    setError("Your session has expired due to inactivity. Please log in again.");
  });

  useEffect(() => {
    if (!submitting && username && password) {
      // Auto-submit when credentials are ready
    }
  }, [username, password, submitting]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const res = await fetch("/api/auth/ldap/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          username: username.trim(),
          password,
        }),
      });

      const body = (await res.json().catch(() => null)) as LoginResponse | null;
      if (!res.ok) {
        setError(body?.error || "Invalid username or password.");
        return;
      }

      window.location.assign(nextPath);
      setIsAuthenticated(true);
    } catch (err) {
      log.error("LDAP login request failed", err);
      setError("Connection failed. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-dvh items-center justify-center bg-gradient-to-br from-primary/[0.06] via-background to-nse-orange/[0.08] px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-border bg-card p-8 shadow-[0_17px_40px_4px_rgba(112,144,176,0.12)]">
        <div className="mb-8 flex flex-col items-center text-center">
          <img
            src="/images/NSE_Logo.svg"
            alt="NSE"
            width={140}
            height={48}
            className="h-auto w-[140px] object-contain"
          />
          <h1 className="mt-6 text-xl font-semibold tracking-tight text-foreground">
            Sign in to NSE GPT
          </h1>
          <p className="text-sm text-muted-foreground">{intro}</p>
        </div>

        {ldapLoginEnabled ? (
        <form className="space-y-4" onSubmit={onSubmit}>
          <div className="space-y-1.5">
            <label
              htmlFor="ldap-username"
              className="text-sm font-medium text-foreground"
            >
              Username
            </label>
            <div className="relative">
              <User className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                id="ldap-username"
                name="username"
                autoComplete="username"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="pl-9"
                placeholder="Company username"
                disabled={submitting}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="ldap-password"
              className="text-sm font-medium text-foreground"
            >
              Password
            </label>
            <div className="relative">
              <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                id="ldap-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="px-9"
                placeholder="Password"
                disabled={submitting}
              />
              <button
                type="button"
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-muted-foreground hover:text-foreground"
                onClick={() => setShowPassword((open) => !open)}
                aria-label={showPassword ? "Hide password" : "Show password"}
              >
                {showPassword ? (
                  <EyeOff className="h-4 w-4" />
                ) : (
                  <Eye className="h-4 w-4" />
                )}
              </button>
            </div>
          </div>

          {error || ssoMessage ? (
            <p className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {error || ssoMessage}
            </p>
          ) : null}

          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Signing in
              </>
            ) : (
              "Sign In"
            )}
          </Button>
        </form>
        ) : null}

        {ldapLoginEnabled && ssoLoginEnabled ? (
        <div className="relative my-4">
          <div className="absolute inset-0 flex items-center">
            <span className="w-full border-t border-border" />
          </div>
          <div className="relative flex justify-center text-xs uppercase">
            <span className="bg-background px-2 text-muted-foreground">or</span>
          </div>
        </div>
        ) : null}
        {ssoLoginEnabled ? (
        <a
          href={`/api/auth/saml/login?next=${encodeURIComponent(nextPath)}`}
          className="inline-flex h-10 w-full items-center justify-center rounded-lg border border-input bg-background text-sm font-medium hover:bg-accent"
        >
          Sign in with SSO
        </a>
        ) : null}
        {!ldapLoginEnabled && !ssoLoginEnabled ? (
          <p className="text-sm text-muted-foreground">
            {wfaLoginEnabled
              ? "Sign in through the company portal. Username, password, and Microsoft sign-in are turned off."
              : "Username, password, and Microsoft sign-in are turned off. Contact your administrator."}
          </p>
        ) : null}
      </div>
    </div>
  );
}