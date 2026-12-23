import React from 'react';
import { PPT_LAYOUT_BIAS_OPTIONS, type PptLayoutBias } from '@/lib/ppt-design-options';
import { cn } from '@/lib/utils';

interface LayoutStyleSelectProps {
  value: PptLayoutBias;
  onChange: (value: PptLayoutBias) => void;
  className?: string;
}

/** Layout style dropdown, shared by the theme dialog and the source data dialog. */
export const LayoutStyleSelect: React.FC<LayoutStyleSelectProps> = ({ value, onChange, className }) => (
  <label className={cn('block text-xs font-medium text-zinc-400', className)}>
    Layout style
    <select
      aria-label="Presentation layout style"
      value={value}
      onChange={(e) => onChange(e.target.value as PptLayoutBias)}
      className="mt-1 block h-8 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2 text-xs text-white focus:outline-none focus:ring-1 focus:ring-[#4F46E5]"
    >
      {PPT_LAYOUT_BIAS_OPTIONS.map((o) => (
        <option key={o.id} value={o.id}>{o.label}</option>
      ))}
    </select>
    <span className="mt-1 block font-normal text-zinc-500">
      {PPT_LAYOUT_BIAS_OPTIONS.find((o) => o.id === value)?.hint}
    </span>
  </label>
);
