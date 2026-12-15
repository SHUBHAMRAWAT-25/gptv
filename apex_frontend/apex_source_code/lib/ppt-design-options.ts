/**
 * Presentation design options for the Presentation Wizard (PPT Generation).
 * Values must stay in sync with the backend: apex_ppt/planner.py (layout styles)
 * and apex_ppt/themes.py (theme ids).
 */

export type PptLayoutBias = "auto" | "consulting" | "narrative" | "data" | "minimal";
export type PptBgStyle = "auto" | "light" | "dark" | "brand" | "neon";

export const PPT_LAYOUT_BIAS_OPTIONS: { id: PptLayoutBias; label: string; hint: string }[] = [
  { id: "auto", label: "Auto", hint: "APEX picks the best layout for each slide" },
  { id: "consulting", label: "Consulting", hint: "Matrices, cards and recommendations" },
  { id: "narrative", label: "Narrative", hint: "Bullets, story and timelines" },
  { id: "data", label: "Data", hint: "Charts, KPIs and tables" },
  { id: "minimal", label: "Minimal", hint: "Simple title and text slides" },
];

export const PPT_BG_STYLE_OPTIONS: { id: PptBgStyle; label: string; theme: string | null }[] = [
  { id: "auto", label: "From template", theme: null },
  { id: "light", label: "Light", theme: "light_neutral" },
  { id: "dark", label: "Dark", theme: "dark_neutral" },
  { id: "brand", label: "NSE Brand", theme: "nse_indigo" },
  { id: "neon", label: "Neon", theme: "startup_dark" },
];

/** Template that a background choice selects (null = keep the chosen template). */
export function themeForBackground(bg: PptBgStyle): string | null {
  return PPT_BG_STYLE_OPTIONS.find((o) => o.id === bg)?.theme ?? null;
}

export function isPptLayoutBias(value: unknown): value is PptLayoutBias {
  return PPT_LAYOUT_BIAS_OPTIONS.some((o) => o.id === value);
}

export function isPptBgStyle(value: unknown): value is PptBgStyle {
  return PPT_BG_STYLE_OPTIONS.some((o) => o.id === value);
}
