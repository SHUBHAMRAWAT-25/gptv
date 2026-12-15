const STORAGE_KEY = 'apex_ppt_wizard_last_template';

export function getLastUsedTemplate(): string | null {
  if (typeof window === 'undefined') {
    return null;
  }
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setLastUsedTemplate(templateId: string): void {
  if (typeof window === 'undefined') {
    return;
  }
  try {
    window.localStorage.setItem(STORAGE_KEY, templateId);
  } catch {
    // Ignore quota or private browsing errors
  }
}
