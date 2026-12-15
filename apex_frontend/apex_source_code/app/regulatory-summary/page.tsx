"use client";

// Fix TypeScript DOM types
declare const document: any;

import { useMemo, useState, useEffect, useRef } from "react";
import { Sidebar } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { ProgressStepper } from "@/components/RegulatoryDocument/ProgressStepper";
import { Step1Upload } from "@/components/RegulatoryDocument/Step1Upload";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

type Step = 1 | 2 | 3;
const templateOptions = [
  { value: "compliance", label: "Compliance Highlights" },
  { value: "risk", label: "Risk Assessment" },
  { value: "action", label: "Actionable Summary" },
];

export default function RegulatoryLegalSummary() {
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [currentStep, setCurrentStep] = useState<Step>(1);
  const [uploadedFiles, setUploadedFiles] = useState<File[]>([]);
  const [selectedTemplate, setSelectedTemplate] = useState("");
  const [summaryText, setSummaryText] = useState("");
  const [isScrolledDown, setIsScrolledDown] = useState(false);
  const lastScrollYRef = useRef(0);

  // Handle new summary creation
  const handleNewChat = () => {
    // Reset all summary state
    setIsScrolledDown(false);
    setCurrentStep(1);
    setUploadedFiles([]);
    setSelectedTemplate("");
    setSummaryText("");
    lastScrollYRef.current = 0;
  };

  // Track scroll position to show/hide header
  useEffect(() => {
    const handleScroll = () => {
      const currentScrollY = (document.documentElement as any).scrollTop || (document.body as any).scrollTop;

      // Determine scroll direction
      if (currentScrollY > lastScrollYRef.current) {
        // Scrolling down - hide header
        setIsScrolledDown(true);
      } else if (currentScrollY < lastScrollYRef.current) {
        // Scrolling up - show header
        setIsScrolledDown(false);
      }

      // Update last scroll position
      lastScrollYRef.current = currentScrollY;
    };

    (document as any).addEventListener("scroll", handleScroll, { passive: true });
    return () => (document as any).removeEventListener("scroll", handleScroll);
  }, []);

  const selectedTemplateLabel = useMemo(
    () => templateOptions.find((opt) => opt.value === selectedTemplate)?.label,
    [selectedTemplate],
  );
  const mappedStep = currentStep;
  const customSteps = [
    { id: 1, label: "Upload File" },
    { id: 2, label: "Select Template" },
    { id: 3, label: "Summarise" },
  ];

  const handleNext = () => {
    if (currentStep === 1) {
      if (uploadedFiles.length === 0) return;
      setCurrentStep(2);
      return;
    }
    if (currentStep === 2) {
      if (!selectedTemplate) return;
      const files = uploadedFiles.map((f) => f.name).join(", ");
      const summary = `Generated ${selectedTemplateLabel} for ${files || "document"}.\n\n- Key point 1\n- Key point 2\n- Recommendation/next steps`;
      setSummaryText(summary);
      setCurrentStep(3);
      return;
    }
  };

  const handleBack = () => {
    if (currentStep > 1) {
      setCurrentStep((prev) => (prev - 1) as Step);
    }
  };

  const renderStep = () => {
    switch (currentStep) {
      case 1:
        return (
          <Step1Upload
            uploadedFiles={uploadedFiles}
            onFilesChange={setUploadedFiles}
            onNext={handleNext}
          />
        );
      case 2:
        return (
          <div className="max-w-4xl mx-auto bg-white rounded-2xl shadow-lg p-8 mt-2">
            <h2 className="text-xl font-bold">Choose Summary Type</h2>
            <p className="text-sm text-muted-foreground mb-6">
              Select the preferred summary template to generate the output.
            </p>
            <div className="grid gap-4">
              <div className="space-y-2">
                <Label htmlFor="summary-step-template">Select summary category</Label>
                <Select
                  value={selectedTemplate}
                  onValueChange={(value) => setSelectedTemplate(value)}
                >
                  <SelectTrigger id="summary-step-template">
                    <SelectValue placeholder="Choose one" />
                  </SelectTrigger>
                  <SelectContent>
                    {templateOptions.map((opt) => (
                      <SelectItem key={opt.value} value={opt.value}>
                        {opt.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div className="flex justify-end gap-3 mt-8">
              <Button variant="outline" onClick={handleBack}>
                Back
              </Button>
              <Button onClick={handleNext} disabled={!selectedTemplate}>
                Generate Summary
              </Button>
            </div>
          </div>
        );
      case 3:
        return (
          <div className="max-w-4xl mx-auto bg-white rounded-2xl shadow-lg p-8 mt-2">
            <h2 className="text-xl font-bold">Summary Result</h2>
            <p className="text-sm text-muted-foreground mb-6">
              Based on your selection, this is your extracted summary.
            </p>
            <div className="border rounded-lg p-4 bg-muted/40 whitespace-pre-wrap text-sm">
              {summaryText}
            </div>
          </div>
        );
      default:
        return null;
    }
  };

  return (
    <div className="min-h-screen bg-background">
      <Sidebar isOpen={isSidebarOpen} showchats={true} section={'Summary'}  onNewChat={handleNewChat} onChatSelect={() => {}}/>
      <Header
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)}
        isScrolledDown={isScrolledDown}
      />
      <main
        className={cn(
          "transition-all duration-300",
          isScrolledDown ? "pt-0" : "pt-[var(--header-offset)]",
          isSidebarOpen ? "sm:ml-[var(--sidebar-width)]" : "ml-0",
        )}
      >
        <div className="container mx-auto px-4 sm:px-6 min-w-0">
          <div className="mb-6 relative z-10 bg-background py-4">
          </div>
          <div className="mb-4">
            <ProgressStepper currentStep={mappedStep} steps={customSteps} />
          </div>
          <div className="mt-4 relative z-0">{renderStep()}</div>
        </div>
      </main>
    </div>
  );
}