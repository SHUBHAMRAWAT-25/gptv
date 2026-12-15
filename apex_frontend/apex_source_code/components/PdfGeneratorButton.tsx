'use client';

/* global window, document */
import { useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { createFastPdfFromText, downloadPdf } from '@/lib/fast-pdf-generator';

interface PdfGeneratorButtonProps {
  text: string;
  filename: string;
  variant?: 'default' | 'outline' | 'ghost' | 'destructive' | 'link';
  size?: 'default' | 'sm' | 'lg';
  className?: string;
}

export function PdfGeneratorButton({
  text,
  filename,
  variant = 'default',
  size = 'default',
  className = '',
}: PdfGeneratorButtonProps) {
  const [isGenerating, setIsGenerating] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);

  const handleGenerateAndDownload = async () => {
    setIsGenerating(true);
    try {
      // Generate PDF blob
      const pdfBlob = await createFastPdfFromText(text, filename);
      setIsGenerating(false);
      setIsDownloading(true);

      // Download PDF
      downloadPdf(pdfBlob, filename);
    } catch (error) {
      console.error('PDF generation failed:', error);
      setIsGenerating(false);
    } finally {
      setIsDownloading(false);
    }
  };

  return (
    <Button
      onClick={handleGenerateAndDownload}
      disabled={isGenerating || isDownloading}
      variant="default"
      size="default"
      className={className}
    >
      {isGenerating || isDownloading ? (
        <>
          <Loader2 className="h-4 w-4 animate-spin mr-2" />
          {isGenerating ? 'Generating PDF...' : 'Downloading...'}
        </>
      ) : (
        <>
          <Download className="h-4 w-4 mr-2" />
          Download PDF
        </>
      )}
    </Button>
  );
}