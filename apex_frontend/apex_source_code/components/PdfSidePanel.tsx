'use client';

import * as React from 'react';
import { X, FileText, Quote } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { BlobPdfIframe } from '@/components/ui/blob-pdf-iframe';

interface PdfSidePanelProps {
  documentId: string;
  page: number;
  highlightQuote?: string;
  fileName: string;
  onClose: () => void;
}

export function PdfSidePanel({ documentId, page, highlightQuote, fileName, onClose }: PdfSidePanelProps) {
  const [isOpen, setIsOpen] = React.useState(true);
  const [pdfBlob, setPdfBlob] = React.useState<Blob | null>(null);
  const [isLoading, setIsLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (isOpen) {
      const loadPdf = async () => {
        setIsLoading(true);
        setError(null);

        try {
          // Fetch the PDF blob from the API
          const response = await fetch(`/api/documents/${documentId}/pdf`);

          if (!response.ok) {
            throw new Error(`Failed to load PDF: ${response.status} ${response.statusText}`);
          }

          const blob = await response.blob();

          if (!blob.type.includes('pdf')) {
            throw new Error('Invalid PDF format received');
          }

          setPdfBlob(blob);
        } catch (err) {
          const errorMessage = err instanceof Error ? err.message : 'Failed to load PDF';
          setError(errorMessage);
          console.error('Error loading PDF:', err);
        } finally {
          setIsLoading(false);
        }
      };

      loadPdf();
    }
  }, [isOpen, documentId]);

  const handleClose = () => {
    setIsOpen(false);
    onClose();
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex">
      <div className="fixed top-0 left-0 h-full w-80 bg-white border-r border-gray-200 shadow-lg overflow-y-auto">
        <div className="p-4 border-b border-gray-200 flex justify-between items-center">
          <div className="flex items-center gap-2">
            <FileText className="h-5 w-5 text-blue-600" />
            <h3 className="font-semibold text-sm truncate">{fileName}</h3>
          </div>
          <Button variant="ghost" size="icon" onClick={handleClose} className="h-8 w-8">
            <X className="h-4 w-4" />
          </Button>
        </div>

        <div className="p-4">
          {isLoading && (
            <div className="flex items-center justify-center h-32">
              <div className="h-8 w-8 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
            </div>
          )}

          {error && (
            <div className="text-red-500 text-sm p-4 bg-red-50 rounded">
              {error}
            </div>
          )}

          {!isLoading && !error && pdfBlob && (
            <div className="space-y-4">
              <div className="bg-gray-50 p-3 rounded">
                <BlobPdfIframe
                  src={URL.createObjectURL(pdfBlob)}
                  className="w-full h-64 border-0"
                />
                <div className="text-xs text-gray-500 mt-1 text-center">
                  Page {page}
                </div>
              </div>

              {highlightQuote && (
                <div className="bg-blue-50 p-3 rounded border-l-4 border-blue-500">
                  <div className="flex items-start gap-2">
                    <Quote className="h-4 w-4 text-blue-600 mt-0.5" />
                    <div className="text-sm text-gray-700">
                      <p className="font-medium text-blue-800 mb-1">Evidence Quote:</p>
                      <p className="text-xs">{highlightQuote}</p>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}