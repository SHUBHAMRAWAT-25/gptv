"use client";

import { useState, useEffect, useCallback, useRef, useMemo, useTransition, useLayoutEffect } from "react";

import { usePathname, useRouter } from "next/navigation";

import { useTheme } from "next-themes";

import Image from "next/image";

import { Button } from "@/components/ui/button";

import { FeatureCard } from "@/components/FeatureCard";

import {
  HoverCard,
  HoverCardTrigger,
  HoverCardContent,
} from "@/components/ui/hover-card";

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
} from "lucide-react";

import { cn } from "@/lib/utils";

import { clearLoginIdCache, getLoginId, getSessionId } from "@/lib/api-client-helpers";
import { getJWTToken } from "@/lib/api-client";
import { getUiConfig, getApiConfig } from "@/lib/config";
import { JWT_FALLBACK_TIMEOUT_MS } from "@/lib/constants/constants";
import { UNIVERSAL_FEATURE_IDS } from "@/lib/idam-feature-access";

interface HeaderProps {

  isSidebarOpen: boolean;

  onToggleSidebar: () => void;

  isScrolledDown?: boolean;

}

const uiConfig = getUiConfig();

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
  "Image Summary": {
    title: "Image Summary",
    description: "Extract text and data from images using optical character recognition.",
    icon: ScanLine,
    variant: "blue" as const,
    path: "/image-ocr"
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
  }
};

