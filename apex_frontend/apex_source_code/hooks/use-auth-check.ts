"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { getSymbolAsync, getDepartmentAsync } from "@/lib/userCookies";

/**
 * Custom hook to check authentication state on page load
 * Redirects to login if:
 * - No symbol/department in cookies
 * - No valid authentication token in HTTP-only cookies
 * - Token is expired
 */

export const useAuthCheck = () => {
  const router = useRouter();

  useEffect(() => {
    const checkAuth = async () => {
      try {
        // Check if we're on the login page - no auth check needed
        if (window.location.pathname === "/login") {
          return;
        }

        // Check for LDAP session cookie first (HTTP-only, not accessible to JS)
        // We'll check the /api/auth/ldap/me endpoint to see if we're authenticated
        const ldapAuthCheck = await fetch("/api/auth/ldap/me", {
          cache: "no-store" as const,
          credentials: "include"
        });

        // If LDAP authentication succeeds, we're authenticated
        if (ldapAuthCheck.ok) {
          return;
        }

        // Fallback: Check for required credentials in cookies (legacy system)
        const [department, symbol] = await Promise.all([
          getDepartmentAsync(),
          getSymbolAsync(),
        ]);

        // If no department or symbol, redirect to login
        if (!department || !symbol) {
          router.push("/login");
          return;
        }

      } catch (error) {
        console.error("Auth check failed:", error);
        router.push("/login");
      }
    };

    checkAuth();
  }, [router]);
};
