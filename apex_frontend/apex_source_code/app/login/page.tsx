import { Suspense } from "react";
import type { Metadata } from "next";
import {
  isLdapLoginEnabled,
  isSsoLoginEnabled,
  isWfaLoginEnabled,
  ldapLoginBypassStatus,
} from "@/ldap/config";
import { LdapLoginForm } from "./LoginForm";

export const metadata: Metadata = {
  title: "Sign in | NSE GPT",
  description: "Sign in to NSE GPT with your company credentials.",
};

export const dynamic = "force-dynamic";

export default function LoginPage() {
  const bypass = ldapLoginBypassStatus();
  return (
    <Suspense fallback={null}>
      <LdapLoginForm
        ldapLoginEnabled={isLdapLoginEnabled()}
        ssoLoginEnabled={isSsoLoginEnabled()}
        wfaLoginEnabled={isWfaLoginEnabled()}
        devBypass={bypass.enabled}
        devBypassUser={bypass.defaultUser}
      />
    </Suspense>
  );
}
