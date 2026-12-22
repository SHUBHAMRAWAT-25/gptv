/**
 * Skeleton loader for the conversation list sidebar.
 * Shown while conversations are being fetched — prevents blank sidebar flash.
 */
"use client";

import React from "react";

interface SkeletonLineProps {
  width?: string;
  height?: string;
  borderRadius?: string;
}

function SkeletonLine({
  width = "100%",
  height = "1rem",
  borderRadius = "0.375rem",
}: SkeletonLineProps) {
  return (
    <div
      aria-hidden="true"
      style={{
        width,
        height,
        borderRadius,
        background:
          "linear-gradient(90deg, var(--muted, #e5e7eb) 25%, var(--muted-foreground, #d1d5db) 50%, var(--muted, #e5e7eb) 75%)",
        backgroundSize: "200% 100%",
        animation: "apex-skeleton-shimmer 1.5s infinite",
      }}
    />
  );
}

function SkeletonChatItem() {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "0.375rem",
        padding: "0.625rem 0.75rem",
        borderRadius: "0.5rem",
      }}
    >
      <SkeletonLine width="75%" height="0.875rem" />
      <SkeletonLine width="50%" height="0.75rem" />
    </div>
  );
}

interface SkeletonChatListProps {
  count?: number;
}

export function SkeletonChatList({ count = 5 }: SkeletonChatListProps) {
  return (
    <div
      role="status"
      aria-label="Loading conversations..."
      style={{ display: "flex", flexDirection: "column", gap: "0.25rem", padding: "0.5rem" }}
    >
      <style>{`
        @keyframes apex-skeleton-shimmer {
          0%   { background-position: 200% 0; }
          100% { background-position: -200% 0; }
        }
      `}</style>
      {Array.from({ length: count }).map((_, i) => (
        <SkeletonChatItem key={i} />
      ))}
      <span className="sr-only">Loading conversations…</span>
    </div>
  );
}

export default SkeletonChatList;
