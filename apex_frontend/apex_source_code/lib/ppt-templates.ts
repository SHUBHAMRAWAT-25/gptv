import { PptTemplate } from '@/features/presentation/types';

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
    palette: { bg: '#F4F5FB', title: '#1A1F5C', accent: '#E86A17', secondary: '#C4281C', body: '#1E243A' },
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
    palette: { bg: '#EFF5FC', title: '#003366', accent: '#0066CC', secondary: '#0099CC', body: '#333333' },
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
    description: 'Green cover, soft green slides',
    bestFor: 'Strategy and sustainability',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#EFF8F2', title: '#004B3B', accent: '#00803A', secondary: '#C2A33F', body: '#2B2B2B' },
    fonts: { title: 'Calibri', body: 'Calibri' },
  },
  {
    id: 'light_neutral',
    label: 'NSE Grey',
    description: 'Slate cover, teal accents',
    bestFor: 'Handouts and reading decks',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#F3F5F7', title: '#1F2937', accent: '#0F766E', secondary: '#64748B', body: '#374151' },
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
    palette: { bg: '#F1F2FB', title: '#302565', accent: '#302565', secondary: '#E66F25', body: '#2A2440' },
    fonts: { title: 'Poppins', body: 'Calibri' },
  },
  {
    id: 'bain_red',
    label: 'NSE Red',
    description: 'Charcoal cover, soft red slides',
    bestFor: 'High-impact proposals',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#FCF3F3', title: '#2B2B2B', accent: '#C8102E', secondary: '#4A5A6A', body: '#333333' },
    fonts: { title: 'Calibri', body: 'Calibri' },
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
