"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { WelcomeScreen } from "@/features/chat/WelcomeScreen";
import { TourGuide } from "@/components/TourGuide";
import { cn } from "@/lib/utils";
import { getChatById } from "@/lib/chat/chat-storage";
import { Loader2 } from "lucide-react";
import { ensureLdapDevBypassSession } from "@/lib/auth/client-ldap-bypass";
import { useSidebarLayout } from "@/hooks/useSidebarLayout";

export default function Home() {
  const router = useRouter();
  const {
    isOpen: isSidebarOpen,
    toggle: toggleSidebar,
    close: closeSidebar,
    onResizeDrag,
    onResizeEnd,
  } = useSidebarLayout();
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [isScrolledDown, setIsScrolledDown] = useState(false);
  /** Increments on sidebar / new-chat navigation so in-flight chat streams can ignore stale responses. */
  const [threadNavEpoch, setThreadNavEpoch] = useState(0);
  const [authChecked, setAuthChecked] = useState(false);

  // Check authentication on mount - redirect to login if not authenticated
  useEffect(() => {
    let cancelled = false;

    const checkAuth = async () => {
      try {
        // Check LDAP session first
        let isLdapAuthenticated = false;
        try {
          const ldapRes = await fetch("/api/auth/ldap/me", {
            cache: "no-store" as const,
            credentials: "include",
          } as RequestInit);

          if (ldapRes.ok) {
            const data = await ldapRes.json();
            // Check if user object exists and has username
            if (data?.user && data.user.username) {
              isLdapAuthenticated = true;
            }
          }
        } catch (ldapError) {
          // Ignore LDAP errors - we'll fall back to other auth methods
          console.debug("LDAP auth check failed (expected if not logged in):", ldapError);
        }

        if (isLdapAuthenticated) {
          if (!cancelled) {
            setAuthChecked(true);
          }
          return;
        }

        const bypassOk = await ensureLdapDevBypassSession();
        if (bypassOk) {
          const ldapAgain = await fetch("/api/auth/ldap/me", {
            cache: "no-store" as const,
            credentials: "include",
          } as RequestInit);
          if (ldapAgain.ok) {
            const data = await ldapAgain.json();
            if (data?.user?.username) {
              if (!cancelled) {
                setAuthChecked(true);
              }
              return;
            }
          }
        }

        // Check WFA/proxy authentication via /api/user (authSource field)
        const userRes = await fetch("/api/user", {
          cache: "no-store" as const,
        } as RequestInit);

        if (userRes.ok) {
          const userData = (await userRes.json().catch(() => null)) as
            | { loginId?: string; authSource?: string }
            | null;
          // Only real authentication (LDAP or WFA proxy header) grants access.
          // 'dev-fallback' and 'none' are NOT real auth — redirect to login.
          if (userData?.authSource === "ldap" || userData?.authSource === "wfa") {
            if (!cancelled) {
              setAuthChecked(true);
            }
            return;
          }
        }

        // Not authenticated - redirect to login page
        if (!cancelled) {
          router.push("/login");
        }
      } catch (error) {
        console.error("Auth check failed:", error);
        // On error, redirect to login to be safe
        if (!cancelled) {
          router.push("/login");
        }
      }
    };

    void checkAuth();

    return () => {
      cancelled = true;
    };
  }, [router]);

  // Show loading state while checking authentication
  if (!authChecked) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-background text-muted-foreground">
        <Loader2 className="h-8 w-8 animate-spin" aria-hidden />
        <span className="text-sm">Checking authentication…</span>
      </div>
    );
  }

  const handleNewChat = () => {
    // Dispatch event to reset welcome screen and create new chat
    setIsScrolledDown(false);
    setThreadNavEpoch((e) => e + 1);
    window.dispatchEvent(new Event("newChat"));
    setActiveChatId(null);
  };

  const handleChatSelect = (chatId: string) => {
    if (activeChatId !== chatId) {
      setThreadNavEpoch((e) => e + 1);
      setActiveChatId(chatId);
    }
  };

  const handleChatChange = (chatId: string) => {
    // Only update if this is a new chat (not an existing one being loaded)
    if (!activeChatId || activeChatId !== chatId) {
      setActiveChatId(chatId);
    }
  };

  return (
    <div className="h-[100dvh] overflow-hidden bg-background">
      {/* Mobile backdrop — tap to close sidebar */}
      {isSidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/40 sm:hidden"
          onClick={() => closeSidebar()}
        />
      )}
      <Sidebar
        isOpen={isSidebarOpen}
        resizable
        onSidebarWidthChange={onResizeDrag}
        onSidebarResizeEnd={onResizeEnd}
        onNewChat={handleNewChat}
        onChatSelect={handleChatSelect}
        activeChatId={activeChatId}
        showchats = {true}
        section="Chat"
      />
      <Header
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={toggleSidebar}
        isScrolledDown={isScrolledDown}
      />
      <main
        className={cn(
          "flex flex-col transition-all duration-300 min-w-0 overflow-hidden h-[100dvh]",
          isScrolledDown ? "pt-0" : "pt-[var(--header-offset)]",
          isSidebarOpen ? "sm:ml-[var(--sidebar-width)]" : "ml-0",
          // Shrink the chat area while the PDF preview side panel is open
          // (lg+ only: below that the 450px panel + sidebar would not fit, so it stays an overlay)
          "lg:mr-[var(--pdf-panel-width,0px)]"
        )}
      >
        <WelcomeScreen
          chatId={activeChatId || undefined}
          threadNavEpoch={threadNavEpoch}
          onChatChange={handleChatChange}
          onScrollChange={setIsScrolledDown}
          isScrolledDown={isScrolledDown}
          isSidebarOpen={isSidebarOpen}
        />
      </main>
      <TourGuide />
    </div>
  );
}
