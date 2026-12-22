"use client";

import {
  FormEvent,
  useEffect,
  useState,
} from "react";
import { useSearchParams, useRouter } from "next/navigation";

import {
  AlertCircle,
  Loader2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ensureLdapDevBypassSession } from "@/lib/auth/client-ldap-bypass";

type LdapLoginResponse = {
  user?: { username?: string; displayName?: string };
  error?: string;
};

type FieldErrors = {
  username?: string;
  password?: string;
};

type LoginMethodProps = {
  ldapLoginEnabled: boolean;
  ssoLoginEnabled: boolean;
  wfaLoginEnabled: boolean;
  devBypass?: boolean;
  devBypassUser?: string;
};

export function LdapLoginForm({
  ldapLoginEnabled,
  ssoLoginEnabled,
  wfaLoginEnabled,
  devBypass = false,
  devBypassUser = "testuser",
}: LoginMethodProps) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const nextPath = searchParams.get("next") || "/";
  const ssoError = searchParams.get("error");
  const ssoMessage =
    ssoError === "saml"
      ? "Microsoft sign-in failed. Please try again or use your password."
      : ssoError === "saml_config"
        ? "Microsoft sign-in is not configured. Check TENANT_ID, NEXT_PUBLIC_BASE_URL, and JWT_SECRET."
        : ssoError === "sso_disabled"
          ? "Microsoft sign-in is currently disabled."
          : null;
  const intro = devBypass
    ? `Local dev mode: signing in as ${devBypassUser} without corporate LDAP.`
    : ldapLoginEnabled
    ? "Welcome back! Enter your NSE user name and password to sign in!"
    : ssoLoginEnabled
      ? "Welcome back! Sign in with your Microsoft account."
      : wfaLoginEnabled
        ? "Access is provided through your corporate network."
        : "Sign-in is currently unavailable.";

  const [username, setUsername] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [showPassword, setShowPassword] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Existing session, or auto dev bypass (skip corporate LDAP + login form).
  useEffect(() => {
    let cancelled = false;

    async function resolveSession() {
      try {
        const meRes = await fetch("/api/auth/ldap/me", {
          cache: "no-store" as const,
          credentials: "include",
        } as RequestInit);
        if (!cancelled && meRes.ok) {
          const data = await meRes.json();
          if (data?.user?.username) {
            router.replace(nextPath);
            return;
          }
        }

        if (devBypass && !cancelled) {
          setSubmitting(true);
          const ok = await ensureLdapDevBypassSession(devBypassUser);
          if (ok && !cancelled) {
            router.replace(nextPath);
            return;
          }
          setError(
            "Dev LDAP bypass failed. Check LDAP_LOGIN_BYPASS=1 and JWT_SECRET in .env.local, then restart npm run dev."
          );
          setSubmitting(false);
        }
      } catch (error) {
        console.debug("LDAP session check failed:", error);
      }
    }

    void resolveSession();
    return () => {
      cancelled = true;
    };
  }, [devBypass, devBypassUser, nextPath, router]);

  function validate(): FieldErrors {
    const next: FieldErrors = {};
    if (!username.trim()) next.username = "Username is required.";
    if (!password) next.password = "Password is required.";
    return next;
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;

    const nextErrors = validate();
    setFieldErrors(nextErrors);
    if (nextErrors.username || nextErrors.password) {
      setError(null);
      return;
    }

    setError(null);
    setSubmitting(true);

    try {
      const res = await fetch("/api/auth/ldap/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ username: username.trim(), password }),
      });

      const body = (await res.json().catch(() => null)) as
        | LdapLoginResponse
        | null;

      if (!res.ok) {
        setError(body?.error || "Invalid username or password.");
        setSubmitting(false);
        return;
      }

      // Drop the password from state before navigating away.
      setPassword("");
      router.push(nextPath);
    } catch {
      setError("Connection failed. Please try again.");
      setSubmitting(false);
    }
  }

  if (devBypass && submitting && !error) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-3 bg-white text-gray-600">
        <Loader2 className="h-8 w-8 animate-spin text-primary" aria-hidden />
        <p className="text-sm">Skipping LDAP — opening app as {devBypassUser}…</p>
      </div>
    );
  }

  return (
    <div className="flex min-h-dvh bg-white">
      {/* Left brand panel — building backdrop (desktop only) */}
      <div className="relative hidden overflow-hidden lg:flex lg:w-1/2">
        <video
          className="absolute inset-0 h-full w-full object-cover"
          src="/images/nse_bkc_video.mp4"
          autoPlay
          muted
          loop
          playsInline
          aria-hidden="true"
        />
      </div>

      {/* Right form panel */}
      <div className="flex w-full items-center justify-center px-6 py-12 lg:w-1/2">
        <div className="w-full max-w-sm">
          <img
            src="/images/NSE_Logo.svg"
            alt="NSE"
            width={120}
            height={41}
            className="h-auto w-[120px] object-contain"
          />

          <h1 className="mt-6 text-2xl font-bold tracking-tight text-primary">
            Sign In
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-gray-600">{intro}</p>

          {(error || ssoMessage) && (
            <div className="mt-4 flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-3">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-500" />
              <p className="text-sm text-red-700">{error || ssoMessage}</p>
            </div>
          )}

          {ldapLoginEnabled ? (
          <form className="mt-6 space-y-5" onSubmit={onSubmit} noValidate>
            <div>
              <label
                htmlFor="username"
                className="text-sm font-semibold text-primary"
              >
                User Name <span className="text-red-500">*</span>
              </label>
              <Input
                id="username"
                name="username"
                type="text"
                autoComplete="username"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                className="mt-1.5 rounded-lg border-gray-300"
                value={username}
                onChange={(e) => {
                  setUsername(e.target.value);
                  if (fieldErrors.username) {
                    setFieldErrors((f) => ({ ...f, username: undefined }));
                  }
                }}
                disabled={submitting}
                aria-invalid={fieldErrors.username ? true : undefined}
                aria-describedby={
                  fieldErrors.username ? "username-error" : undefined
                }
                placeholder="e.g. abc or vendor_abc"
              />
              {fieldErrors.username && (
                <p className="mt-1.5 text-sm text-red-600" id="username-error">
                  {fieldErrors.username}
                </p>
              )}
            </div>

            <div>
              <label
                htmlFor="password"
                className="text-sm font-semibold text-primary"
              >
                Password <span className="text-red-500">*</span>
              </label>
              <div className="relative mt-1.5">
                <Input
                  id="password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  className="rounded-lg border-gray-300 pr-16"
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (fieldErrors.password) {
                      setFieldErrors((f) => ({ ...f, password: undefined }));
                    }
                  }}
                  disabled={submitting}
                  aria-invalid={fieldErrors.password ? true : undefined}
                  aria-describedby={
                    fieldErrors.password ? "password-error" : undefined
                  }
                  placeholder="Enter your password"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((s) => !s)}
                  className="absolute inset-y-0 right-0 flex items-center pr-3 text-sm font-medium text-gray-500 hover:text-gray-700"
                  aria-label={
                    showPassword ? "Hide password" : "Show password"
                  }
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
              {fieldErrors.password && (
                <p className="mt-1.5 text-sm text-red-600" id="password-error">
                  {fieldErrors.password}
                </p>
              )}
            </div>

            <Button
              type="submit"
              className="w-full"
              disabled={submitting}
            >
              {submitting ? (
                <>
                  <Loader2 className="animate-spin" />
                  Signing in...
                </>
              ) : (
                "Sign In"
              )}
            </Button>
          </form>
          ) : null}

          {ldapLoginEnabled && ssoLoginEnabled ? (
          <div className="relative mt-6">
            <div className="absolute inset-0 flex items-center">
              <span className="w-full border-t border-gray-200" />
            </div>
            <div className="relative flex justify-center text-xs uppercase">
              <span className="bg-white px-2 text-gray-400">or</span>
            </div>
          </div>
          ) : null}

          {ssoLoginEnabled ? (
          <a
            href={`/api/auth/saml/login?next=${encodeURIComponent(nextPath)}`}
            className="mt-6 inline-flex h-10 w-full items-center justify-center rounded-lg border border-gray-300 bg-white text-sm font-medium text-primary hover:bg-gray-50"
          >
            Sign in with SSO
          </a>
          ) : null}

          {!ldapLoginEnabled && !ssoLoginEnabled ? (
            <p className="mt-6 text-sm leading-relaxed text-gray-600">
              {wfaLoginEnabled
                ? "Sign in through the company portal. Username, password, and Microsoft sign-in are turned off."
                : "Username, password, and Microsoft sign-in are turned off. Contact your administrator."}
            </p>
          ) : null}

          <p className="mt-2 text-right text-xs text-gray-400">v1.0.1</p>
        </div>
      </div>
    </div>
  );
}