export function Header({ isSidebarOpen, onToggleSidebar, isScrolledDown = false }: HeaderProps) {

  const router = useRouter();
  const pathname = usePathname();

  const { theme, setTheme } = useTheme();

  const [mounted, setMounted] = useState(false);

  const [currentTime, setCurrentTime] = useState("");

  const [isApiOnline, setIsApiOnline] = useState<boolean | null>(null);

  const [loginId, setLoginId] = useState<string>("other");
  const [activeFeature, setActiveFeature] = useState("NSEGPT");
  const [canScrollLeft, setCanScrollLeft] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);
  const [isPending, startTransition] = useTransition();
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const clickingRef = useRef(false);
  const scrollCheckRafRef = useRef<number | null>(null);
  const [userFeatures, setUserFeatures] = useState<Array<{id: string, name: string}>>([]);
  const [refreshTrigger, setRefreshTrigger] = useState(0);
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
      console.log('No user features yet, showing universal features:', universalFeatures);
      return universalFeatures;
    }

    // Map user features to full feature objects with UI config
    // Try to match by feature.id first, then fall back to feature.name for backward compatibility
    const mappedFeatures = userFeatures.map(feature => {
      // First try to match by feature.id (handle both string and numeric IDs)
      let config = featuresConfig[feature.id];
      // If not found, try to match by feature.name (for backward compatibility)
      if (!config && feature.name) {
        const nameMatch = Object.keys(featuresConfig).find(key =>
          key.toLowerCase() === feature.name.toLowerCase()
        );
        if (nameMatch) {
          config = featuresConfig[nameMatch];
        }
      }
      // Ensure variant is always set to prevent undefined styles
      const variant = config?.variant || "purple";
      return {
        id: feature.id,
        name: feature.name,
        ...(config || {}),
        disabled: false,
        variant
      };
    });
    console.log('Mapped user features:', mappedFeatures, 'from userFeatures:', userFeatures);

    // Sort features to maintain consistent order: NSEGPT, Image Summary, Helpdesk Chatbot, Marketplace
    // This ensures the UI always displays features in the expected sequence
    const featureOrder = ['NSEGPT', 'Image Summary', 'Helpdesk Chatbot', 'Marketplace'];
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
    clearLoginIdCache();

    const fetchLoginId = async () => {
      try {

        const user_id = await getLoginId();

        setLoginId(user_id ?? "other");
      } catch (error) {
        console.error("Error fetching user access cards at api-> /user:", error);
        setLoginId("other");
      }
    };

    void fetchLoginId();

  }, [pathname]);

  useEffect(() => {
    const fetchUserFeaturesData = async () => {
      try {
        // Use the existing /api/user/validation endpoint
        const response = await fetch(`/api/user/validation`, {
          method: "GET",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          cache: "no-store",
        });

        if (!response.ok) {
          console.error("Failed to fetch user validation:", response.status);
          setUserFeatures([]);
          return;
        }

        const json = await response.json();

        if (json.success && json.data) {
          // Parse AUM_FEATURE_OPTIONS from validation response
          const userData = json.data.result?.[0];
          if (userData) {
            // Extract access level from user data
            let accessLevel: number | undefined;
            if (userData) {
              const row = userData as Record<string, unknown>;
              const levelKey = Object.keys(row).find((k) =>
                k.toUpperCase().includes('ACCESS') ||
                k.toUpperCase().includes('LEVEL') ||
                k.toUpperCase().includes('ROLE') ||
                k.toUpperCase().includes('USER_ROLE')
              );
              if (levelKey && typeof row[levelKey] === 'number') {
                accessLevel = row[levelKey] as number;
              } else if (levelKey && typeof row[levelKey] === 'string') {
                const levelStr = (row[levelKey] as string).trim();
                if (levelStr) {
                  const levelNum = parseInt(levelStr, 10);
                  if (!isNaN(levelNum)) {
                    accessLevel = levelNum;
                  }
                }
              }
            }

            // Access level-based logic:
            // - Access levels 1 or 2: always show all features
            // - Access level 3 or higher: check AUM_FEATURE_OPTIONS permissions
            // - No access level: check AUM_FEATURE_OPTIONS permissions (backward compatibility)
            if (accessLevel === 1 || accessLevel === 2) {
              // Users with level 1 or 2 can access all features
              const allFeatures = Object.keys(featuresConfig).map(id => ({
                id: id,
                name: id
              }));
              setUserFeatures(allFeatures);
              return;
            }

            // For access level 3+ or no access level, check AUM_FEATURE_OPTIONS
            if (userData && userData.AUM_FEATURE_OPTIONS) {
              const featureOptions = userData.AUM_FEATURE_OPTIONS;
              const menuIds = featureOptions.split(',').map(id => id.trim()).filter(id => id);

              // Call Next.js API wrapper to get feature names
              // This ensures the request goes through Next.js instead of direct backend access
              const featuresResponse = await fetch(`/api/user/features`, {
                method: "GET",
                headers: { "Content-Type": "application/json" },
                credentials: "include",
                cache: "no-store",
              });

              if (featuresResponse.ok) {
                const featuresData = await featuresResponse.json();
                setUserFeatures(featuresData.data?.features || []);
                return;
              }

              // Fallback: if IDAM service unavailable, use menu IDs directly
              // This assumes menu IDs match feature IDs in the frontend
              const accessibleFeatures = menuIds.map(id => ({
                id: id,
                name: id
              }));
              setUserFeatures(accessibleFeatures);
              return;
            }
          }
        }
        setUserFeatures([]);
      } catch (error) {
        console.error("Error fetching user features:", error);
        setUserFeatures([]);
      }
    };

    if (loginId) {
      void fetchUserFeaturesData();
    }
  }, [loginId, refreshTrigger]);

  // Manual refresh handler for development - bypasses cache and session state
  const handleManualRefresh = useCallback(async () => {
    console.log('[MANUAL REFRESH] Triggering feature refresh...');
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
      console.error("Error fetching data:", error);
      setIsApiOnline(false);
    }

  };

  useEffect(() => {
    // If the first health run never settles (hung fetch, old bundle, etc.), leave "Checking…".
    const stuckTimer = window.setTimeout(() => {
      setIsApiOnline((prev) => (prev === null ? false : prev));
    }, 10000); // Initial timeout for health check

    void getCheckHealth().finally(() => {
      window.clearTimeout(stuckTimer);
    });

    const healthInterval = window.setInterval(() => {
      void getCheckHealth();
    }, 30000); // Health check interval

    return () => {
      window.clearTimeout(stuckTimer);
      window.clearInterval(healthInterval);
    };
  }, []);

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

  useEffect(() => {
    // Determine active feature based on current pathname
    // This effect runs whenever pathname changes
    if (pathname === "/image-ocr") {
      setActiveFeature("Image Summary");
    } else if (pathname === "/helpdesk-chatbot") {
      setActiveFeature("Helpdesk Chatbot");
    } else if (pathname === "/marketplace" || pathname === "/marketplace/admin" || pathname === "/marketplace/admin/update-requests") {
      setActiveFeature("Marketplace");
    } else if (pathname === "/") {
      setActiveFeature("NSEGPT");
    } else {
      // If pathname doesn't match any known route, default to NSEGPT
      setActiveFeature("NSEGPT");
    }
  }, [pathname]);

  const scheduleScrollCheck = useCallback(() => {
    if (typeof window === "undefined") return;
    if (scrollCheckRafRef.current != null) cancelAnimationFrame(scrollCheckRafRef.current);
    scrollCheckRafRef.current = window.requestAnimationFrame(() => {
      scrollCheckRafRef.current = null;
      const el = scrollContainerRef.current;
      if (!el) return;
      const { scrollLeft, scrollWidth, clientWidth } = el;
      const slop = 8;
      setCanScrollLeft(scrollLeft > slop);
      setCanScrollRight(scrollLeft + clientWidth < scrollWidth - slop);
    });
  }, []);

  const scrollLeft = useCallback(() => {
    scrollContainerRef.current?.scrollBy({ left: -uiConfig.chatArea.scrollButtonOffset * 4, behavior: "smooth" });
    window.setTimeout(scheduleScrollCheck, 120);
  }, [scheduleScrollCheck]);

  const scrollRight = useCallback(() => {
    scrollContainerRef.current?.scrollBy({ left: uiConfig.chatArea.scrollButtonOffset * 4, behavior: "smooth" });
    window.setTimeout(scheduleScrollCheck, 120);
  }, [scheduleScrollCheck]);

  useLayoutEffect(() => {
    const el = scrollContainerRef.current;
    if (!el) return;
    scheduleScrollCheck();
    el.addEventListener("scroll", scheduleScrollCheck, { passive: true });
    const ro = new ResizeObserver(scheduleScrollCheck);
    ro.observe(el);
    return () => {
      el.removeEventListener("scroll", scheduleScrollCheck);
      ro.disconnect();
      if (scrollCheckRafRef.current != null) cancelAnimationFrame(scrollCheckRafRef.current);
    };
  }, [scheduleScrollCheck, pathname]);

  const handleFeatureClick = useCallback((_id: string, path: string, disabled?: boolean) => {
    if (disabled || clickingRef.current) return;
    clickingRef.current = true;
    // Immediately set active feature before navigation
    setActiveFeature(_id);
    startTransition(() => {
      router.push(path);
      setTimeout(() => { clickingRef.current = false; }, 300);
    });
  }, [router, startTransition]);

  const featureClickHandlers = useMemo(() =>
    features.reduce((acc, f) => { acc[f.id] = () => handleFeatureClick(f.id, f.path, f.disabled); return acc; }, {} as Record<string, () => void>)
  , [features, handleFeatureClick]);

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

    // Only show features that the user has access to
    // If user has explicit feature restrictions (userFeatures.length > 0), filter accordingly
    // If user has no restrictions (userFeatures.length === 0), show ONLY universal features
    const filteredFeatures = userFeatures.length === 0
      ? uniqueFeatures.filter(feature => UNIVERSAL_FEATURE_IDS.has(feature.id))
      : uniqueFeatures.filter(feature =>
          userFeatures.some(userFeature => userFeature.id === feature.id)
        );

    console.log('Features before deduplication:', withUniversalFallback, 'User features:', userFeatures);
    console.log('Final accessible features after filtering:', filteredFeatures);

    return filteredFeatures;
  }, [features, userFeatures, pathname]);

  // Additional effect to handle cases where activeFeature is not accessible
  useEffect(() => {
    // If activeFeature is not in accessibleFeatures, switch to first accessible feature
    console.log('Checking if activeFeature is accessible:', activeFeature, 'Available features:', accessibleFeatures.map(f => f.id));
    if (accessibleFeatures.length > 0 && !accessibleFeatures.some(f => f.id === activeFeature)) {
      console.log('Active feature not accessible, switching to first accessible feature:', accessibleFeatures[0].id);
      setActiveFeature(accessibleFeatures[0].id);
    }
  }, [accessibleFeatures, activeFeature]);

  function isFeatureAccessible(featureId: string, userFeatures: Array<{id: string, name: string}>): boolean {
    // Universal features are always accessible
    if (UNIVERSAL_FEATURE_IDS.has(featureId)) {
      return true;
    }

    // Check if feature is in user's accessible features
    const found = userFeatures.some(feature => feature.id === featureId);
    console.log(`Feature access check: ${featureId} in userFeatures?`, found, 'User features:', userFeatures);
    return found;
  }

  const toggleTheme = useCallback(() => {
    setTheme(theme === "dark" ? "light" : "dark");
  }, [theme, setTheme]);

  // Check if in development environment
  const isDevelopment = useMemo(() => {
    return process.env.NEXT_PUBLIC_ENV === 'development';
  }, []);

  return (
    <header
      className={cn(
        "fixed top-0 right-0 z-30 bg-background/80 backdrop-blur-sm border-b border-border/40",
        "transition-[transform,left] duration-300 ease-in-out will-change-[left,transform]",
        "overflow-x-hidden",
        isScrolledDown ? "-translate-y-full" : "translate-y-0"
      )}
      style={{ left: isSidebarOpen ? `${uiConfig.sidebar.width}px` : "0" }}
    >
      {/* ── Top row: toggle + title | right controls ── */}
      <div className="flex min-h-[3.25rem] items-center justify-between gap-2 px-3 sm:px-4 py-2 sm:py-3">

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
          <div className="min-w-0">
            <h1
              className="text-base sm:text-lg lg:text-xl font-bold leading-tight mb-0 sm:mb-0.5 truncate"
              style={{ color: mounted && theme === "dark" ? "#FFF" : "#16124a" }}
            >
              Welcome to{" "}
              <span className="text-primary">NSE GPT</span>
            </h1>
            <p
              className="hidden sm:block text-xs leading-tight font-medium truncate"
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
              <Button variant="icon" size="icon-sm" onClick={toggleTheme} className="shrink-0">
                {mounted && theme === "dark" ? (
                  <Sun className="h-4 w-4" />
                ) : (
                  <Moon className="h-4 w-4" />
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
              <span className="hidden md:block truncate max-w-[100px] lg:max-w-[140px] text-sm font-medium text-foreground">{loginId}</span>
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

      {/* ── Feature navigation cards ── */}
      <div className="px-3 sm:px-4 pb-3 sm:pb-4">
        <div
          ref={scrollContainerRef}
          className={cn(
            "flex gap-2 sm:gap-3 overflow-x-auto scrollbar-hide",
            isPending && "pointer-events-none"
          )}
        >
          {accessibleFeatures.map((feature) => {
            const isActive = activeFeature === feature.id;
            const tourId = feature.id === "NSEGPT" ? "tour-nse-gpt-card" : feature.id === "Image Summary" ? "tour-image-summary-card" : undefined;
            return (
              <div key={feature.id} id={tourId} className="flex-1 min-w-[130px] sm:min-w-[150px]">
                <FeatureCard
                  title={feature.title}
                  description={feature.description}
                  icon={feature.icon}
                  variant={feature.variant}
                  isActive={isActive}
                  disabled={feature.disabled || isPending}
                  onClick={featureClickHandlers[feature.id]}
                  className="w-full h-full"
                />
              </div>
            );
          })}
        </div>
      </div>

    </header>

  );

}
