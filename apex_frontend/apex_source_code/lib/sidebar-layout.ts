/** Sidebar width + viewport rules (shared by main chat and helpdesk). */

export const SIDEBAR_WIDTH_STORAGE_KEY = "apex.sidebar.widthPx";

/** Draggable width clamp (px). */
export const SIDEBAR_MIN_WIDTH = 220;
export const SIDEBAR_MAX_WIDTH = 420;

/** Below this width on pointer-up → close sidebar (px). */
export const SIDEBAR_COLLAPSE_WIDTH = 200;

/** Tailwind `sm` — overlay mode below this. */
export const SIDEBAR_VIEWPORT_CLOSE_PX = 768;

/** Close open sidebar if viewport cannot fit sidebar + main chat (px). */
export const SIDEBAR_MIN_MAIN_CONTENT_PX = 480;

export function clampSidebarWidth(px: number): number {
  return Math.round(Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, px)));
}

export function readPersistedWidth(): number | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(SIDEBAR_WIDTH_STORAGE_KEY);
    if (raw == null) return null;
    const n = Number(raw);
    if (!Number.isFinite(n) || n <= 0) return null;
    return clampSidebarWidth(n);
  } catch {
    return null;
  }
}

export function writePersistedWidth(px: number): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(SIDEBAR_WIDTH_STORAGE_KEY, String(clampSidebarWidth(px)));
  } catch {
    /* ignore quota / private mode */
  }
}

export function applySidebarWidthCss(px: number): void {
  if (typeof document === "undefined") return;
  document.documentElement.style.setProperty("--sidebar-width", `${clampSidebarWidth(px)}px`);
}

/** CSS breakpoint default when no persisted width (read computed custom property). */
export function readCssDefaultSidebarWidth(): number {
  if (typeof window === "undefined") return SIDEBAR_MIN_WIDTH;
  const v = getComputedStyle(document.documentElement).getPropertyValue("--sidebar-width").trim();
  const n = parseFloat(v);
  if (Number.isFinite(n) && n > 0) return clampSidebarWidth(n);
  return clampSidebarWidth(280);
}

export function shouldCloseSidebarForViewport(viewportWidth: number, sidebarWidth: number): boolean {
  if (viewportWidth < SIDEBAR_VIEWPORT_CLOSE_PX) return true;
  if (viewportWidth < sidebarWidth + SIDEBAR_MIN_MAIN_CONTENT_PX) return true;
  return false;
}