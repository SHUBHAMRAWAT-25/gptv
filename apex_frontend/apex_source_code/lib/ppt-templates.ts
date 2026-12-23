import { PptTemplate } from '@/components/PresentationWizard/types';

/**
 * Themes shown in the picker. Keep in sync with SELECTABLE_THEMES in the backend
 * (apex_ppt/themes.py). Ids are stored in saved decks, so some differ from the label.
 */
export const FALLBACK_TEMPLATES: PptTemplate[] = [
  {
    id: 'nse_corporate',
    label: 'NSE Corporate',
    description: 'Navy cover, orange and red accents',
    bestFor: 'Internal and regulatory decks',
    category: 'nse',
    dark: false,
    isDefault: true,
    palette: { bg: '#F7F8FA', title: '#1A1F5C', accent: '#E86A17', secondary: '#C4281C', body: '#1E243A' },
    fonts: { title: 'Calibri', body: 'Calibri' },
  },
  {
    id: 'nse_blue',
    label: 'NSE Blue',
    description: 'Navy cover, clean blue accents',
    bestFor: 'Circulars and formal reports',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#FFFFFF', title: '#003366', accent: '#0066CC', secondary: '#0099CC', body: '#333333' },
    fonts: { title: 'Calibri', body: 'Calibri' },
  },
  {
    id: 'dark_neutral',
    label: 'NSE Dark',
    description: 'Dark slides, sky-blue accents',
    bestFor: 'Presenting on screen',
    category: 'nse',
    dark: true,
    isDefault: false,
    palette: { bg: '#111827', title: '#F9FAFB', accent: '#38BDF8', secondary: '#64748B', body: '#E5E7EB' },
    fonts: { title: 'Calibri', body: 'Calibri' },
  },
  {
    id: 'bcg_green',
    label: 'NSE Green',
    description: 'Green cover, gold accents',
    bestFor: 'Strategy and sustainability',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#FFFFFF', title: '#004B3B', accent: '#009A44', secondary: '#C2A33F', body: '#2B2B2B' },
    fonts: { title: 'Arial', body: 'Arial' },
  },
  {
    id: 'light_neutral',
    label: 'NSE Grey',
    description: 'Slate cover, soft grey slides',
    bestFor: 'Handouts and reading decks',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#F5F6F8', title: '#374151', accent: '#64748B', secondary: '#94A3B8', body: '#374151' },
    fonts: { title: 'Calibri', body: 'Calibri' },
  },
  {
    id: 'nse_indigo',
    label: 'NSE Indigo',
    description: 'Purple cover, teal and orange accents',
    bestFor: 'Leadership and program reviews',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#FFFFFF', title: '#302565', accent: '#302565', secondary: '#E66F25', body: '#2A2440' },
    fonts: { title: 'Poppins', body: 'Calibri' },
  },
  {
    id: 'bain_red',
    label: 'NSE Red',
    description: 'Black cover, bold red accents',
    bestFor: 'High-impact proposals',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#FFFFFF', title: '#1A1A1A', accent: '#CC0000', secondary: '#4A5A6A', body: '#333333' },
    fonts: { title: 'Times New Roman', body: 'Calibri' },
  },
];

export function sortTemplates(templates: PptTemplate[]): PptTemplate[] {
  const categoryOrder: Record<string, number> = {
    nse: 1,
    consulting: 2,
    general: 3,
    dark: 4,
  };

  return [...templates].sort((a, b) => {
    if (a.isDefault && !b.isDefault) return -1;
    if (!a.isDefault && b.isDefault) return 1;

    const orderA = categoryOrder[a.category] || 99;
    const orderB = categoryOrder[b.category] || 99;
    if (orderA !== orderB) return orderA - orderB;

    return a.label.localeCompare(b.label);
  });
}

export async function fetchPptTemplates(): Promise<PptTemplate[]> {
  try {
    const res = await fetch('/api/ppt/templates', {
      method: 'GET',
      headers: { 'Content-Type': 'application/json' },
    });
    if (!res.ok) {
      return FALLBACK_TEMPLATES;
    }
    const data = await res.json();
    if (Array.isArray(data.templates) && data.templates.length > 0) {
      return sortTemplates(data.templates);
    }
    return FALLBACK_TEMPLATES;
  } catch {
    return FALLBACK_TEMPLATES;
  }
}
