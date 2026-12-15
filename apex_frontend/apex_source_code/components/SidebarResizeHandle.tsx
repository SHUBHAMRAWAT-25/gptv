"use client";

import { useCallback, useRef } from "react";
import { cn } from "@/lib/utils";

type SidebarResizeHandleProps = {
  disabled?: boolean;
  onWidthChange: (widthPx: number) => void;
  onResizeEnd: (widthPx: number) => void;
};

export function SidebarResizeHandle({
  disabled,
  onWidthChange,
  onResizeEnd,
}: SidebarResizeHandleProps) {
  const startXRef = useRef(0);
  const startWidthRef = useRef(0);

  const onPointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (disabled) return;
      e.preventDefault();
      e.stopPropagation();
      const target = e.currentTarget;
      target.setPointerCapture(e.pointerId);
      startXRef.current = e.clientX;
      const root = getComputedStyle(document.documentElement)
        .getPropertyValue("--sidebar-width")
        .trim();
      startWidthRef.current = parseFloat(root) || 280;

      const onMove = (ev: PointerEvent) => {
        const delta = ev.clientX - startXRef.current;
        onWidthChange(startWidthRef.current + delta);
      };

      const onUp = (ev: PointerEvent) => {
        target.releasePointerCapture(ev.pointerId);
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        window.removeEventListener("pointercancel", onUp);
        const delta = ev.clientX - startXRef.current;
        onResizeEnd(startWidthRef.current + delta);
      };

      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
      window.addEventListener("pointercancel", onUp);
    },
    [disabled, onResizeEnd, onWidthChange]
  );

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize sidebar"
      onPointerDown={onPointerDown}
      onClick={(e) => e.stopPropagation()}
      className={cn(
        "absolute top-0 right-0 z-50 h-full w-1.5 translate-x-1/2 cursor-col-resize touch-none",
        "hover:bg-sidebar-border/80 active:bg-primary/30",
        "hidden sm:block",
        disabled && "pointer-events-none opacity-0"
      )}
    />
  );
}