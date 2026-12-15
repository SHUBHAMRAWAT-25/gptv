"use client";

import { useState } from "react";
import { Sidebar } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { ProgressStepper } from "@/components/RegulatoryDocument/ProgressStepper";
import { Step1Upload } from "@/components/RegulatoryDocument/Step1Upload";
import { Step2Preprocess } from "@/components/RegulatoryDocument/Step2Preprocess";
import { Step3SelectTemplate } from "@/components/RegulatoryDocument/Step3SelectTemplate";
import { Step4Summarise } from "@/components/RegulatoryDocument/Step4Summarise";
import { Step5Export } from "@/components/RegulatoryDocument/Step5Export";
import { cn } from "@/lib/utils";

type Step = 1 | 2 | 3 | 4 | 5;

const steps = [
  { id: 1, label: "Upload File" },
  { id: 2, label: "Preprocess" },
  { id: 3, label: "Summarise" },
  { id: 4, label: "Select Template" },
  { id: 5, label: "Export as PDF" },
];


export default function RegulatoryDocumentSummary() {
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [currentStep, setCurrentStep] = useState<Step>(1);
  const [uploadedFiles, setUploadedFiles] = useState<File[]>([]);
  const [templateData, setTemplateData] = useState<any>(null);
  const [summaryData, setSummaryData] = useState<any>(null);

  const handleNext = () => {
    if (currentStep < 5) {
      setCurrentStep((prev) => (prev + 1) as Step);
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
        return <Step2Preprocess onNext={handleNext} />;
      case 3:
        // After preprocessing, show document preview (Summarise)
        return (
          <Step4Summarise
            summaryData={summaryData}
            onSummaryChange={setSummaryData}
            onNext={handleNext}
          />
        );
      case 4:
        // Then show template selection
        return (
          <Step3SelectTemplate
            templateData={templateData}
            onTemplateChange={setTemplateData}
            onNext={handleNext}
          />
        );
      case 5:
        return <Step5Export />;
      default:
        return null;
    }
  };

  return (
    <div className="min-h-screen bg-background">
      <Sidebar isOpen={isSidebarOpen} showchats={false} />
      <Header
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)}
      />
      <main
        className={cn(
          "transition-all duration-300 pt-[var(--header-offset)] min-w-0",
          isSidebarOpen ? "sm:ml-[var(--sidebar-width)]" : "ml-0"
        )}
      >
        <div className="container mx-auto px-4 sm:px-6 min-w-0">
          <div className="mb-12 relative z-10 bg-background py-6">
            <ProgressStepper currentStep={currentStep} steps={steps} />
          </div>
          <div className="mt-4 relative z-0">{renderStep()}</div>
        </div>
      </main>
    </div>
  );
}

