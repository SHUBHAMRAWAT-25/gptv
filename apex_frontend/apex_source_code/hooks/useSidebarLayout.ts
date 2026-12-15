"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { getUiConfig } from "@/lib/config";
import {
  SIDEBAR_COLLAPSE_WIDTH,
  SIDEBAR_MAX_WIDTH,
  applySidebarWidthCss,
  clampSidebarWidth,
  readCssDefaultSidebarWidth,
  readPersistedWidth,
  shouldCloseSidebarForViewport,
  writePersistedWidth,
} from "@/lib/sidebar-layout";

function resolveInitialWidth(): number {
  const persisted = readPersistedWidth();
  if (persisted != null) return persisted;
  try {
    const fromConfig = getUiConfig().sidebar.width;
    if (Number.isFinite(fromConfig) && fromConfig > 0) {
      return clampSidebarWidth(fromConfig);
    }
  } catch {
    /* config optional in tests */
  }
  return readCssDefaultSidebarWidth();
}

export function useSidebarLayout() {
  const [isOpen, setIsOpen] = useState(true);
  const [widthPx, setWidthPx] = useState(280);
  const [isResizing, setIsResizing] = useState(false);
  const widthRef = useRef(280);
  const isOpenRef = useRef(true);
  const hydratedRef = useRef(false);

  useLayoutEffect(() => {
    const w = resolveInitialWidth();
    setWidthPx(w);
    widthRef.current = w;
    applySidebarWidthCss(w);
    hydratedRef.current = true;

    if (typeof window !== "undefined" && shouldCloseSidebarForViewport(window.innerWidth, w)) {
      setIsOpen(false);
      isOpenRef.current = false;
    }
  }, []);

  useEffect(() => {
    isOpenRef.current = isOpen;
  }, [isOpen]);

  useEffect(() => {
    if (!hydratedRef.current) return;
    widthRef.current = widthPx;
    applySidebarWidthCss(widthPx);
  }, [widthPx]);

  const evaluateViewport = useCallback(() => {
    if (typeof window === "undefined") return;
    if (shouldCloseSidebarForViewport(window.innerWidth, widthRef.current) && isOpenRef.current) {
      setIsOpen(false);
      isOpenRef.current = false;
    }
  }, []);

  useEffect(() => {
    let t: ReturnType<typeof setTimeout> | null = null;
    const onResize = () => {
      if (t) clearTimeout(t);
      t = setTimeout(() => evaluateViewport(), 100);
    };
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      if (t) clearTimeout(t);
    };
  }, [evaluateViewport]);

  const setWidth = useCallback((px: number) => {
    const clamped = clampSidebarWidth(px);
    setWidthPx(clamped);
    widthRef.current = clamped;
    applySidebarWidthCss(clamped);
  }, []);

  const onResizeDrag = useCallback((px: number) => {
    setIsResizing(true);
    document.documentElement.classList.add("sidebar-is-resizing");
    const visual = Math.min(SIDEBAR_MAX_WIDTH, Math.max(0, Math.round(px)));
    if (typeof document !== "undefined") {
      document.documentElement.style.setProperty("--sidebar-width", `${visual}px`);
    }
    setWidthPx(visual);
    widthRef.current = visual;
  }, []);

  const onResizeEnd = useCallback(
    (finalWidth: number) => {
      setIsResizing(false);
      document.documentElement.classList.remove("sidebar-is-resizing");

      if (finalWidth < SIDEBAR_COLLAPSE_WIDTH) {
        const lastGood =
          readPersistedWidth() ??
          (widthRef.current >= SIDEBAR_COLLAPSE_WIDTH
            ? clampSidebarWidth(widthRef.current)
            : resolveInitialWidth());
        setWidth(lastGood);
        writePersistedWidth(lastGood);
        setIsOpen(false);
        isOpenRef.current = false;
        return;
      }

      const clamped = clampSidebarWidth(finalWidth);
      setWidth(clamped);
      writePersistedWidth(clamped);

      if (typeof window !== "undefined" && shouldCloseSidebarForViewport(window.innerWidth, clamped)) {
        setIsOpen(false);
        isOpenRef.current = false;
      }
    },
    [setWidth]
  );

  const toggle = useCallback(() => {
    setIsOpen((prev) => {
      const next = !prev;
      isOpenRef.current = next;
      if (next && typeof window !== "undefined") {
        if (shouldCloseSidebarForViewport(window.innerWidth, widthRef.current)) {
          isOpenRef.current = false;
          return false;
        }
      }
      return next;
    });
  }, []);

  const close = useCallback(() => {
    setIsOpen(false);
    isOpenRef.current = false;
  }, []);

  const open = useCallback(() => {
    if (typeof window !== "undefined" && shouldCloseSidebarForViewport(window.innerWidth, widthRef.current)) {
      setIsOpen(false);
      isOpenRef.current = false;
      return;
    }
    setIsOpen(true);
    isOpenRef.current = true;
  }, []);

  return {
    isOpen,
    setIsOpen,
    toggle,
    close,
    open,
    widthPx,
    setWidth,
    onResizeDrag,
    onResizeEnd,
    isResizing,
  };
}