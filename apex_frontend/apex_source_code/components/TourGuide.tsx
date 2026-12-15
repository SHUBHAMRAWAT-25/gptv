"use client";

import { useState, useEffect, useRef } from "react";
import { useTheme } from "next-themes";
import Image from "next/image";
import { X, Check } from "lucide-react";
import { cn } from "@/lib/utils";
import { FeedbackPopup } from "./FeedbackPopup";

interface TourStep {
  id: string | null;
  icon: string;
  bg: string;
  badge: string;
  title: string;
  desc: string;
  benefit?: string;
  steps?: string[] | null;
}

const TOUR_STEPS: TourStep[] = [
  {
    id: null,
    icon: '🚀',
    bg: '#eff6ff',
    badge: 'APEX NSE GPT · Welcome',
    title: 'Unlocking Employee Productivity with AI',
    desc: 'APEX is a secure, on-premise AI productivity platform built for NSE employees. This tour guides you through every clickable feature on the screen.',
    benefit: '✦ Reduce time spent on repetitive work',
    steps: null,
  },
  {
    id: 'tour-new-chat',
    icon: '💬',
    bg: '#eff6ff',
    badge: 'Sidebar · 2 of 14',
    title: '➕ New Chat',
    desc: 'Click here to start a fresh AI conversation. Ask NSE GPT anything in plain language — get answers, analyse data, or draft content. Each new session starts clean.',
    benefit: '✦ Higher productivity for teams',
    steps: null,
  },
  {
    id: 'tour-recent-chats',
    icon: '🕘',
    bg: '#f5f3ff',
    badge: 'Sidebar · 3 of 14',
    title: '🕘 Recent Chats',
    desc: 'Access your full conversation history. APEX supports configurable chat history and context retention — reopen any previous session to continue from where you left off.',
    benefit: '✦ Configurable context retention',
    steps: null,
  },
  {
    id: 'tour-search',
    icon: '🔍',
    bg: '#f0fdf4',
    badge: 'Sidebar · 4 of 14',
    title: '🔍 Search Conversations',
    desc: 'Find any past chat instantly by typing a keyword or topic. Saves time when you have many sessions across different departments or projects.',
    benefit: '✦ Lower operational friction',
    steps: null,
  },
  {
    id: 'tour-nse-gpt-card',
    icon: '🤖',
    bg: '#eff6ff',
    badge: 'Feature Card · 5 of 14',
    title: '🤖 NSE GPT — Main AI Chat',
    desc: 'Your primary AI assistant for intelligent conversations. Ask questions, get summaries, generate drafts, debug code, or automate scripts — all in plain English. Hosted entirely on NSE infrastructure.',
    benefit: '✦ Accelerate decision-making with AI-driven insights',
    steps: null,
  },
  {
    id: 'tour-image-summary-card',
    icon: '🖼️',
    bg: '#faf5ff',
    badge: 'Feature Card · 6 of 14',
    title: '🖼️ Document Parser (OCR)',
    desc: 'Upload PDFs, scans, photographs or Office files. APEX extracts the full text and answers your questions from the document, citing the page and line.',
    benefit: '✦ Converts documents to editable text with cited answers',
    steps: ['Upload a PDF, image or Office file', 'Ask a question or just "OCR this"', 'Download as MD / HTML / TXT / JSON'],
  },
  {
    id: 'tour-email-assistant',
    icon: '✉️',
    bg: '#fff7ed',
    badge: 'Quick Action · 7 of 14',
    title: '✉️ Email Assistant',
    desc: 'The Communication Companion helps you write professional emails in seconds. Provide key points and tone — APEX drafts a polished, ready-to-send email. Copy it straight to Outlook.',
    benefit: '✦ Standardized outputs & templates',
    steps: null,
  },
  {
    id: 'tour-image-summary-action',
    icon: '🖼️',
    bg: '#faf5ff',
    badge: 'Quick Action · 8 of 14',
    title: '🖼️ Image Summary Shortcut',
    desc: 'A one-click shortcut to the OCR / Image Summary feature. Upload any image — charts, diagrams, printed forms — and get editable extracted text without navigating menus.',
    benefit: '✦ Faster decisions from documents & images',
    steps: null,
  },
  {
    id: 'tour-pdf-summary',
    icon: '📄',
    bg: '#f0fdf4',
    badge: 'Quick Action · 9 of 14',
    title: '📄 PDF Summary',
    desc: 'Upload any lengthy document and get a concise, accurate summary. Supports Word (.docx), PowerPoint (.pptx), and PDF formats. Ideal for circulars, contracts, and reports.',
    benefit: '✦ Saves time · Improves comprehension',
    steps: ['Upload document (PDF / DOCX / PPTX)', 'AI analyses full content automatically', 'Concise summary with key points generated'],
  },
  {
    id: 'tour-code-debugger',
    icon: '🐛',
    bg: '#eff6ff',
    badge: 'Quick Action · 10 of 14',
    title: '🐛 Code Debugger',
    desc: 'Paste error messages, stack traces, or code snippets — APEX helps diagnose issues, explains what went wrong, and suggests fixes. Ideal for scripts, APIs, and automation you use day to day.',
    benefit: '✦ Faster troubleshooting · Clear explanations',
    steps: null,
  },
  {
    id: 'tour-meeting-notes',
    icon: '📋',
    bg: '#f5f3ff',
    badge: 'Quick Action · 11 of 14',
    title: '📋 Meeting Notes',
    desc: 'Turn rough notes or transcripts into structured summaries: decisions, action items, and owners. Keeps everyone aligned after calls and reviews.',
    benefit: '✦ Capture outcomes without manual reformatting',
    steps: null,
  },
  {
    id: 'tour-presentation',
    icon: '📊',
    bg: '#fff7ed',
    badge: 'Quick Action · 12 of 14',
    title: '📊 Presentation (PowerPoint)',
    desc: 'Guided 2-step wizard: select your consulting template and visual palette, then provide grounded source data or build from your prompt. Speeds up decks for updates, training, and stakeholder reviews.',
    benefit: '✦ Consistent structure · Less time in slide editing',
    steps: null,
  },
  {
    id: 'tour-file-upload',
    icon: '📎',
    bg: '#fefce8',
    badge: 'Chat Input · 13 of 14',
    title: '📎 Attach a File',
    desc: 'Click the paperclip icon to attach a file directly in the chat. Then ask NSE GPT questions about it. All files remain within NSE\'s on-premise infrastructure — nothing leaves the building.',
    benefit: '✦ Hosted within NSE infrastructure · Role-based access',
    steps: null,
  },
  {
    id: 'tour-chat-input',
    icon: '⌨️',
    bg: '#eff6ff',
    badge: 'Chat Input · 14 of 14',
    title: '⌨️ Type Your Message & Send',
    desc: 'Type your request here and press Enter or click ➤ to send. Be specific for better results. Up to 81,920 characters supported.',
    benefit: '✦ Improve employee experience',
    steps: ['"Summarise this PDF in 5 bullet points for the legal team"', '"Write a formal email declining a vendor meeting"', '"Generate a Python script to parse this CSV file"'],
  },
];

