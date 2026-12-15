"use client";

import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";

/**
 * Custom hook to handle automatic session timeout and logout
 * Logs out user after 30 minutes of inactivity or when they leave the page
 *
 * @param isAuthenticated - Whether the user is currently authenticated
 * @param onLogout - Optional callback function when logout occurs
 */
export function useSessionTimeout(isAuthenticated: boolean, onLogout?: () => void) {
  const router = useRouter();
  const INACTIVITY_TIMEOUT = 30 * 60 * 1000; // 30 minutes in milliseconds
  const CHECK_INTERVAL = 60 * 1000; // Check every minute

  // Track last activity time
  const lastActivityTimeRef = useRef<number>(Date.now());

  // Track if we've already logged out to prevent multiple logout attempts
  const hasLoggedOutRef = useRef<boolean>(false);

  /**
   * Update last activity time
   */
  const updateLastActivity = () => {
    lastActivityTimeRef.current = Date.now();
  };

  /**
   * Check if session should be timed out
   */
  const checkSessionTimeout = () => {
    if (!isAuthenticated || hasLoggedOutRef.current) {
      return;
    }

    const now = Date.now();
    const timeSinceLastActivity = now - lastActivityTimeRef.current;

    if (timeSinceLastActivity >= INACTIVITY_TIMEOUT) {
      logoutUser();
    }
  };

  /**
   * Logout the user
   */
  const logoutUser = () => {
    if (hasLoggedOutRef.current) {
      return;
    }

    hasLoggedOutRef.current = true;

    // Call the logout endpoint
    fetch("/api/auth/ldap/logout", {
      method: "POST",
      credentials: "include",
    })
      .then(async (response) => {
        const data = (await response.json().catch(() => null)) as
          | { redirectTo?: string }
          | null;
        if (
          typeof data?.redirectTo === "string" &&
          data.redirectTo.startsWith("/api/auth/saml")
        ) {
          window.location.assign(data.redirectTo);
          return;
        }
        router.push("/ldap-login");
      })
      .catch(() => {
        router.push("/ldap-login");
      });

    // Call optional logout callback
    onLogout?.();
  };

  // Set up event listeners for user activity
  useEffect(() => {
    if (!isAuthenticated) {
      return;
    }

    // Update activity on various user interactions
    const activityEvents = [
      "mousemove",
      "keydown",
      "scroll",
      "click",
      "touchstart",
      "wheel",
    ] as const;

    activityEvents.forEach((event) => {
      window.addEventListener(event, updateLastActivity);
    });

    // Set up periodic timeout check
    const timeoutCheckInterval = setInterval(checkSessionTimeout, CHECK_INTERVAL);

    // Update activity immediately on mount
    updateLastActivity();

    return () => {
      // Clean up event listeners
      activityEvents.forEach((event) => {
        window.removeEventListener(event, updateLastActivity);
      });

      // Clear interval
      clearInterval(timeoutCheckInterval);
    };
  }, [isAuthenticated, router]);

  // Handle page visibility changes (tab/browser close)
  useEffect(() => {
    if (!isAuthenticated) {
      return;
    }

    const handleVisibilityChange = () => {
      if (document.visibilityState === "hidden") {
        // Page is hidden (tab switched or browser minimized)
        // Check if user was inactive before hiding
        const timeSinceLastActivity = Date.now() - lastActivityTimeRef.current;

        // If user was already inactive for more than timeout, logout
        if (timeSinceLastActivity >= INACTIVITY_TIMEOUT) {
          logoutUser();
        }
      } else {
        // Page is visible again
        updateLastActivity();
      }
    };

    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [isAuthenticated]);

  // Check for timeout on component mount
  useEffect(() => {
    if (isAuthenticated) {
      checkSessionTimeout();
    }
  }, [isAuthenticated]);

  return {
    updateLastActivity,
    lastActivityTime: lastActivityTimeRef.current,
  };
}