"use client";

import { useState, useEffect, useCallback, useRef, useMemo, useTransition } from "react";

import { usePathname, useRouter } from "next/navigation";

import { useTheme } from "next-themes";

import { Button } from "@/components/ui/button";

import { FeatureCard } from "@/components/FeatureCard";

import {
  HoverCard,
  HoverCardTrigger,
  HoverCardContent,
} from "@/components/ui/hover-card";

import { Ticker } from "@/components/Ticker";

import {
  ChevronLeft,
  ChevronRight,
  Clock,
  Moon,
  Sun,
  Info,
  Bot,
  ScanLine,
  Store,
  MessageCircle,
  
  Lock,
  EyeOff,
  UserCog,
  LogOut,
} from "lucide-react";

import { cn } from "@/lib/utils";

import { clearLoginIdCache, getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { logoutAndRedirect } from "@/lib/auth/client-logout";
import { getJWTToken } from "@/lib/api/api-client";
import { getApiConfig } from "@/lib/config";
import { JWT_FALLBACK_TIMEOUT_MS } from "@/lib/config/constants";
// import { UNIVERSAL_FEATURE_IDS, isFeatureAllowedById } from "@/lib/auth/idam-feature-access";
import { UNIVERSAL_FEATURE_IDS, getFeatureAccess, isFeatureAllowedById } from "@/lib/auth/idam-feature-access";
import { useElementCssVar } from "@/hooks/use-element-css-var";
import { useTemporaryChat } from "@/context/TemporaryChatContext";

// Type imports for global objects
declare global {
  interface Window {
    setTimeout: typeof setTimeout;
    clearTimeout: typeof clearTimeout;
    setInterval: typeof setInterval;
    clearInterval: typeof clearInterval;
    requestAnimationFrame: typeof requestAnimationFrame;
    cancelAnimationFrame: typeof cancelAnimationFrame;
    addEventListener: typeof addEventListener;
    removeEventListener: typeof removeEventListener;
    /** Exposed by Header so the admin interface can trigger a ticker refresh. */
    refreshTickerMessages?: () => void;
  }

  // NOTE: Document and HTMLDivElement interfaces are commented out to avoid type conflicts
  // with built-in DOM types. These types are already defined in lib.dom.d.ts and should not
  // be overridden. The Window interface is kept because it's used to extend global types.
  /*
  interface Document {
    addEventListener: typeof addEventListener;
    removeEventListener: typeof removeEventListener;
    visibilityState: string;
  }

  interface HTMLDivElement {
    scrollLeft: number;
    scrollWidth: number;
    clientWidth: number;
    scrollBy: (options: { left: number; behavior: string }) => void;
    addEventListener: typeof addEventListener;
    removeEventListener: typeof removeEventListener;
  }
  */
}

type Record<K extends keyof any, T> = {
  [key in K]: T;
};

type HeadersInit = Record<string, string | undefined>;

type TransitionStartFunction = (callback: () => void) => void;

interface HeaderProps {

  isSidebarOpen: boolean;

  onToggleSidebar: () => void;

  isScrolledDown?: boolean;

}

// Dynamic feature configuration - maps feature IDs to their display properties
// This is not hardcoded feature access control, but rather UI configuration
const featuresConfig = {
  "NSEGPT": {
    title: "NSE GPT",
    description: "AI-powered assistant for intelligent conversations and insights.",
    icon: Bot,
    variant: "purple" as const,
    path: "/"
  },
  // Feature id stays "Image Summary" (IDAM feature 2); shown as Document Parser.
  "Image Summary": {
    title: "Document Parser",
    description: "Extract text from PDFs, images and Office files, and ask questions with cited answers.",
    icon: ScanLine,
    variant: "blue" as const,
    path: "/document-parser"
  },
  "Helpdesk Chatbot": {
    title: "Helpdesk Chatbot",
    description: "NSE circulars and policy Q&A (RAG) via APEX → helpdesk service.",
    icon: MessageCircle,
    variant: "pink" as const,
    path: "/helpdesk-chatbot"
  },
  "Marketplace": {
    title: "Marketplace",
    description: "Discover and download approved AI agent YAML workflows.",
    icon: Store,
    variant: "orange" as const,
    path: "/marketplace"
  },
  
};

const ID_TO_FEATURE_NAME: Record<number, string> = {
  1: "NSEGPT",
  2: "Image Summary",
  3: "Helpdesk Chatbot",
  4: "Marketplace",
  5: "Text Difference",
};

function featureFromPathname(pathname: string): string {
  if (pathname === "/document-parser" || pathname === "/image-ocr") return "Image Summary";
  if (pathname === "/helpdesk-chatbot") return "Helpdesk Chatbot";
  if (pathname.startsWith("/marketplace")) return "Marketplace";
  if (pathname === "/text-difference") return "Text Difference";
  return "NSEGPT";
}

export function Header({ isSidebarOpen, onToggleSidebar, isScrolledDown = false }: HeaderProps) {

  const router = useRouter();
  const pathname = usePathname();

  const { theme, setTheme } = useTheme();

  const [mounted, setMounted] = useState(false);

  const [currentTime, setCurrentTime] = useState("");

  const [isApiOnline, setIsApiOnline] = useState<boolean | null>(null);

  const [loginId, setLoginId] = useState<string>("other");
  const [activeFeature, setActiveFeature] = useState(() => featureFromPathname(pathname));
  const [isPending, startTransition] = useTransition();
  const headerRef = useRef<HTMLElement>(null);
  const clickingRef = useRef(false);
  const [userFeatures, setUserFeatures] = useState<Array<{id: string, name: string}>>([]);
  const [refreshTrigger, setRefreshTrigger] = useState(0);
  const [isIncognitoMode, setIsIncognitoMode] = useState(false);
  const [tickerMessages, setTickerMessages] = useState<string[]>([]);
  const [tickerRefreshCount, setTickerRefreshCount] = useState(0);

  useElementCssVar(headerRef, "--header-offset");

  useEffect(() => {
    const fetchTickerMessages = async () => {
      try {
        const response = await fetch('/api/config/ticker-messages');
        const data = await response.json();
        console.log('[DEBUG] Ticker API response:', JSON.stringify(data, null, 2));
        if (data.success && data.data?.messages && data.data.messages.length > 0) {
          console.log('[DEBUG] Setting ticker messages:', data.data.messages);
          setTickerMessages(data.data.messages);
        } else {
          console.log('[DEBUG] No messages in response or API call failed');
          // No fallback messages - ticker will be empty
          setTickerMessages([]);
        }
      } catch (error) {
        console.error('Error fetching ticker messages:', error);
        // No fallback messages - ticker will be empty on error
        setTickerMessages([]);
      }
    };

    // Initial fetch
    fetchTickerMessages();

    // Set up polling to refresh messages every 30 seconds
    const intervalId = setInterval(fetchTickerMessages, 30000);

    // Listen for manual refresh events from admin interface
    const handleRefresh = () => {
      fetchTickerMessages();
    };

    window.addEventListener('ticker-refresh', handleRefresh);

    return () => {
      clearInterval(intervalId);
      window.removeEventListener('ticker-refresh', handleRefresh);
    };
  }, []);

  // Expose refresh function to window for admin interface to trigger
  useEffect(() => {
    const refreshTicker = () => {
      setTickerRefreshCount(prev => prev + 1);
      window.dispatchEvent(new CustomEvent('ticker-refresh'));
    };

    window.refreshTickerMessages = refreshTicker;

    return () => {
      delete window.refreshTickerMessages;
    };
  }, []);

  // Build features list dynamically from userFeatures and featuresConfig
  // Only include features that the user has access to
  const features = useMemo(() => {
    // If no user features, show universal features (they'll be filtered by access control)
    if (userFeatures.length === 0) {
      const universalFeatures = Array.from(UNIVERSAL_FEATURE_IDS).map(universalId => ({
        id: universalId,
        name: universalId,
        ...featuresConfig[universalId],
        disabled: false
      }));
      return universalFeatures;
    }

    // Map user features to full feature objects with UI config
    // Try to match by feature.id first, then fall back to feature.name for backward compatibility
    const mappedFeatures = userFeatures.map(feature => {
      // First try to match by feature.id (handle both string and numeric IDs)
      let config = featuresConfig[feature.id];
      let mappedFeatureId = feature.id;

      // If not found, try case-insensitive match by feature.id
      if (!config && feature.id) {
        const caseInsensitiveMatch = Object.keys(featuresConfig).find(key =>
          key.toLowerCase() === String(feature.id).toLowerCase()
        );
        if (caseInsensitiveMatch) {
          config = featuresConfig[caseInsensitiveMatch];
          mappedFeatureId = caseInsensitiveMatch;
        }
      }

      // If not found and feature.id is numeric, try to map it to a feature name
      // This handles the case where backend returns numeric IDs (1, 2, 3, 4, 5)
      if (!config) {
        const featureIdNum = parseInt(String(feature.id), 10);
        if (!isNaN(featureIdNum) && ID_TO_FEATURE_NAME[featureIdNum]) {
          // Map numeric ID to feature name, then look up config
          const mappedName = ID_TO_FEATURE_NAME[featureIdNum];
          config = featuresConfig[mappedName];
          mappedFeatureId = mappedName;
        }
      }

      // If not found, try to match by feature.name (for backward compatibility)
      if (!config && feature.name) {
        const nameMatch = Object.keys(featuresConfig).find(key =>
          key.toLowerCase() === feature.name.toLowerCase()
        );
        if (nameMatch) {
          config = featuresConfig[nameMatch];
          mappedFeatureId = nameMatch;
        }
      }

      // If still not found, try case-insensitive match by feature.name
      if (!config && feature.name) {
        const nameCaseInsensitiveMatch = Object.keys(featuresConfig).find(key =>
          key.toLowerCase() === feature.name.toLowerCase()
        );
        if (nameCaseInsensitiveMatch) {
          config = featuresConfig[nameCaseInsensitiveMatch];
          mappedFeatureId = nameCaseInsensitiveMatch;
        }
      }

      // Ensure variant is always set to prevent undefined styles
      const variant = config?.variant || "purple";
      return {
        id: mappedFeatureId,
        name: feature.name,
        ...(config || {}),
        disabled: false,
        variant
      };
    });
    // NSE GPT and Document Parser (UNIVERSAL_FEATURE_IDS) are always available, even when IDAM's list omits them
    for (const universalId of UNIVERSAL_FEATURE_IDS) {
      if (!mappedFeatures.some((f) => f.id === universalId) && featuresConfig[universalId]) {
        const cfg = featuresConfig[universalId];
        mappedFeatures.push({ id: universalId, name: universalId, ...cfg, disabled: false, variant: cfg.variant || "purple" });
      }
    }
    // Sort features to maintain consistent order: NSEGPT, Image Summary, Helpdesk Chatbot, Marketplace, Text Difference
    // This ensures the UI always displays features in the expected sequence
    const featureOrder = ['NSEGPT', 'Image Summary', 'Helpdesk Chatbot', 'Marketplace', 'Text Difference'];
    const sortedFeatures = [...mappedFeatures].sort((a, b) => {
      const aIndex = featureOrder.indexOf(a.id);
      const bIndex = featureOrder.indexOf(b.id);
      return aIndex - bIndex;
    });

    return sortedFeatures;
  }, [userFeatures]);

  useEffect(() => {

    setMounted(true);

  }, []);

  useEffect(() => {
    let isMounted = true;
    clearLoginIdCache();

    const fetchLoginId = async () => {
      try {
        const user_id = await getLoginId();
        if (isMounted) {
          setLoginId(user_id ?? "other");
        }
      } catch (error) {
        console.error("Error fetching user access cards at api-> /user:", error);
        if (isMounted) {
          setLoginId("other");
        }
      }
    };

    void fetchLoginId();

    return () => {
      isMounted = false;
    };

  }, []);

  useEffect(() => {
    const fetchUserFeaturesData = async () => {
      try {
        // Guard clause: don't proceed if loginId is not available
        if (!loginId || loginId === "other") {
          setUserFeatures([]);
          return;
        }

        // Same rule as FeatureRouteGuard: Helpdesk Chatbot and Marketplace need IDAM to be up
        // and the feature to be listed in the user's AUM_FEATURE_OPTIONS.
        const access = await getFeatureAccess();
        setUserFeatures(
          Object.keys(featuresConfig)
            .filter((id) => isFeatureAllowedById(id, access))
            .map((id) => ({ id, name: id }))
        );

        // OLD: showed every feature when IDAM was down, returned an error, or access level was 1/2.
        // // Use the existing /api/user/validation endpoint
        // const response = await fetch(`/api/user/validation`, {
        //   method: "GET",
        //   headers: { "Content-Type": "application/json" },
        //   credentials: "include",
        //   cache: "no-store",
        // });

        // const allFeatures = Object.keys(featuresConfig).map((id) => ({
        //   id,
        //   name: id,
        // }));

        // if (!response.ok) {
        //   console.error("Failed to fetch user validation:", response.status);
        //   setUserFeatures(allFeatures);
        //   return;
        // }

        // const json = await response.json();

        // // IDAM not configured or unreachable: signed-in users see every feature.
        // if (json.success && json.data?.skipped) {
        //   setUserFeatures(allFeatures);
        //   return;
        // }

        // if (json.success && json.data) {
        //   // Parse AUM_FEATURE_OPTIONS from validation response
        //   const userData = json.data.result?.[0];
        //   if (userData) {
        //     // Extract access level from user data
        //     let accessLevel: number | undefined;
        //     if (userData) {
        //       const row = userData as Record<string, unknown>;
        //       const levelKey = Object.keys(row).find((k) =>
        //         k.toUpperCase().includes('ACCESS') ||
        //         k.toUpperCase().includes('LEVEL') ||
        //         k.toUpperCase().includes('ROLE') ||
        //         k.toUpperCase().includes('USER_ROLE')
        //       );
        //       if (levelKey && typeof row[levelKey] === 'number') {
        //         accessLevel = row[levelKey] as number;
        //       } else if (levelKey && typeof row[levelKey] === 'string') {
        //         const levelStr = (row[levelKey] as string).trim();
        //         if (levelStr) {
        //           const levelNum = parseInt(levelStr, 10);
        //           if (!isNaN(levelNum)) {
        //             accessLevel = levelNum;
        //           }
        //         }
        //       }
        //     }

        //     // Access level-based logic:
        //     // - Access levels 1 or 2: always show all features
        //     // - Access level 3 or higher: check AUM_FEATURE_OPTIONS permissions
        //     // - No access level: check AUM_FEATURE_OPTIONS permissions (backward compatibility)
        //     if (accessLevel === 1 || accessLevel === 2) {
        //       // Users with level 1 or 2 can access all features
        //       const allFeatures = Object.keys(featuresConfig).map(id => ({
        //         id: id,
        //         name: id
        //       }));
        //       setUserFeatures(allFeatures);
        //       return;
        //     }

        //     // For access level 3+ or no access level, check AUM_FEATURE_OPTIONS
        //     if (userData && userData.AUM_FEATURE_OPTIONS) {
        //       const featureOptions = userData.AUM_FEATURE_OPTIONS;
        //       const menuIds = featureOptions.split(',').map(id => id.trim()).filter(id => id);

        //       // Call Next.js API wrapper to get feature names
        //       // This ensures the request goes through Next.js instead of direct backend access
        //       const featuresResponse = await fetch(`/api/user/features`, {
        //         method: "GET",
        //         headers: { "Content-Type": "application/json" },
        //         credentials: "include",
        //         cache: "no-store",
        //       });

        //       if (featuresResponse.ok) {
        //         const featuresData = await featuresResponse.json();
        //         setUserFeatures(featuresData.data?.features || []);
        //         return;
        //       }

        //       // Fallback: if IDAM service unavailable, use menu IDs directly
        //       // This assumes menu IDs match feature IDs in the frontend
        //       const accessibleFeatures = menuIds.map(id => ({
        //         id: id,
        //         name: id
        //       }));
        //       setUserFeatures(accessibleFeatures);
        //       return;
        //     }
        //   }
        // }
        // setUserFeatures([]);
      } catch (error) {
        console.error("Error fetching user features:", error);
        setUserFeatures([]);
      }
    };

    if (loginId && loginId !== "other") {
      void fetchUserFeaturesData();
    }
  }, [loginId, refreshTrigger]);

  // Manual refresh handler for development - bypasses cache and session state
  const handleManualRefresh = useCallback(async () => {
    setRefreshTrigger(prev => prev + 1);
  }, []);

  const getCheckHealth = async () => {
    try {
      const baseHeaders: HeadersInit = {
        "Content-Type": "application/json",
        "X-Session-Id": getSessionId(),
      };

      const healthCtl = new AbortController();
      const healthT = setTimeout(() => healthCtl.abort(), getApiConfig().healthCheck.timeout);
      let res: Response;
      try {
        // Call /api/health immediately (do not await /api/jwt first — that can hang and leave
        // "Checking..." forever). Server can mint Bearer from X-Session-Id when APEX_JWT_BYPASS=1.
        res = await fetch("/api/health", {
          method: "GET",
          headers: baseHeaders,
          cache: "no-store",
          signal: healthCtl.signal,
        });

        if (res.status === 401) {
          const jwtToken = await Promise.race([
            getJWTToken(),
            new Promise<null>((resolve) => setTimeout(() => resolve(null), JWT_FALLBACK_TIMEOUT_MS)),
          ]);
          if (jwtToken) {
            res = await fetch("/api/health", {
              method: "GET",
              headers: {
                ...baseHeaders,
                Authorization: `Bearer ${jwtToken}`,
              },
              cache: "no-store",
              signal: healthCtl.signal,
            });
          }
        }
      } finally {
        clearTimeout(healthT);
      }

      if (res.ok) {
        const responseData = await res.json();
        const d = responseData?.data;
        // Backend health payloads vary: { status: "ok" }, { response: "pong" }, or nested redis, etc.
        const healthy =
          responseData?.success === true &&
          d != null &&
          (d.status === "ok" ||
            d.response === "pong" ||
            d.response === "ok" ||
            (typeof d.redis === "object" &&
              d.redis != null &&
              (d.redis.status === "connected" || d.redis.status === "ok")));
        setIsApiOnline(healthy);
      } else {
        setIsApiOnline(false);
      }
    } catch (error) {
      // A timed-out health check (AbortError) just means "offline right now" - not a crash.
      if (error instanceof DOMException && error.name === "AbortError") {
        console.warn("Health check timed out");
      } else {
        console.error("Error fetching data:", error);
      }
      setIsApiOnline(false);
    }

  };

  useEffect(() => {
    // If the first health run never settles (hung fetch, old bundle, etc.), leave "Checking…".
    const stuckTimer = window.setTimeout(() => {
      setIsApiOnline((prev) => (prev === null ? false : prev));
    }, 10000); // Initial timeout for health check

    // Only run health check after loginId is available to ensure JWT can be obtained
    const runHealthCheck = async () => {
      try {
        // Wait for loginId to be resolved before checking health
        // This prevents race conditions where health check tries to get JWT before loginId is available
        await new Promise<void>((resolve) => {
          const checkInterval = setInterval(() => {
            if (loginId && loginId !== "other") {
              clearInterval(checkInterval);
              resolve();
            }
          }, 100);
          // Timeout after 2 seconds to prevent infinite waiting
          setTimeout(() => {
            clearInterval(checkInterval);
            resolve();
          }, 2000);
        });

        await getCheckHealth();
      } finally {
        window.clearTimeout(stuckTimer);
      }
    };

    void runHealthCheck();

    const healthInterval = window.setInterval(() => {
      void getCheckHealth();
    }, 30000); // Health check interval

    return () => {
      window.clearTimeout(stuckTimer);
      window.clearInterval(healthInterval);
    };
  }, [loginId]);

  useEffect(() => {

    const updateTime = () => {

      const now = new Date();

      const timeString = now.toLocaleTimeString("en-US", {

        hour: "numeric",

        minute: "2-digit",

        second: "2-digit",

        hour12: true,

      });

      // Only update if time actually changed to prevent unnecessary re-renders

      setCurrentTime((prev) => prev !== timeString ? timeString : prev);

    };

    // Update immediately

    updateTime();

    // Update every second

    const interval = setInterval(updateTime, 1000);

    // Cleanup interval on unmount

    return () => clearInterval(interval);

  }, []);



  const handleFeatureClick = useCallback((_id: string, path: string, disabled?: boolean) => {
    if (disabled || clickingRef.current) return;
    clickingRef.current = true;
    setActiveFeature(_id);
    startTransition(() => {
      router.push(path);
      setTimeout(() => { clickingRef.current = false; }, 300);
    });
  }, [router, startTransition]);

  const accessibleFeatures = useMemo(() => {
    // Features are already properly filtered and mapped from userFeatures
    // Respect user's feature access control from AUM_FEATURE_OPTIONS
    // Only show features that the user has access to
    const withUniversalFallback = [...features];

    // Remove duplicates based on feature ID and name to prevent duplicate tabs
    // This handles cases where database returns numeric IDs but universal features use string IDs
    const uniqueFeatures = withUniversalFallback.filter((feature, index, self) =>
      index === self.findIndex(f => f.id === feature.id || f.name === feature.name)
    );

    // Check feature access using the IDAM feature access library
    // This ensures consistent access control across the application
    const ctx = {
      skipped: false,
      accessMap: {},
      accessLevel: undefined
    };

    // Build access map from userFeatures
    userFeatures.forEach(userFeature => {
      const userFeatureId = typeof userFeature.id === 'string' ? userFeature.id.trim() : String(userFeature.id);
      if (userFeatureId) {
        ctx.accessMap[userFeatureId] = true;
      }
    });

    // Only show features that the user has access to
    // If user has explicit feature restrictions (userFeatures.length > 0), filter accordingly
    // If user has no restrictions (userFeatures.length === 0), show ONLY universal features
    const filteredFeatures = userFeatures.length === 0
      ? uniqueFeatures.filter(feature => UNIVERSAL_FEATURE_IDS.has(feature.id))
      : uniqueFeatures.filter(feature => {
          // Check if feature has access using the same logic as FeatureRouteGuard
          return isFeatureAllowedById(feature.id, ctx);
        });

    const finalAccessibleFeatures = filteredFeatures.map(feature => {
      // If feature.id is numeric, try to map it to the feature name
      if (typeof feature.id === 'number' || /^\d+$/.test(String(feature.id))) {
        const numericId = parseInt(String(feature.id), 10);
        if (ID_TO_FEATURE_NAME[numericId]) {
          return {
            ...feature,
            id: ID_TO_FEATURE_NAME[numericId]
          };
        }
      }
      return feature;
    });

    return finalAccessibleFeatures;
  }, [features, userFeatures]);

  useEffect(() => {
    const expectedFeature = featureFromPathname(pathname);
    if (activeFeature !== expectedFeature) {
      setActiveFeature(expectedFeature);
    }
  }, [pathname, activeFeature]);

  const featureClickHandlers = useMemo(() =>
    accessibleFeatures.reduce((acc, f) => { acc[f.id] = () => handleFeatureClick(f.id, f.path, f.disabled); return acc; }, {} as Record<string, () => void>)
  , [accessibleFeatures, handleFeatureClick]);

  const toggleTheme = useCallback(() => {
    console.log("Theme toggle clicked, current theme:", theme);
    setTheme(theme === "dark" ? "light" : "dark");
  }, [theme, setTheme]);

  const handleLogout = useCallback(async () => {
    await logoutAndRedirect(router);
  }, [router]);

  // Import useTemporaryChat hook
  const { isTemporaryChatEnabled, toggleTemporaryChat } = useTemporaryChat();

  // Check if in development environment
  const isDevelopment = useMemo(() => {
    return process.env.NEXT_PUBLIC_ENV === 'development';
  }, []);

  return (
    <header
      ref={headerRef}
      className={cn(
        "fixed top-0 right-0 z-30 bg-background/80 backdrop-blur-sm border-b border-border/40",
        "transition-[transform,left,margin-right] duration-300 ease-in-out will-change-[left,transform]",
        "overflow-x-hidden left-0",
        isSidebarOpen && "sm:left-[var(--sidebar-width)]",
        isScrolledDown ? "-translate-y-full" : "translate-y-0",
        // Adjust header when PDF panel is open
        "lg:mr-[var(--pdf-panel-width)]"
      )}
    >
      {/* ── Ticker message above welcome (only for NSE GPT) ── */}
      {activeFeature === "NSEGPT" && (
        <div className="px-3 sm:px-4 py-2 short:py-1.5">
          <Ticker
            messages={tickerMessages}
            speed={1.5}
            pauseOnHover={false}
            className="w-full border-b border-border/40 pb-2"
          />
        </div>
      )}

      {/* ── Top row: toggle + title | right controls ── */}
      <div className="flex min-h-[3.25rem] short:min-h-[2.75rem] items-center justify-between gap-2 px-3 sm:px-4 py-2 short:py-1.5 sm:py-3">

        {/* Left — sidebar toggle + title */}
        <div className="flex min-w-0 flex-1 items-center gap-2 sm:gap-3">
          <Button
            variant="icon"
            size="icon-sm"
            onClick={onToggleSidebar}
            className="shrink-0 border border-border"
          >
            {isSidebarOpen ? (
              <ChevronLeft className="h-4 w-4" />
            ) : (
              <ChevronRight className="h-4 w-4" />
            )}
          </Button>
          <div className="min-w-0 flex-1">
            <h1
              className="text-base sm:text-lg lg:text-xl font-bold leading-tight mb-0 sm:mb-0.5 truncate sm:whitespace-normal"
              style={{ color: mounted && theme === "dark" ? "#FFF" : "#16124a" }}
            >
              Welcome to{" "}
              <span className="text-primary">NSE GPT</span>
            </h1>
            <p
              className="hidden xs:block text-[11px] sm:text-xs leading-snug font-medium line-clamp-2 xl:line-clamp-none [@media(max-height:700px)]:!hidden"
              style={{ color: mounted && theme === "dark" ? "#A5B4FC" : "#4F46B8" }}
            >
              Your secure on-premise AI assistant for everyday work
            </p>
          </div>
        </div>

        {/* Right — status + time (hidden below md) + icons + user */}
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2 lg:gap-3">

          {/* API status — compact dot on small, full badge on sm+ */}
          <div
            className={cn(
              "hidden xs:inline-flex h-7 sm:h-8 items-center justify-center gap-1.5 sm:gap-2 rounded-full border px-2 sm:px-2.5",
              "shrink-0",
              isApiOnline === null && "border-border bg-muted",
              isApiOnline === true && "border-online/20 bg-online-light",
              isApiOnline === false && "border-offline/20 bg-offline-light"
            )}
            title={isApiOnline === null ? "Checking connection" : isApiOnline ? "Service online" : "Service offline"}
          >
            <div
              className={cn(
                "h-2 w-2 shrink-0 rounded-full",
                isApiOnline === null && "bg-muted-foreground",
                isApiOnline === true && "bg-online",
                isApiOnline === false && "bg-offline"
              )}
            />
            <span
              className={cn(
                "hidden sm:inline text-xs sm:text-sm font-medium leading-tight whitespace-nowrap",
                isApiOnline === null && "text-muted-foreground",
                isApiOnline === true && "text-online",
                isApiOnline === false && "text-offline"
              )}
            >
              {isApiOnline === null ? "…" : isApiOnline ? "Online" : "Offline"}
            </span>
          </div>

          {/* Time — hidden on md and below to save space */}
          <div className="hidden lg:flex shrink-0 items-center gap-1.5 text-muted-foreground">
            <Clock className="h-4 w-4 shrink-0" />
            <span className="text-sm tabular-nums whitespace-nowrap">{currentTime}</span>
          </div>

          {/* Manual Refresh Button (Development Only) - Hidden */}
          {false && isDevelopment && (
            <button
              onClick={handleManualRefresh}
              title="Refresh user features from database (bypass cache)"
              style={{
                background: 'linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%)',
                color: 'white',
                border: 'none',
                borderRadius: '6px',
                padding: '4px 8px',
                fontSize: '10px',
                fontWeight: '600',
                cursor: 'pointer',
                transition: 'transform 0.1s, box-shadow 0.2s',
                display: 'flex',
                alignItems: 'center',
                gap: '4px',
                minWidth: '60px',
                height: '28px',
              }}
              onMouseEnter={(e) => {
                e.currentTarget.style.transform = 'scale(1.05)';
                e.currentTarget.style.boxShadow = '0 2px 8px rgba(99, 102, 241, 0.4)';
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.transform = 'scale(1)';
                e.currentTarget.style.boxShadow = 'none';
              }}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                <path d="M3 3v5h5" />
                <path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16" />
                <path d="M16 21h5v-5" />
              </svg>
              <span>Refresh</span>
            </button>
          )}

          {/* Icons + Avatar pill */}
          {loginId ? (
            <div
              className="flex min-w-0 items-center gap-1 sm:gap-2 rounded-[30px] px-1.5 sm:px-2 lg:px-3 py-1 sm:py-1.5"
              style={{
                borderRadius: "30px",
                backgroundColor: mounted && theme === "dark" ? "hsl(240 10% 6%)" : "#FFF",
                boxShadow: "14px 17px 40px 4px rgba(112,144,176,0.08)"
              }}
            >
              <Button variant="icon" size="icon-sm" onClick={toggleTheme} className="shrink-0 cursor-pointer" title="Toggle theme (light/dark mode)">
                {theme === "dark" ? (
                  <Sun className="h-4 w-4" />
                ) : (
                  <Moon className="h-4 w-4" />
                )}
              </Button>
              {/* Temporary Chat Toggle Button */}
              <Button
                variant="icon"
                size="icon-sm"
                onClick={toggleTemporaryChat}
                className={cn("shrink-0 relative", isTemporaryChatEnabled ? "bg-primary text-primary-foreground" : mounted && theme === "dark" ? "bg-gray-800" : "bg-white")}
                title={isTemporaryChatEnabled ? "Temporary Chat: ON - Chats will NOT be saved" : "Temporary Chat: OFF - Chats will be saved"}
              >
                <UserCog className={cn("h-4 w-4", isTemporaryChatEnabled ? "text-white" : mounted && theme === "dark" ? "text-white" : "text-[#16124a]")} />
                {isTemporaryChatEnabled && (
                  <span className="absolute -top-1 -right-1 block h-2 w-2 rounded-full bg-red-500 ring-2 ring-background"></span>
                )}
              </Button>
              <HoverCard>
                <HoverCardTrigger asChild>
                  <Button variant="icon" size="icon-sm" className="shrink-0">
                    <Info className="h-4 w-4" />
                  </Button>
                </HoverCardTrigger>
                <HoverCardContent className="w-80 sm:w-96 max-w-[90vw]">
                  <div className="space-y-3">
                    <div>
                      <h4 className="font-semibold text-sm mb-2">Disclaimer and Copyright</h4>
                      <div className="space-y-2 text-xs text-muted-foreground">
                        <div>
                          <p className="font-medium mb-1">Disclaimer:</p>
                          <p>
                            The content created by the application is by usage of open source AI language model. While we strive to deliver accurate and reliable content, it may not always reflect the latest developments or expert opinions. The content should not be considered as professional or personalised advice. It is mandatory to verify and confirm the accuracy of the content by a human in respective professional area before making any decisions based on the generated content.
                          </p>
                        </div>
                        <div className="pt-2 border-t">
                          <p>
                            Copyright 2024 National Stock Exchange of India Ltd. All rights reserved. Best viewed in Chrome and 1920 X 1080 resolution. Recommended to use latest browser versions.
                          </p>
                        </div>
                      </div>
                    </div>
                  </div>
                </HoverCardContent>
              </HoverCard>
              <div className="w-6 h-6 sm:w-7 sm:h-7 shrink-0 rounded-full bg-gradient-to-br from-feature-orange to-feature-orange flex items-center justify-center text-primary-foreground text-xs sm:text-sm font-medium">
                {loginId.charAt(0).toUpperCase() || "?"}
              </div>
              <span className="hidden lg:block truncate max-w-[100px] xl:max-w-[140px] text-sm font-medium text-foreground">{loginId}</span>
              {false && (
                <Button
                  variant="icon"
                  size="icon-sm"
                  onClick={handleLogout}
                  className="shrink-0"
                  title="Sign out"
                >
                  <LogOut className={cn("h-4 w-4", mounted && theme === "dark" ? "text-white" : "text-[#16124a]")} />
                </Button>
              )}
            </div>
          ) : (
            <div className="flex items-center gap-1.5 sm:gap-2 rounded-full border border-destructive/20 bg-destructive/10 px-2 sm:px-3 py-1 sm:py-1.5">
              <div className="w-6 h-6 sm:w-7 sm:h-7 shrink-0 rounded-full bg-gradient-to-br from-feature-orange to-feature-orange flex items-center justify-center text-primary-foreground text-xs sm:text-sm font-medium">
                {"?"}
              </div>
              <span className="hidden sm:block text-sm font-medium text-destructive">No User</span>
            </div>
          )}
        </div>
      </div>

           {/* Feature cards fill the row on laptops. On large monitors they match the input and mode-button width. */}
<div className="px-3 sm:px-4 pb-2 short:pb-2 sm:pb-3 lg:pb-4">
<div className="min-[2000px]:content-container">
<div
         className={cn(
           "grid w-full gap-2 sm:gap-3",
           isPending && "pointer-events-none"
         )}
         style={{
           gridTemplateColumns: `repeat(${Math.max(accessibleFeatures.length, 1)}, minmax(0, 1fr))`,
         }}
>
         {accessibleFeatures.map((feature) => {
           const isActive = activeFeature === feature.id;
           const tourId = feature.id === "NSEGPT" ? "tour-nse-gpt-card" : feature.id === "Image Summary" ? "tour-image-summary-card" : undefined;
           const title = feature.title || feature.name || feature.id;
           const description = feature.description || "";
           const icon = feature.icon || Bot;
           const variant = feature.variant || "purple";
           return (
<div key={feature.id} id={tourId} className="min-w-0">
<FeatureCard
                 title={title}
                 description={description}
                 icon={icon}
                 variant={variant}
                 isActive={isActive}
                 disabled={feature.disabled || isPending}
                 onClick={() => {
                   featureClickHandlers[feature.id]?.();
                 }}
                 className="w-full h-full"
               />
</div>
           );
         })}
</div>
</div>
</div>

    </header>

  );

}
