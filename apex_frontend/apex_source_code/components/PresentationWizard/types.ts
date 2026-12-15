import type { PptBgStyle, PptLayoutBias } from '@/lib/ppt-design-options';

export type PptSourceMode = "documents" | "none";

export interface PptTemplate {
  id: string; // "nse_corporate" | ... (server-validated)
  label: string;
  description: string;
  bestFor?: string;
  category: "nse" | "consulting" | "general" | "dark";
  dark: boolean;
  isDefault: boolean;
  palette: { bg: string; title: string; accent: string; secondary: string; body: string };
  fonts: { title: string; body: string };
}

export interface PptWizardOptions {
  template: string; // template id or "auto"
  sourceMode: PptSourceMode; // "documents" covers uploaded files AND pasted text
  forceNew: true; // wizard always means a brand-new deck
  layoutBias?: PptLayoutBias; // layout style; "auto" when omitted
  bgStyle?: PptBgStyle; // background; "auto" when omitted
}

export interface PptWizardResult {
  options: PptWizardOptions;
  files: File[];
}

export type WizardSourceOption = "upload" | "paste" | "none";
