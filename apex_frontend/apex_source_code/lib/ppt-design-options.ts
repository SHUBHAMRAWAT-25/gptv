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

const PPT_BG_STYLES: readonly string[] = ["auto", "light", "dark", "brand", "neon"];

export function isPptLayoutBias(value: unknown): value is PptLayoutBias {
  return PPT_LAYOUT_BIAS_OPTIONS.some((o) => o.id === value);
}

export function isPptBgStyle(value: unknown): value is PptBgStyle {
  return typeof value === "string" && PPT_BG_STYLES.includes(value);
}
