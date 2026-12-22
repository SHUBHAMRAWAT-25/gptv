import React, { useState, useEffect } from 'react';
import { Presentation } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';
import { WizardStepper } from './WizardStepper';
import { TemplateCarousel } from './TemplateCarousel';
import { SourceDataStep } from './SourceDataStep';
import { usePptTemplates } from '@/hooks/use-ppt-templates';
import { FALLBACK_TEMPLATES } from '@/lib/ppt-templates';
import { getLastUsedTemplate, setLastUsedTemplate } from '@/lib/ppt-wizard-storage';
import { PptWizardResult, WizardSourceOption } from './types';
import {
  PPT_BG_STYLE_OPTIONS,
  PPT_LAYOUT_BIAS_OPTIONS,
  themeForBackground,
  type PptBgStyle,
  type PptLayoutBias,
} from '@/lib/ppt-design-options';

interface PresentationWizardProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialFiles?: File[];
  prompt: string;
  onConfirm: (result: PptWizardResult) => void;
  onCancel: () => void;
}

export const PresentationWizard: React.FC<PresentationWizardProps> = ({
  open,
  onOpenChange,
  initialFiles = [],
  prompt,
  onConfirm,
  onCancel,
}) => {
  const [step, setStep] = useState<1 | 2>(1);
  const [templateId, setTemplateId] = useState<string>('auto');
  const [layoutBias, setLayoutBias] = useState<PptLayoutBias>('auto');
  const [bgStyle, setBgStyle] = useState<PptBgStyle>('auto');
  const [sourceOption, setSourceOption] = useState<WizardSourceOption>('none');
  const [files, setFiles] = useState<File[]>([]);
  const [pastedText, setPastedText] = useState<string>('');
  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);

  const { data: templates = FALLBACK_TEMPLATES } = usePptTemplates(open);

  // Initialize state when wizard opens
  useEffect(() => {
    if (open) {
      queueMicrotask(() => {
        setStep(1);
        setSubmitting(false);
        setValidationError(null);
        setLayoutBias('auto');
        setBgStyle('auto');

        const lastUsed = getLastUsedTemplate();
        if (lastUsed) {
          setTemplateId(lastUsed);
        } else {
          setTemplateId('auto');
        }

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

  const handleNextStep = () => {
    setValidationError(null);
    setStep(2);
  };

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

    // Persist last used template
    if (templateId) {
      setLastUsedTemplate(templateId);
    }

    const result: PptWizardResult = {
      options: {
        template: templateId || 'auto',
        sourceMode: sourceOption === 'none' ? 'none' : 'documents',
        forceNew: true,
        layoutBias,
        bgStyle,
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
        {/* Header matching Image 2 */}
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
            </div>
          </div>
        </div>

        {/* Stepper matching Image 2 */}
        <WizardStepper
          currentStep={step}
          onStepClick={(s) => {
            setValidationError(null);
            setStep(s);
          }}
        />

        {/* Step 1 Title matching Image 2 */}
        {step === 1 && (
          <div className="mt-1 mb-2.5">
            <h3 className="text-sm font-semibold text-white leading-tight">Pick a look for your deck</h3>
            <p className="text-xs text-zinc-400 mt-0.5 leading-normal">
              Not sure? Choose Let APEX decide and it will pick one that fits your content.
            </p>
          </div>
        )}

        {/* Step Body */}
        <div className="w-full">
          {step === 1 ? (
            <>
              <TemplateCarousel
                templates={templates}
                selectedId={templateId}
                onSelect={(id) => {
                  setTemplateId(id);
                  // Picking a template card means "use its own background".
                  setBgStyle('auto');
                  setValidationError(null);
                }}
              />
              <div className="mt-3 grid grid-cols-2 gap-3">
                <label className="block text-[11px] font-medium text-zinc-400">
                  Layout style
                  <select
                    aria-label="Presentation layout style"
                    value={layoutBias}
                    onChange={(e) => setLayoutBias(e.target.value as PptLayoutBias)}
                    className="mt-1 block h-8 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2 text-xs text-white focus:outline-none focus:ring-1 focus:ring-[#4F46E5]"
                  >
                    {PPT_LAYOUT_BIAS_OPTIONS.map((o) => (
                      <option key={o.id} value={o.id}>{o.label}</option>
                    ))}
                  </select>
                  <span className="mt-1 block text-[10.5px] font-normal text-zinc-500">
                    {PPT_LAYOUT_BIAS_OPTIONS.find((o) => o.id === layoutBias)?.hint}
                  </span>
                </label>
                <label className="block text-[11px] font-medium text-zinc-400">
                  Background
                  <select
                    aria-label="Presentation background"
                    value={bgStyle}
                    onChange={(e) => {
                      const next = e.target.value as PptBgStyle;
                      setBgStyle(next);
                      // A background preset selects its matching template.
                      const theme = themeForBackground(next);
                      if (theme) setTemplateId(theme);
                    }}
                    className="mt-1 block h-8 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-2 text-xs text-white focus:outline-none focus:ring-1 focus:ring-[#4F46E5]"
                  >
                    {PPT_BG_STYLE_OPTIONS.map((o) => (
                      <option key={o.id} value={o.id}>{o.label}</option>
                    ))}
                  </select>
                  <span className="mt-1 block text-[10.5px] font-normal text-zinc-500">
                    {bgStyle === 'auto' ? "Uses the selected template's background" : 'Selects the matching template above'}
                  </span>
                </label>
              </div>
            </>
          ) : (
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
          )}
        </div>

        {/* Divider */}
        <div className="border-t border-zinc-800/80 my-3" />

        {/* Footer with clearly visible Continue button */}
        <div className="flex items-center justify-end w-full">
          {step === 1 ? (
            <button
              type="button"
              onClick={handleNextStep}
              className="px-5 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-white font-medium text-xs border border-zinc-700 cursor-pointer transition-colors shadow-xs hover:border-zinc-500"
            >
              Continue
            </button>
          ) : (
            <div className="flex items-center justify-between w-full">
              <button
                type="button"
                onClick={() => setStep(1)}
                className="px-3.5 py-1.5 rounded-lg bg-transparent hover:bg-zinc-800 text-zinc-300 font-medium text-xs cursor-pointer transition-colors"
              >
                Back
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={handleConfirm}
                className="px-5 py-1.5 rounded-lg bg-[#4F46E5] hover:bg-[#4338CA] text-white font-medium text-xs shadow-xs cursor-pointer transition-colors disabled:opacity-50"
              >
                {submitting ? 'Generating...' : 'Continue'}
              </button>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
};
