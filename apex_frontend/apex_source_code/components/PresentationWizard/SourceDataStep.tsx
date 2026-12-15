import React from 'react';
import { Upload, ClipboardPaste, Sparkles, AlertCircle } from 'lucide-react';
import { Textarea } from '@/components/ui/textarea';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { SourceDropzone } from './SourceDropzone';
import { WizardSourceOption } from './types';
import { cn } from '@/lib/utils';

interface SourceDataStepProps {
  sourceOption: WizardSourceOption;
  onSourceOptionChange: (option: WizardSourceOption) => void;
  files: File[];
  onFilesChange: (files: File[]) => void;
  pastedText: string;
  onPastedTextChange: (text: string) => void;
  validationError?: string | null;
}

export const SourceDataStep: React.FC<SourceDataStepProps> = ({
  sourceOption,
  onSourceOptionChange,
  files,
  onFilesChange,
  pastedText,
  onPastedTextChange,
  validationError,
}) => {
  const options = [
    {
      id: 'upload' as const,
      label: 'Upload documents',
      description: 'Upload files (PDF, Word, Excel, CSV, Text)',
      icon: Upload,
    },
    {
      id: 'paste' as const,
      label: 'Paste text',
      description: 'Paste report text, notes, or outline',
      icon: ClipboardPaste,
    },
    {
      id: 'none' as const,
      label: 'No data',
      description: 'Generate from prompt and open knowledge',
      icon: Sparkles,
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between text-xs text-muted-foreground px-1">
        <span>Choose the grounding source for your deck</span>
        {files.length > 0 && sourceOption === 'none' && (
          <span className="text-amber-600 dark:text-amber-400 font-medium text-[11px]">
            Attached files won&apos;t be used
          </span>
        )}
      </div>

      {/* 3 Source Options */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
        {options.map((opt) => {
          const isSelected = sourceOption === opt.id;
          const Icon = opt.icon;
          return (
            <button
              key={opt.id}
              type="button"
              onClick={() => onSourceOptionChange(opt.id)}
              className={cn(
                'rounded-xl border p-3 text-left transition-all duration-200 cursor-pointer flex flex-col justify-between gap-1.5 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2',
                isSelected
                  ? 'border-[#4F46E5] ring-1 ring-[#4F46E5] bg-zinc-900 shadow-xs'
                  : 'border-zinc-800 bg-zinc-900/60 hover:bg-zinc-900 hover:border-zinc-700'
              )}
            >
              <div className="flex items-center gap-2">
                <div
                  className={cn(
                    'w-7 h-7 rounded-lg flex items-center justify-center shrink-0 transition-colors',
                    isSelected
                      ? 'bg-[#4F46E5] text-white'
                      : 'bg-zinc-800 text-zinc-400'
                  )}
                >
                  <Icon className="w-4 h-4" />
                </div>
                <div className="font-semibold text-xs text-white truncate">
                  {opt.label}
                </div>
              </div>
              <p className="text-[11px] text-zinc-400 line-clamp-2 leading-relaxed">
                {opt.description}
              </p>
            </button>
          );
        })}
      </div>

      {/* Option Detail Panels */}
      <div className="pt-2">
        {sourceOption === 'upload' && (
          <div className="space-y-2">
            <SourceDropzone
              files={files}
              onFilesChange={onFilesChange}
            />
          </div>
        )}

        {sourceOption === 'paste' && (
          <div className="space-y-2">
            <div className="relative">
              <Textarea
                value={pastedText}
                onChange={(e) => onPastedTextChange(e.target.value)}
                placeholder="Paste your source text, report numbers, meeting notes, or structured data here..."
                className="min-h-[140px] text-xs font-normal leading-relaxed resize-y border-zinc-800 bg-zinc-900/80 text-white placeholder:text-zinc-500 focus-visible:ring-[#4F46E5]"
              />
              <div className="text-[10px] text-muted-foreground text-right mt-1 px-1">
                {pastedText.length.toLocaleString()} characters
              </div>
            </div>
          </div>
        )}

        {sourceOption === 'none' && (
          <Alert className="border-amber-200 bg-amber-50/60 dark:border-amber-900/60 dark:bg-amber-950/20 text-amber-900 dark:text-amber-200">
            <AlertCircle className="w-4 h-4 text-amber-600 dark:text-amber-400" />
            <AlertTitle className="text-xs font-semibold">
              Open Knowledge Generation
            </AlertTitle>
            <AlertDescription className="text-xs text-amber-800 dark:text-amber-300 mt-1 leading-relaxed">
              APEX will build the deck from your prompt and general knowledge. Strict source-grounding is disabled. Review figures and claims before you present.
            </AlertDescription>
          </Alert>
        )}
      </div>

      {/* Validation Error Message */}
      {validationError && (
        <p className="text-xs text-destructive font-medium px-1 animate-in fade-in-50">
          {validationError}
        </p>
      )}
    </div>
  );
};
