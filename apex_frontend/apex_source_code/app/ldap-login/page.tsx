import { Suspense } from "react";
import type { Metadata } from "next";
import {
  isLdapLoginEnabled,
  isSsoLoginEnabled,
  isWfaLoginEnabled,
} from "@/ldap/config";
import { LoginForm } from "./LoginForm";

export const metadata: Metadata = {
  title: "Sign in | NSE GPT",
};

export const dynamic = "force-dynamic";

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginForm
        ldapLoginEnabled={isLdapLoginEnabled()}
        ssoLoginEnabled={isSsoLoginEnabled()}
        wfaLoginEnabled={isWfaLoginEnabled()}
      />
    </Suspense>
  );
}