'use client';

import * as React from 'react';

export function usePdfBlobViewer() {
  const [pdfBlob, setPdfBlob] = React.useState<Blob | null>(null);
  const [isLoading, setIsLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const loadPdf = (documentId: string) => {
    return async () => {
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
  };

  return {
    pdfBlob,
    isLoading,
    error,
    loadPdf,
  };
}

export default usePdfBlobViewer;