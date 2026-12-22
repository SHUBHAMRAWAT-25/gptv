import React from 'react';
import { Sparkles } from 'lucide-react';
import { PptTemplate } from './types';
import { cn } from '@/lib/utils';

interface TemplatePreviewProps {
  template: PptTemplate | null;
  className?: string;
}

export const TemplatePreview: React.FC<TemplatePreviewProps> = ({ template, className = '' }) => {
  if (!template || template.id === 'auto') {
    return (
      <div
        className={cn(
          'h-[86px] w-full rounded-lg bg-gradient-to-br from-[#1E1B4B] via-[#0F172A] to-[#1E1B4B] p-2.5 flex flex-col justify-between border border-zinc-700/60 shadow-xs relative overflow-hidden select-none',
          className
        )}
      >
        <div className="flex items-center gap-1.5">
          <Sparkles className="w-3 h-3 text-amber-400" />
          <span className="text-[9px] font-bold text-amber-400 tracking-wider uppercase">
            AUTO THEME
          </span>
        </div>

        <div className="text-center py-1">
          <div className="text-xs font-semibold text-white leading-tight">Let APEX decide</div>
          <div className="text-[10px] text-zinc-400 mt-0.5 leading-tight">Topic & audience guided</div>
        </div>

        <div className="flex items-center justify-between text-[9px] text-zinc-500">
          <span>Intelligent selection</span>
          <span className="font-mono">16:9</span>
        </div>
      </div>
    );
  }

  const { palette, dark } = template;

  return (
    <div
      className={cn(
        'h-[86px] w-full rounded-lg p-2.5 flex flex-col justify-between shadow-xs relative overflow-hidden select-none border transition-colors',
        dark ? 'bg-[#0F1117] border-zinc-700/60' : 'bg-white border-zinc-200',
        className
      )}
    >
      {/* Top Title & Accent Bar */}
      <div>
        <div
          className="h-2 w-14 rounded-xs"
          style={{ backgroundColor: palette.title }}
        />
        <div
          className="h-1 w-9 rounded-xs mt-1"
          style={{ backgroundColor: palette.accent }}
        />
      </div>

      {/* Middle Placeholder Content Lines */}
      <div className="space-y-1.5 my-auto">
        <div
          className={cn(
            'h-1.5 w-full rounded-xs',
            dark ? 'bg-zinc-800' : 'bg-zinc-200'
          )}
        />
        <div
          className={cn(
            'h-1.5 w-4/5 rounded-xs mt-1',
            dark ? 'bg-zinc-800' : 'bg-zinc-200'
          )}
        />
      </div>

      {/* Bottom Right Accent Block */}
      <div
        className="w-8 h-4 rounded-xs self-end shrink-0"
        style={{ backgroundColor: palette.secondary || palette.accent }}
      />
    </div>
  );
};
