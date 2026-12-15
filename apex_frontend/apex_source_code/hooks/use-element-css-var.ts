"use client";

import { useLayoutEffect, type RefObject } from "react";

/**
 * Keeps a CSS custom property in sync with an element's rendered height.
 * Used so the fixed header / composer never cover page content across screen sizes.
 */
export function useElementCssVar(
  ref: RefObject<HTMLElement | null>,
  varName: string,
  extraPx = 0
) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof window === "undefined") return;

    const apply = () => {
      const h = Math.ceil(el.getBoundingClientRect().height) + extraPx;
      if (h > 0) {
        document.documentElement.style.setProperty(varName, `${h}px`);
      }
    };

    apply();
    const ro = new ResizeObserver(apply);
    ro.observe(el);
    window.addEventListener("resize", apply);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", apply);
    };
  });
}
