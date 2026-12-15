'use client';

import { useState } from 'react';
import { FileText, Loader2, Eye } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { SimplePdfViewer } from '@/components/SimplePdfViewer';
import { processResponseToPdf } from '@/lib/markdown-to-pdf-pipeline';

interface PdfGenerationButtonProps {
  response: any;
  filename?: string;
  children?: React.ReactNode;
  className?: string;
}

export function PdfGenerationButton({
  response,
  filename,
  children,
  className = '',
}: PdfGenerationButtonProps) {
  const [isGenerating, setIsGenerating] = useState(false);
  const [showPdfViewer, setShowPdfViewer] = useState(false);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [pdfFilename, setPdfFilename] = useState<string>('document.pdf');

  const handleGeneratePdf = async () => {
    setIsGenerating(true);
    try {
      // Process the complete pipeline: response -> markdown -> PDF
      const result = processResponseToPdf(response, filename);

      // Store the PDF data
      setPdfUrl(result.pdfUrl);
      setPdfFilename(result.filename);

      // Open the PDF viewer
      setShowPdfViewer(true);

      // Log storage info for debugging
      console.log('PDF stored at:', result.storage.filePath);
      console.log('Download URL:', result.storage.downloadUrl);
    } catch (error) {
      console.error('Error generating PDF:', error);
      alert('Failed to generate PDF. Please try again.');
    } finally {
      setIsGenerating(false);
    }
  };

  return (
    <>
      <Button
        onClick={handleGeneratePdf}
        disabled={isGenerating}
        className={`flex items-center gap-2 ${className}`}
      >
        {isGenerating ? (
          <>
            <Loader2 className="h-4 w-4 animate-spin" />
            <span>Generating PDF...</span>
          </>
        ) : (
          <>
            <FileText className="h-4 w-4" />
            {children || <span>Generate PDF</span>}
          </>
        )}
      </Button>

      {pdfUrl && showPdfViewer && (
        <SimplePdfViewer
          isOpen={showPdfViewer}
          onClose={() => setShowPdfViewer(false)}
          pdfUrl={pdfUrl}
          filename={pdfFilename}
        />
      )}
    </>
  );
}