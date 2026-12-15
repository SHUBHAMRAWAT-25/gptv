import { PptTemplate } from '@/components/PresentationWizard/types';

export const FALLBACK_TEMPLATES: PptTemplate[] = [
  {
    id: 'nse_corporate',
    label: 'NSE Corporate',
    description: 'NSE brand look. Navy titles, orange accent.',
    category: 'nse',
    dark: false,
    isDefault: true,
    palette: {
      bg: '#F7F8FA',
      title: '#1A1F5C',
      accent: '#E86A17',
      secondary: '#C4281C',
      body: '#1E243A',
    },
    fonts: {
      title: 'Calibri',
      body: 'Calibri',
    },
  },
  {
    id: 'nse_blue',
    label: 'NSE Blue',
    description: 'Clean formal blue',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: {
      bg: '#FFFFFF',
      title: '#003366',
      accent: '#0066CC',
      secondary: '#0099CC',
      body: '#333333',
    },
    fonts: {
      title: 'Calibri',
      body: 'Calibri',
    },
  },
  {
    id: 'nse_dark_blue',
    label: 'NSE Dark Blue',
    description: 'Board and regulatory',
    bestFor: 'Board and regulatory',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: {
      bg: '#FFFFFF',
      title: '#0A2540',
      accent: '#0052CC',
      secondary: '#0052CC',
      body: '#333333',
    },
    fonts: {
      title: 'Calibri',
      body: 'Calibri',
    },
  },
  {
    id: 'nse_professional',
    label: 'NSE Professional',
    description: 'Bold accent',
    bestFor: 'Bold accent',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: {
      bg: '#FFFFFF',
      title: '#1A1A2E',
      accent: '#E02424',
      secondary: '#E02424',
      body: '#333333',
    },
    fonts: {
      title: 'Calibri',
      body: 'Calibri',
    },
  },
  {
    id: 'mckinsey_blue',
    label: 'McKinsey Blue',
    description: 'Consulting style',
    bestFor: 'Consulting style',
    category: 'consulting',
    dark: false,
    isDefault: false,
    palette: {
      bg: '#FFFFFF',
      title: '#051C2C',
      accent: '#2251FF',
      secondary: '#2251FF',
      body: '#333333',
    },
    fonts: {
      title: 'Georgia',
      body: 'Calibri',
    },
  },
  {
    id: 'bcg_green',
    label: 'BCG Green',
    description: 'Consulting style, green accent',
    category: 'consulting',
    dark: false,
    isDefault: false,
    palette: {
      bg: '#FFFFFF',
      title: '#004B3B',
      accent: '#009A44',
      secondary: '#C2A33F',
      body: '#2B2B2B',
    },
    fonts: {
      title: 'Arial',
      body: 'Arial',
    },
  },
  {
    id: 'bain_red',
    label: 'Bain Red',
    description: 'Editorial, red accent',
    category: 'consulting',
    dark: false,
    isDefault: false,
    palette: {
      bg: '#FFFFFF',
      title: '#1A1A1A',
      accent: '#CC0000',
      secondary: '#4A5A6A',
      body: '#333333',
    },
    fonts: {
      title: 'Times New Roman',
      body: 'Calibri',
    },
  },
  {
    id: 'corporate_neutral',
    label: 'Corporate Neutral',
    description: 'Safe for any audience',
    category: 'general',
    dark: false,
    isDefault: false,
    palette: {
      bg: '#FFFFFF',
      title: '#1F3A5F',
      accent: '#3A6EA5',
      secondary: '#F2994A',
      body: '#333333',
    },
    fonts: {
      title: 'Calibri',
      body: 'Calibri',
    },
  },
  {
    id: 'startup_dark',
    label: 'Startup Dark',
    description: 'Dark background, bright accents',
    category: 'dark',
    dark: true,
    isDefault: false,
    palette: {
      bg: '#0F1117',
      title: '#FFFFFF',
      accent: '#7DF9FF',
      secondary: '#FF5E78',
      body: '#E4E6EB',
    },
    fonts: {
      title: 'Segoe UI',
      body: 'Segoe UI',
    },
  },
  {
    id: 'nse_indigo',
    label: 'NSE Indigo',
    description: 'NSE reference design: indigo headings, orange kicker',
    bestFor: 'Leadership and program reviews',
    category: 'nse',
    dark: false,
    isDefault: false,
    palette: { bg: '#FFFFFF', title: '#302565', accent: '#302565', secondary: '#E66F25', body: '#2A2440' },
    fonts: { title: 'Poppins', body: 'Calibri' },
  },
  {
    id: 'light_neutral',
    label: 'Light Neutral',
    description: 'Soft grey, low-contrast and calm',
    bestFor: 'Reading decks and handouts',
    category: 'general',
    dark: false,
    isDefault: false,
    palette: { bg: '#F5F6F8', title: '#374151', accent: '#64748B', secondary: '#94A3B8', body: '#374151' },
    fonts: { title: 'Calibri', body: 'Calibri' },
  },
  {
    id: 'dark_neutral',
    label: 'Dark Neutral',
    description: 'Charcoal background, sky-blue accents',
    bestFor: 'Screen presentations in dim rooms',
    category: 'dark',
    dark: true,
    isDefault: false,
    palette: { bg: '#111827', title: '#F9FAFB', accent: '#38BDF8', secondary: '#64748B', body: '#E5E7EB' },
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
