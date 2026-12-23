import React, { useState } from 'react';
import { ChevronDown, Presentation, Sparkles } from 'lucide-react';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import type { PptLayoutBias } from '@/lib/ppt-design-options';
import { cn } from '@/lib/utils';
import { LayoutStyleSelect } from './LayoutStyleSelect';
import { TemplateCarousel } from './TemplateCarousel';
import { PptTemplate } from './types';

interface ThemePickerProps {
  templates: PptTemplate[];
  /** Template id, or "auto" to let APEX choose. */
  value: string;
  onChange: (id: string) => void;
  layoutBias: PptLayoutBias;
  onLayoutBiasChange: (value: PptLayoutBias) => void;
  /** Set when a deck is open: the pick restyles that deck once the user confirms. */
  onApplyToDeck?: (template: PptTemplate) => void;
  applyDisabled?: boolean;
}

/** Miniature of a deck: cover on the left, content slide on the right. */
const ThemeSwatch: React.FC<{ template?: PptTemplate; className?: string }> = ({ template, className }) => {
  if (!template) {
    return (
      <span className={cn('flex shrink-0 items-center justify-center rounded bg-primary text-white', className)}>
        <Sparkles className="h-1/2 w-1/2" />
      </span>
    );
  }
  const { palette, dark } = template;
  return (
    <span
      aria-hidden
      className={cn('flex shrink-0 overflow-hidden rounded border border-black/15 dark:border-white/25', className)}
    >
      <span className="h-full w-1/2" style={{ backgroundColor: dark ? palette.bg : palette.title }} />
      <span className="flex h-full w-1/2 flex-col justify-center gap-[12%] px-[8%]" style={{ backgroundColor: palette.bg }}>
        <span className="h-1/4 w-full" style={{ backgroundColor: palette.accent }} />
        <span className="h-1/4 w-full" style={{ backgroundColor: palette.secondary }} />
      </span>
    </span>
  );
};

/** Theme button next to the Presentation bubble; opens the template carousel. */
export const ThemePicker: React.FC<ThemePickerProps> = ({
  templates,
  value,
  onChange,
  layoutBias,
  onLayoutBiasChange,
  onApplyToDeck,
  applyDisabled = false,
}) => {
  const selected = templates.find((t) => t.id === value);
  const selectedLabel = selected?.label ?? (onApplyToDeck ? 'Change theme' : 'Let APEX decide');

  // With a deck open, a click only marks the choice; "Apply theme" sends it.
  const [draftId, setDraftId] = useState(value);
  const draft = templates.find((t) => t.id === draftId);
  const carouselId = onApplyToDeck ? draftId : selected?.id ?? 'auto';

  return (
    <Dialog onOpenChange={(open) => { if (open) setDraftId(value); }}>
      <DialogTrigger asChild>
        <button
          type="button"
          aria-label={`Presentation theme: ${selectedLabel}`}
          className="flex h-7 min-w-0 items-center gap-2 rounded-full border border-gray-200 bg-white pl-2 pr-2.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200 dark:hover:bg-gray-700 sm:h-8 sm:text-sm md:h-9"
        >
          <ThemeSwatch template={selected} className="h-4 w-7" />
          <span className="truncate">{selectedLabel}</span>
          <ChevronDown className="h-3.5 w-3.5 shrink-0 opacity-60" />
        </button>
      </DialogTrigger>
      <DialogContent className="max-w-[660px] sm:max-w-[660px] w-[94vw] max-h-[88vh] flex flex-col rounded-2xl p-5 sm:p-6 shadow-2xl border border-zinc-800 bg-[#18181B] text-white overflow-hidden outline-none gap-0 [&>button]:text-zinc-400 [&>button]:hover:text-white">
        <div className="flex items-center gap-3 pr-6">
          <div className="w-8 h-8 rounded-full bg-[#E86311] flex items-center justify-center shrink-0 text-white shadow-xs">
            <Presentation className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <DialogTitle className="text-base font-semibold text-white tracking-tight leading-tight">
              {onApplyToDeck ? 'Change the look of this deck' : 'Pick a look for your deck'}
            </DialogTitle>
            <DialogDescription className="text-xs text-zinc-400 mt-0.5 leading-normal">
              {onApplyToDeck
                ? 'Your slides stay the same. You get a new version in the theme you pick.'
                : 'Not sure? Choose Let APEX decide and it will pick one that fits your content.'}
            </DialogDescription>
          </div>
        </div>

        <div className="-mx-1 mt-3 min-h-0 overflow-y-auto p-1">
          <TemplateCarousel
            templates={templates}
            selectedId={carouselId}
            onSelect={onApplyToDeck ? setDraftId : onChange}
            includeAuto={!onApplyToDeck}
          />
          {!onApplyToDeck && (
            <LayoutStyleSelect value={layoutBias} onChange={onLayoutBiasChange} className="mt-4" />
          )}
        </div>

        <div className="border-t border-zinc-800/80 my-3" />

        <div className="flex justify-end">
          <DialogClose asChild>
            <button
              type="button"
              disabled={!!onApplyToDeck && (applyDisabled || !draft || draft.id === value)}
              onClick={() => { if (draft) onApplyToDeck?.(draft); }}
              className="px-5 py-1.5 rounded-lg bg-[#4F46E5] hover:bg-[#4338CA] text-white font-medium text-xs shadow-xs cursor-pointer transition-colors disabled:cursor-not-allowed disabled:opacity-40"
            >
              {onApplyToDeck ? 'Apply theme' : 'Done'}
            </button>
          </DialogClose>
        </div>
      </DialogContent>
    </Dialog>
  );
};
