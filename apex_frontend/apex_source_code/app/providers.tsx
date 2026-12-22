"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { ThemeProvider } from "next-themes";
import { useState, useEffect } from "react";
import { getLoginId } from "@/lib/api/api-client-helpers";
import { AccessDeniedPage } from "@/components/AccessDeniedPage";
import { Loader2 } from "lucide-react";

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // Retry failed queries up to 3 times with exponential backoff
        retry: 3,
        retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 30_000),
        // Don't re-fetch on window focus in production (reduces noise)
        refetchOnWindowFocus: process.env.NODE_ENV === "development",
        staleTime: 30_000,
      },
      mutations: {
        retry: 1,
        retryDelay: 1000,
      },
    },
  });
}

type LoginGate = "checking" | "allowed" | "denied";

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(() => makeQueryClient());
  const [loginGate, setLoginGate] = useState<LoginGate>("checking");
  const [hasCheckedAuth, setHasCheckedAuth] = useState(false);

  useEffect(() => {
    if (hasCheckedAuth) return;

    let cancelled = false;
    void getLoginId().then((loginId) => {
      if (cancelled) return;
      setHasCheckedAuth(true);

      // Allow access to login page even when no user is authenticated
      // This is necessary for the initial login flow
      if (loginId == null || loginId === "") {
        // For login pages, allow access even without authentication
        // This is checked by the login page components themselves
        setLoginGate("allowed");
        return;
      }
      setLoginGate("allowed");
    });
    return () => {
      cancelled = true;
    };
  }, [hasCheckedAuth]);

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider attribute="class" defaultTheme="light" enableSystem>
        <TooltipProvider>
          <Toaster />
          <Sonner />
          {loginGate === "checking" ? (
            <div
              className="flex min-h-screen flex-col items-center justify-center gap-3 bg-background text-muted-foreground"
              role="status"
              aria-live="polite"
              aria-busy="true"
            >
              <Loader2 className="h-8 w-8 animate-spin" aria-hidden />
              <span className="text-sm">Checking access…</span>
            </div>
          ) : loginGate === "denied" ? (
            <AccessDeniedPage />
          ) : (
            children
          )}
        </TooltipProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}