interface TourGuideProps {
  onClose?: () => void;
}

export function TourGuide({ onClose }: TourGuideProps) {
  const [currentStep, setCurrentStep] = useState(0);
  const [isActive, setIsActive] = useState(false);
  const [showDoneModal, setShowDoneModal] = useState(false);
  const [showFeedbackPopup, setShowFeedbackPopup] = useState(false);
  const [popupPosition, setPopupPosition] = useState<'bottom' | 'top'>('bottom');
  const [isAutoStarted, setIsAutoStarted] = useState(false);
  const { theme } = useTheme();
  const [mounted, setMounted] = useState(false);
  const highlightRingRef = useRef<HTMLDivElement>(null);
  const clickIndicatorRef = useRef<HTMLDivElement>(null);
  const holeRef = useRef<SVGRectElement>(null);
  const overlayRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (isActive) {
      highlightElement(TOUR_STEPS[currentStep].id);
    }
  }, [currentStep, isActive]);

  const resetAllZIndexes = () => {
    TOUR_STEPS.forEach((step) => {
      if (step.id) {
        const element = document.getElementById(step.id);
        if (element) {
          element.style.zIndex = '';
          element.style.position = '';
        }
      }
    });
  };

  useEffect(() => {
    const handleResize = () => {
      if (isActive) {
        highlightElement(TOUR_STEPS[currentStep].id);
      }
    };
    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
      // Cleanup on unmount
      resetAllZIndexes();
    };
  }, [currentStep, isActive]);

  const clearCutoutHighlight = () => {
    if (highlightRingRef.current) highlightRingRef.current.style.display = 'none';
    if (clickIndicatorRef.current) clickIndicatorRef.current.style.display = 'none';
    if (holeRef.current) {
      holeRef.current.setAttribute('width', '0');
      holeRef.current.setAttribute('height', '0');
    }
  };

  /** Scroll target into view (horizontal bubble strip), then measure after layout settles. */
  const applyHighlightTo = (el: HTMLElement) => {
    const computedStyle = window.getComputedStyle(el);
    if (computedStyle.position === 'static') {
      el.style.position = 'relative';
    }
    el.style.zIndex = '1030';
    el.scrollIntoView({ behavior: 'auto', block: 'nearest', inline: 'center' });
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        const rect = el.getBoundingClientRect();
        const viewportHeight = window.innerHeight;
        const elementCenterY = rect.top + rect.height / 2;
        if (elementCenterY > viewportHeight * 0.6) {
          setPopupPosition('top');
        } else {
          setPopupPosition('bottom');
        }
        updateHighlight(rect);
      });
    });
  };

  const highlightElement = (elementId: string | null) => {
    // Reset previous element's z-index
    if (currentStep > 0) {
      const prevElementId = TOUR_STEPS[currentStep - 1]?.id;
      if (prevElementId) {
        const prevElement = document.getElementById(prevElementId);
        if (prevElement) {
          prevElement.style.zIndex = '';
          prevElement.style.position = '';
        }
      }
    }

    if (!elementId) {
      clearCutoutHighlight();
      return;
    }

    const element =
      document.getElementById(elementId) ||
      (document.querySelector(`[data-tour-id="${CSS.escape(elementId)}"]`) as HTMLElement | null);

    if (!element) {
      clearCutoutHighlight();
      return;
    }

    applyHighlightTo(element);
  };

  const updateHighlight = (rect: DOMRect) => {
    const pad = 8;
    
    // Update SVG hole
    if (holeRef.current) {
      holeRef.current.setAttribute('x', String(rect.left - pad));
      holeRef.current.setAttribute('y', String(rect.top - pad));
      holeRef.current.setAttribute('width', String(rect.width + pad * 2));
      holeRef.current.setAttribute('height', String(rect.height + pad * 2));
      holeRef.current.setAttribute('rx', '10');
    }

    // Update highlight ring
    if (highlightRingRef.current) {
      highlightRingRef.current.style.display = 'block';
      highlightRingRef.current.style.top = `${rect.top - pad}px`;
      highlightRingRef.current.style.left = `${rect.left - pad}px`;
      highlightRingRef.current.style.width = `${rect.width + pad * 2}px`;
      highlightRingRef.current.style.height = `${rect.height + pad * 2}px`;
    }

    // Update click indicator
    if (clickIndicatorRef.current) {
      clickIndicatorRef.current.style.display = 'block';
      clickIndicatorRef.current.style.top = `${rect.top + rect.height / 2}px`;
      clickIndicatorRef.current.style.left = `${rect.left + rect.width / 2}px`;
    }
  };

  const startTour = (isManualStart: boolean = false) => {
    setIsActive(true);
    setCurrentStep(0);
    setIsAutoStarted(!isManualStart);
    // Small delay to ensure DOM is ready
    setTimeout(() => {
      highlightElement(TOUR_STEPS[0].id);
    }, 100);
  };

  // Auto-start tour on mount
  useEffect(() => {
    // Only run on client side
    if (typeof window === 'undefined') return;

    // Wait for component to be mounted
    if (!mounted) return;

    // Check environment variable for auto-start behavior
    const autoStartTour = process.env.NEXT_PUBLIC_AUTO_START_TOUR;

    // If auto-start is disabled (0), don't start the tour
    if (autoStartTour === '0') {
      return;
    }

    // If auto-start is enabled (1), always start the tour (ignore localStorage)
    if (autoStartTour === '1') {
      if (!isActive) {
        const timer = setTimeout(() => {
          startTour();
        }, 1500);
        return () => clearTimeout(timer);
      }
      return;
    }

    // Default behavior: Check if user has seen the tour before (first time only)
    const hasSeenTour = localStorage.getItem('apex-tour-seen');
    if (!hasSeenTour && !isActive) {
      // Delay to ensure DOM is fully ready
      const timer = setTimeout(() => {
        startTour();
      }, 1500);
      return () => clearTimeout(timer);
    } else if (hasSeenTour && !isActive) {
      // Existing user - show feedback popup directly (no tour)
      setShowFeedbackPopup(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mounted]);

  const notifyTourEnded = () => {
    if (typeof window !== "undefined") {
      window.dispatchEvent(new Event("apex-tour-ended"));
    }
  };

  const finishTour = (e?: React.MouseEvent) => {
    e?.preventDefault();
    e?.stopPropagation();
    setIsActive(false);
    setShowDoneModal(false);
    resetAllZIndexes();
    notifyTourEnded();
    // Mark tour as seen
    localStorage.setItem('apex-tour-seen', 'true');
    // Show feedback popup after tour completes (with 0.5 second delay for first-time users only)
    if (isAutoStarted) {
      setTimeout(() => {
        const autoShowFeedback = process.env.NEXT_PUBLIC_AUTO_SHOW_FEEDBACK_POPUP;
        if (autoShowFeedback === '1') {
          // Set flag to indicate feedback popup was shown after tour
          localStorage.setItem('apex-feedback-popup-shown-after-tour', 'true');
          setShowFeedbackPopup(true);
        } else {
          // Default behavior: show only once
          const hasSeenFeedbackPopup = localStorage.getItem('apex-feedback-popup-seen');
          if (!hasSeenFeedbackPopup) {
            setShowFeedbackPopup(true);
          }
        }
        if (onClose) onClose();
      }, 500);
    } else {
      // Manual tour completion - don't show feedback popup
      if (onClose) onClose();
    }
  };

  const nextStep = () => {
    if (currentStep < TOUR_STEPS.length - 1) {
      setCurrentStep(currentStep + 1);
    } else {
      setShowDoneModal(true);
      setIsActive(false);
      resetAllZIndexes();
      notifyTourEnded();
    }
  };

  const skipTour = (e?: React.MouseEvent) => {
    e?.preventDefault();
    e?.stopPropagation();
    setIsActive(false);
    setShowDoneModal(false);
    resetAllZIndexes();
    notifyTourEnded();
    // Mark tour as seen even if skipped
    localStorage.setItem('apex-tour-seen', 'true');
    // Show feedback popup after tour is skipped (with 0.5 second delay for first-time users only)
    if (isAutoStarted) {
      setTimeout(() => {
        const autoShowFeedback = process.env.NEXT_PUBLIC_AUTO_SHOW_FEEDBACK_POPUP;
        if (autoShowFeedback === '1') {
          // Set flag to indicate feedback popup was shown after tour
          localStorage.setItem('apex-feedback-popup-shown-after-tour', 'true');
          setShowFeedbackPopup(true);
        } else {
          // Default behavior: show only once
          const hasSeenFeedbackPopup = localStorage.getItem('apex-feedback-popup-seen');
          if (!hasSeenFeedbackPopup) {
            setShowFeedbackPopup(true);
          }
        }
      }, 500);
    }
    // Don't call onClose() here - let FeedbackPopup handle it
  };

  const currentStepData = TOUR_STEPS[currentStep];

  return (
    <>
      {/* APEX GUIDE Button - Always visible when tour is not active */}
      {!isActive && !showDoneModal && !showFeedbackPopup && (
        <button
          onClick={() => startTour(true)}
          className="fixed bottom-6 right-6 z-[900] flex items-center gap-2 bg-primary text-primary-foreground border-none rounded-full px-6 py-3 text-sm font-bold cursor-pointer shadow-lg hover:opacity-90 transition-opacity"
          style={{
            boxShadow: '0 6px 20px rgba(99,102,241,0.4)'
          }}
        >
          APEX GUIDE
        </button>
      )}

      {/* Overlay with SVG mask */}
      <div
        ref={overlayRef}
        className="fixed inset-0 z-[1000] pointer-events-none"
        style={{ display: isActive ? 'block' : 'none' }}
      >
        <svg
          className="fixed inset-0 z-[1001] pointer-events-none w-full h-full"
          xmlns="http://www.w3.org/2000/svg"
        >
          <defs>
            <mask id="tour-cutout">
              <rect width="100%" height="100%" fill="white" />
              <rect
                ref={holeRef}
                x="0"
                y="0"
                width="0"
                height="0"
                rx="10"
                fill="black"
              />
            </mask>
          </defs>
          <rect
            width="100%"
            height="100%"
            fill="rgba(8,14,36,0.76)"
            mask="url(#tour-cutout)"
            pointerEvents="none"
          />
        </svg>
        
        {/* Highlight ring */}
        <div
          ref={highlightRingRef}
          className="fixed z-[1002] pointer-events-none rounded-[10px] border-2.5 border-primary transition-all duration-350"
          style={{
            display: 'none',
            boxShadow: '0 0 0 4px rgba(99,102,241,0.2), 0 0 20px rgba(99,102,241,0.3)',
          }}
        />
        
        {/* Click indicator */}
        <div
          ref={clickIndicatorRef}
          className="fixed z-[1003] w-11 h-11 pointer-events-none"
          style={{
            display: 'none',
            transform: 'translate(-50%, -50%)',
          }}
        >
          <div className="absolute inset-0 rounded-full border-2.5 border-primary animate-ping opacity-75" />
          <div className="absolute inset-0 rounded-full border-2.5 border-primary" style={{ animationDelay: '0.5s' }} />
        </div>
      </div>

      {/* Popup Card */}
      {isActive && (
        <div
          className={cn(
            "fixed left-1/2 -translate-x-1/2 z-[1009] w-full max-w-[520px] bg-background rounded-[20px] shadow-xl pointer-events-auto overflow-hidden transition-all duration-350",
            popupPosition === 'bottom' ? "bottom-7 animate-in slide-in-from-bottom-5" : "top-7 animate-in slide-in-from-top-5"
          )}
          style={{
            maxWidth: 'min(520px, calc(100vw - 32px))',
            boxShadow: '0 -4px 6px rgba(0,0,0,0.04), 0 20px 60px rgba(8,14,36,0.2), 0 0 0 1px rgba(0,0,0,0.06)',
          }}
        >
        {/* Top color bar */}
        <div className="h-1 bg-gradient-to-r from-primary via-purple-500 to-cyan-500" />
        
        <div className="p-6 pb-5">
          {/* Header */}
          <div className="flex items-start gap-4 mb-4">
            {currentStep === 0 && mounted ? (
              <div className="w-14 h-14 rounded-2xl flex items-center justify-center flex-shrink-0 overflow-hidden" style={{ backgroundColor: currentStepData.bg }}>
                <Image
                  src={theme === "dark" ? "/images/Apex Logos/Logo dark Mode V1.svg" : "/images/Apex Logos/Logo Light Mode.svg"}
                  alt="APEX Logo"
                  width={56}
                  height={56}
                  className="object-contain"
                />
              </div>
            ) : (
              <div
                className="w-14 h-14 rounded-2xl flex items-center justify-center text-3xl flex-shrink-0"
                style={{ backgroundColor: currentStepData.bg }}
              >
                {currentStepData.icon}
              </div>
            )}
            <div className="flex-1">
              <div className="text-[10px] font-bold tracking-wider uppercase text-primary mb-1.5">
                {currentStepData.badge}
              </div>
              <div className="text-lg font-extrabold text-foreground leading-tight">
                {currentStepData.title}
              </div>
            </div>
          </div>

          {/* Description */}
          <div className="text-sm text-muted-foreground leading-relaxed mb-4">
            {currentStepData.desc}
          </div>

          {/* Benefit pill */}
          {currentStepData.benefit && (
            <div className="inline-flex items-center gap-1.5 bg-green-50 dark:bg-green-900/20 border border-green-300 dark:border-green-700 rounded-lg px-3 py-1.5 text-xs font-semibold text-green-700 dark:text-green-400 mb-4">
              {currentStepData.benefit}
            </div>
          )}

          {/* Steps */}
          {currentStepData.steps && currentStepData.steps.length > 0 && (
            <div className="flex flex-col gap-2 mb-4">
              {currentStepData.steps.map((step, idx) => (
                <div
                  key={idx}
                  className="flex items-center gap-2.5 bg-muted rounded-lg px-3 py-2 text-sm text-foreground"
                >
                  <div className="w-6 h-6 rounded-full bg-primary text-primary-foreground flex items-center justify-center text-xs font-bold flex-shrink-0">
                    {idx + 1}
                  </div>
                  <span>{step}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-4 border-t bg-muted/50 flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <div className="flex gap-1.5 items-center">
              {TOUR_STEPS.map((_, idx) => (
                <div
                  key={idx}
                  className={cn(
                    "rounded-full transition-all duration-250",
                    idx === currentStep
                      ? "w-6 h-1.5 bg-primary"
                      : "w-1.5 h-1.5 bg-muted-foreground/30"
                  )}
                />
              ))}
            </div>
            <div className="text-xs text-muted-foreground font-medium ml-2.5">
              {currentStep + 1} / {TOUR_STEPS.length}
            </div>
          </div>
          <div className="flex gap-2.5">
            <button
              onClick={skipTour}
              className="border-none outline-none cursor-pointer font-semibold rounded-[10px] px-5 py-2.5 text-sm transition-all duration-180 whitespace-nowrap bg-muted text-muted-foreground hover:bg-muted/80"
            >
              Skip Tour
            </button>
            <button
              onClick={nextStep}
              className="border-none outline-none cursor-pointer font-semibold rounded-[10px] px-5 py-2.5 text-sm transition-all duration-180 whitespace-nowrap bg-primary text-primary-foreground hover:opacity-90 min-w-[90px]"
            >
              {currentStep === TOUR_STEPS.length - 1 ? 'Done ✓' : 'Next →'}
            </button>
          </div>
        </div>
        </div>
      )}

      {/* Done Modal */}
      {showDoneModal && (
        <div
          className="fixed inset-0 z-[1020] flex items-center justify-center bg-black/65 p-5"
        >
          <div
            className="bg-background rounded-3xl p-12 text-center w-full max-w-[400px] shadow-2xl animate-in zoom-in-95 duration-400"
            style={{
              boxShadow: '0 40px 100px rgba(8,14,36,0.3)',
            }}
          >
            {mounted ? (
              <div className="w-19 h-19 rounded-full bg-green-50 dark:bg-green-900/20 border-2 border-green-300 dark:border-green-700 flex items-center justify-center mx-auto mb-6 p-2">
                <Image
                  src={theme === "dark" ? "/images/Apex Logos/Logo dark Mode V1.svg" : "/images/Apex Logos/Logo Light Mode.svg"}
                  alt="APEX Logo"
                  width={60}
                  height={60}
                  className="object-contain"
                />
              </div>
            ) : (
              <div className="w-19 h-19 rounded-full bg-green-50 dark:bg-green-900/20 border-2 border-green-300 dark:border-green-700 flex items-center justify-center text-4xl mx-auto mb-6">
                ✅
              </div>
            )}
            <h3 className="text-2xl font-extrabold text-foreground mb-2.5">
              You're all set!
            </h3>
            <p className="text-sm text-muted-foreground leading-relaxed mb-7">
              You've explored every feature of APEX NSE GPT. Start a new chat, upload a document, or use a quick-action to get going right away.
            </p>
            <button
              onClick={finishTour}
              className="w-full bg-gradient-to-br from-primary to-purple-600 text-primary-foreground border-none rounded-xl py-3.5 text-base font-bold cursor-pointer hover:opacity-88 transition-opacity"
            >
              Start Using APEX →
            </button>
          </div>
        </div>
      )}

      {/* Feedback Popup */}
      {showFeedbackPopup && (
        <FeedbackPopup onClose={() => {
          setShowFeedbackPopup(false);
          const autoShowFeedback = process.env.NEXT_PUBLIC_AUTO_SHOW_FEEDBACK_POPUP;
          if (autoShowFeedback === '1') {
            // Remove the flag so feedback popup can appear again after next tour
            localStorage.removeItem('apex-feedback-popup-shown-after-tour');
          } else {
            // Only set the seen flag if auto-show is disabled
            localStorage.setItem('apex-feedback-popup-seen', 'true');
          }
          if (onClose) onClose();
        }} />
      )}
    </>
  );
}

