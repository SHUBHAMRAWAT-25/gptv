import React from 'react';
import { Check } from 'lucide-react';
import { cn } from '@/lib/utils';

interface WizardStepperProps {
  currentStep: 1 | 2;
  onStepClick?: (step: 1 | 2) => void;
}

export const WizardStepper: React.FC<WizardStepperProps> = ({ currentStep, onStepClick }) => {
  return (
    <div className="flex items-center w-full my-3 select-none">
      {/* Step 1 */}
      <div
        role="button"
        tabIndex={currentStep > 1 ? 0 : -1}
        onClick={() => currentStep > 1 && onStepClick?.(1)}
        className={cn(
          'flex items-center gap-2 shrink-0',
          currentStep > 1 ? 'cursor-pointer' : 'cursor-default'
        )}
      >
        <div
          className={cn(
            'w-5 h-5 rounded-full flex items-center justify-center text-[11px] font-semibold shrink-0 transition-colors',
            currentStep >= 1 ? 'bg-[#4F46E5] text-white' : 'bg-zinc-800 text-zinc-400'
          )}
        >
          {currentStep > 1 ? <Check className="w-3 h-3 stroke-[2.5]" /> : 1}
        </div>
        <span
          className={cn(
            'text-xs font-medium transition-colors',
            currentStep === 1 ? 'text-[#818CF8]' : 'text-zinc-300'
          )}
        >
          Template
        </span>
      </div>

      {/* Connecting Line */}
      <div
        className={cn(
          'flex-1 h-[1.5px] mx-3 transition-colors',
          currentStep === 2 ? 'bg-[#4F46E5]' : 'bg-zinc-700/80'
        )}
      />

      {/* Step 2 */}
      <div className="flex items-center gap-2 shrink-0 cursor-default">
        <div
          className={cn(
            'w-5 h-5 rounded-full flex items-center justify-center text-[11px] font-semibold shrink-0 transition-colors',
            currentStep === 2 ? 'bg-[#4F46E5] text-white' : 'bg-zinc-800 text-zinc-400'
          )}
        >
          2
        </div>
        <span
          className={cn(
            'text-xs font-medium transition-colors',
            currentStep === 2 ? 'text-[#818CF8]' : 'text-zinc-400'
          )}
        >
          Source data
        </span>
      </div>
    </div>
  );
};
