import React, { useState, useMemo } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { TemplatePreview } from './TemplatePreview';
import { PptTemplate } from './types';
import { cn } from '@/lib/utils';

interface TemplateCarouselProps {
  templates: PptTemplate[];
  selectedId: string;
  onSelect: (id: string) => void;
  /** Offer "Let APEX decide" as the first card. */
  includeAuto?: boolean;
}

const AUTO_TEMPLATE: PptTemplate = {
  id: 'auto',
  label: 'Let APEX decide',
  description: 'Topic & audience guided',
  bestFor: 'Topic & audience guided',
  category: 'general',
  dark: true,
  isDefault: false,
  palette: {
    bg: '#0F172A',
    title: '#FFFFFF',
    accent: '#E86A17',
    secondary: '#3B82F6',
    body: '#E2E8F0',
  },
  fonts: {
    title: 'Calibri',
    body: 'Calibri',
  },
};

export const TemplateCarousel: React.FC<TemplateCarouselProps> = ({
  templates,
  selectedId,
  onSelect,
  includeAuto = true,
}) => {
  const allItems = useMemo(
    () => (includeAuto ? [AUTO_TEMPLATE, ...templates] : templates),
    [includeAuto, templates]
  );
  const itemsPerPage = 3;
  const totalPages = Math.ceil(allItems.length / itemsPerPage);

  // Initialize page based on selectedId or default to 0
  const [currentPage, setCurrentPage] = useState<number>(() => {
    const idx = allItems.findIndex((t) => t.id === selectedId);
    return idx >= 0 ? Math.floor(idx / itemsPerPage) : 0;
  });

  const [prevSelectedId, setPrevSelectedId] = useState(selectedId);
  if (prevSelectedId !== selectedId) {
    setPrevSelectedId(selectedId);
    const idx = allItems.findIndex((t) => t.id === selectedId);
    if (idx >= 0) {
      setCurrentPage(Math.floor(idx / itemsPerPage));
    }
  }

  const canScrollPrev = currentPage > 0;
  const canScrollNext = currentPage < totalPages - 1;

  const handlePrev = () => {
    if (canScrollPrev) {
      setCurrentPage((prev) => prev - 1);
    }
  };

  const handleNext = () => {
    if (canScrollNext) {
      setCurrentPage((prev) => prev + 1);
    }
  };

  const visibleItems = allItems.slice(
    currentPage * itemsPerPage,
    currentPage * itemsPerPage + itemsPerPage
  );

  return (
    <div
      className="w-full select-none"
      role="region"
      aria-roledescription="carousel"
      aria-label="Presentation templates"
    >
      {/* Carousel Row with flanking Navigation Buttons */}
      <div className="flex items-center gap-2.5 w-full">
        {/* Left Arrow */}
        <button
          type="button"
          onClick={handlePrev}
          disabled={!canScrollPrev}
          aria-label="Previous templates"
          className={cn(
            'w-9 h-9 rounded-lg border border-zinc-700 bg-zinc-900/80 text-zinc-300 flex items-center justify-center shrink-0 transition-colors',
            canScrollPrev
              ? 'hover:bg-zinc-800 hover:border-zinc-500 cursor-pointer'
              : 'opacity-30 cursor-not-allowed'
          )}
        >
          <ChevronLeft className="w-4 h-4" />
        </button>

        {/* 3 Cards Grid (Strictly 3 columns, never wraps, never expands width/height) */}
        <div className="grid grid-cols-3 gap-3 flex-1 min-w-0">
          {visibleItems.map((tpl) => {
            const isSelected = selectedId === tpl.id;
            return (
              <div
                key={tpl.id}
                role="radio"
                aria-checked={isSelected}
                tabIndex={0}
                onClick={() => onSelect(tpl.id)}
                onKeyDown={(e) => {
                  if (e.key === ' ' || e.key === 'Enter') {
                    e.preventDefault();
                    onSelect(tpl.id);
                  }
                }}
                className={cn(
                  'rounded-xl border p-2.5 cursor-pointer transition-all flex flex-col justify-between h-[142px] select-none min-w-0',
                  isSelected
                    ? 'border-[#4F46E5] ring-1 ring-[#4F46E5] bg-zinc-900/90 shadow-sm'
                    : 'border-zinc-800 bg-zinc-900/50 hover:border-zinc-700 hover:bg-zinc-900/70'
                )}
              >
                <TemplatePreview template={tpl} />
                <div className="mt-2 text-left min-w-0">
                  <div className="text-xs font-semibold text-white truncate leading-tight">
                    {tpl.label}
                  </div>
                  <div className="text-[11px] text-zinc-400 mt-0.5 truncate leading-tight">
                    {tpl.bestFor || tpl.description}
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {/* Right Arrow */}
        <button
          type="button"
          onClick={handleNext}
          disabled={!canScrollNext}
          aria-label="Next templates"
          className={cn(
            'w-9 h-9 rounded-lg border flex items-center justify-center shrink-0 transition-colors',
            canScrollNext
              ? 'border-blue-500 text-blue-400 bg-zinc-900/90 hover:bg-zinc-800 cursor-pointer shadow-xs'
              : 'border-zinc-700 text-zinc-500 bg-zinc-900/40 opacity-30 cursor-not-allowed'
          )}
        >
          <ChevronRight className="w-4 h-4" />
        </button>
      </div>

      {/* Pagination dots indicator */}
      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-1.5 mt-3">
          {Array.from({ length: totalPages }).map((_, idx) => (
            <button
              key={idx}
              type="button"
              aria-label={`Go to slide page ${idx + 1}`}
              onClick={() => setCurrentPage(idx)}
              className={cn(
                'h-1.5 rounded-full transition-all duration-200 cursor-pointer',
                currentPage === idx
                  ? 'w-4 bg-[#4F46E5]'
                  : 'w-1.5 bg-zinc-700 hover:bg-zinc-600'
              )}
            />
          ))}
        </div>
      )}
    </div>
  );
};
