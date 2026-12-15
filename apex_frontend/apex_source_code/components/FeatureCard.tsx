"use client";

import React, { useState, useEffect } from "react";
import { useTheme } from "next-themes";
import { cn } from "@/lib/utils";
import { LucideIcon } from "lucide-react";

interface FeatureCardProps {
  title: string;
  description: string;
  icon: LucideIcon;
  variant: "purple" | "orange" | "blue" | "pink" | "green";
  isActive?: boolean;
  disabled?: boolean;
  onClick?: () => void;
  className?: string;
}

const variantStyles = {
  purple: {
    active: "bg-primary text-primary-foreground",
    inactive: "bg-card border border-border hover:border-primary/50 hover:bg-primary/5",
    iconBg: "bg-feature-purple-light",
    iconColor: "text-feature-purple",
  },
  orange: {
    active: "bg-primary text-primary-foreground",
    inactive: "bg-card border border-border hover:border-primary/50 hover:bg-primary/5",
    iconBg: "bg-feature-orange-light",
    iconColor: "text-feature-orange",
  },
  blue: {
    active: "bg-primary text-primary-foreground",
    inactive: "bg-card border border-border hover:border-primary/50 hover:bg-primary/5",
    iconBg: "bg-feature-blue-light",
    iconColor: "text-feature-blue",
  },
  pink: {
    active: "bg-primary text-primary-foreground",
    inactive: "bg-card border border-border hover:border-primary/50 hover:bg-primary/5",
    iconBg: "bg-feature-pink-light",
    iconColor: "text-feature-pink",
  },
  green: {
    active: "bg-primary text-primary-foreground",
    inactive: "bg-card border border-border hover:border-primary/50 hover:bg-primary/5",
    iconBg: "bg-emerald-50 dark:bg-emerald-950/40",
    iconColor: "text-emerald-600 dark:text-emerald-400",
  },
};

export function FeatureCard({
  title,
  description,
  icon: Icon,
  variant,
  isActive = false,
  disabled = false,
  onClick,
  className,
}: FeatureCardProps) {
  const { theme } = useTheme();
  const [mounted, setMounted] = useState(false);
  const styles = variantStyles[variant] || variantStyles.purple;

  useEffect(() => {
    setMounted(true);
  }, []);

  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "flex flex-col gap-1 sm:gap-1.5 lg:gap-2 rounded-lg p-1.5 sm:p-2 lg:p-3 text-left transition-[background-color,color,box-shadow] duration-150",
        isActive ? styles.active : styles.inactive,
        disabled
          ? "cursor-not-allowed opacity-60"
          : "cursor-pointer",
        className
      )}
      title={disabled ? "Coming soon" : undefined}
      style={{
        borderRadius: "8px",
        backgroundColor: isActive ? undefined : (mounted && theme === "dark" ? "hsl(240 10% 6%)" : "#FFF"),
        boxShadow: "0 0 15px 0 rgba(0,0,0,0.05)",
      }}
    >
      <div className="flex items-center gap-1.5 sm:gap-2 min-w-0">
        <div
          className={cn(
            "w-6 h-6 sm:w-7 sm:h-7 lg:w-8 lg:h-8 rounded-lg flex items-center justify-center flex-shrink-0",
            isActive ? "bg-primary-foreground/20" : styles.iconBg
          )}
        >
          {Icon && <Icon
            className={cn(
              "h-3 w-3 sm:h-3.5 sm:w-3.5 lg:h-4 lg:w-4",
              isActive ? "text-primary-foreground" : styles.iconColor
            )}
          />}
        </div>
        <h3
          className={cn(
            "font-semibold text-[11px] sm:text-xs lg:text-sm leading-tight line-clamp-2 break-words min-w-0",
            isActive ? "text-primary-foreground" : "text-foreground"
          )}
          title={title}
        >
          {title}
        </h3>
      </div>
      {description ? (
        <p
          className={cn(
            "text-[10px] sm:text-[11px] lg:text-xs leading-snug line-clamp-2 short:line-clamp-1",
            isActive ? "text-primary-foreground/80" : "text-muted-foreground"
          )}
          title={description}
        >
          {description}
        </p>
      ) : null}
    </button>
  );
}