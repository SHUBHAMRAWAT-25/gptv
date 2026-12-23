import React, { useState, useEffect } from 'react';
import { Presentation } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';
import { SourceDataStep } from './SourceDataStep';
import { PptWizardResult, WizardSourceOption } from './types';
import { LayoutStyleSelect } from './LayoutStyleSelect';
import type { PptLayoutBias } from '@/lib/ppt-design-options';

interface PresentationWizardProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialFiles?: File[];
  prompt: string;
  /** Theme chosen next to the Presentation bubble ("auto" = let APEX decide). */
  templateId: string;
  templateLabel: string;
  /** Shared with the theme dialog, so a choice made there carries over. */
  layoutBias: PptLayoutBias;
  onLayoutBiasChange: (value: PptLayoutBias) => void;
  onConfirm: (result: PptWizardResult) => void;
  onCancel: () => void;
}

export const PresentationWizard: React.FC<PresentationWizardProps> = ({
  open,
  onOpenChange,
  initialFiles = [],
  prompt,
  templateId,
  templateLabel,
  layoutBias,
  onLayoutBiasChange,
  onConfirm,
  onCancel,
}) => {
  const [sourceOption, setSourceOption] = useState<WizardSourceOption>('none');
  const [files, setFiles] = useState<File[]>([]);
  const [pastedText, setPastedText] = useState<string>('');
  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);

  // Initialize state when wizard opens
  useEffect(() => {
    if (open) {
      queueMicrotask(() => {
        setSubmitting(false);
        setValidationError(null);

        if (initialFiles && initialFiles.length > 0) {
          setFiles(initialFiles);
          setSourceOption('upload');
        } else {
          setFiles([]);
          setSourceOption('none');
        }
        setPastedText('');
      });
    }
  }, [open, initialFiles]);

  const handleConfirm = () => {
    setValidationError(null);

    if (sourceOption === 'upload') {
      if (!files || files.length === 0) {
        setValidationError('Please upload at least one document to proceed.');
        return;
      }
    } else if (sourceOption === 'paste') {
      if (!pastedText || pastedText.trim().length === 0) {
        setValidationError('Please paste your source text to proceed.');
        return;
      }
    }

    setSubmitting(true);

    let finalFiles: File[] = [];
    if (sourceOption === 'upload') {
      finalFiles = files;
    } else if (sourceOption === 'paste') {
      finalFiles = [
        new File([pastedText], 'presentation-source.txt', {
          type: 'text/plain',
        }),
      ];
    } else {
      finalFiles = [];
    }

    const result: PptWizardResult = {
      options: {
        template: templateId || 'auto',
        sourceMode: sourceOption === 'none' ? 'none' : 'documents',
        forceNew: true,
        layoutBias,
        bgStyle: 'auto',
      },
      files: finalFiles,
    };

    onOpenChange(false);
    onConfirm(result);
  };

  const handleDialogCancel = () => {
    onOpenChange(false);
    onCancel();
  };

  return (
    <Dialog open={open} onOpenChange={(val) => (!val ? handleDialogCancel() : onOpenChange(val))}>
      <DialogContent className="max-w-[660px] sm:max-w-[660px] w-[94vw] max-h-[88vh] flex flex-col justify-between rounded-2xl p-5 sm:p-6 shadow-2xl border border-zinc-800 bg-[#18181B] text-white overflow-hidden gap-0 [&>button]:text-zinc-400 [&>button]:hover:text-white z-50">
        <div className="flex items-start justify-between pb-1">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-full bg-[#E86311] flex items-center justify-center shrink-0 text-white shadow-xs">
              <Presentation className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <DialogTitle className="text-base font-semibold text-white tracking-tight leading-none">
                New presentation
              </DialogTitle>
              <DialogDescription className="text-xs text-zinc-400 mt-1 leading-normal truncate max-w-[480px]">
                Your prompt: {prompt || 'Presentation topic'}
              </DialogDescription>
              <p className="text-xs text-zinc-400 mt-1 leading-normal">
                Theme: <span className="font-medium text-zinc-200">{templateLabel}</span>
              </p>
            </div>
          </div>
        </div>

        <div className="-mx-1 mt-2 min-h-0 overflow-y-auto p-1">
          <SourceDataStep
            sourceOption={sourceOption}
            onSourceOptionChange={(opt) => {
              setSourceOption(opt);
              setValidationError(null);
            }}
            files={files}
            onFilesChange={(f) => {
              setFiles(f);
              setValidationError(null);
            }}
            pastedText={pastedText}
            onPastedTextChange={(txt) => {
              setPastedText(txt);
              setValidationError(null);
            }}
            validationError={validationError}
          />
          <LayoutStyleSelect value={layoutBias} onChange={onLayoutBiasChange} className="mt-4" />
        </div>

        {/* Divider */}
        <div className="border-t border-zinc-800/80 my-3" />

        <div className="flex items-center justify-between w-full">
          <button
            type="button"
            onClick={handleDialogCancel}
            className="px-3.5 py-1.5 rounded-lg bg-transparent hover:bg-zinc-800 text-zinc-300 font-medium text-xs cursor-pointer transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={handleConfirm}
            className="px-5 py-1.5 rounded-lg bg-[#4F46E5] hover:bg-[#4338CA] text-white font-medium text-xs shadow-xs cursor-pointer transition-colors disabled:opacity-50"
          >
            {submitting ? 'Generating...' : 'Create presentation'}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
};
