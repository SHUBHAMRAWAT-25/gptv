'use client';

/* global window, URL */
import { useState, useEffect } from 'react';
import { Eye } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { PdfViewerSplitView } from '@/features/pdf/PdfViewerSplitView';
import { createFastPdfFromText } from '@/lib/fast-pdf-generator';
import { getJWTToken } from '@/lib/api/api-client';

interface PdfIconButtonProps {
  pdfUrl: string;
  pdfFilename: string;
  downloadId: string;
  content: string;
  className?: string;
}

interface PdfIconButtonState {
  pdfBlob: Blob | null;
}

export function PdfIconButton({
  pdfUrl,
  pdfFilename,
  downloadId,
  content,
  className = '',
}: PdfIconButtonProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [generatedPdfUrl, setGeneratedPdfUrl] = useState<string | null>(null);
  const [pdfBlob, setPdfBlob] = useState<Blob | null>(null);

  // DEBUG: validate whether the fixed PDF panel overlaps the chat composer / main area
  useEffect(() => {
    if (isOpen) {
      const t = setTimeout(() => {
        const composer = document.querySelector('[data-composer-root]') as HTMLElement | null;
        const panel = document.querySelector('[data-pdf-panel-root]') as HTMLElement | null;
        const composerRect = composer?.getBoundingClientRect();
        const panelRect = panel?.getBoundingClientRect();
        console.log('[PDF-PANEL-DEBUG] PDF preview panel OPENED', {
          panelRect: panelRect ? { left: Math.round(panelRect.left), right: Math.round(panelRect.right), width: Math.round(panelRect.width) } : null,
          viewportWidth: window.innerWidth,
          composerRect: composerRect ? { left: Math.round(composerRect.left), right: Math.round(composerRect.right), width: Math.round(composerRect.width) } : null,
          composerOverlapsPanel: composerRect && panelRect ? composerRect.right > panelRect.left : 'not-measured',
        });
      }, 400);
      return () => clearTimeout(t);
    }
    console.log('[PDF-PANEL-DEBUG] PDF preview panel CLOSED');
  }, [isOpen]);

  // Keep the layout in sync with the panel: reserve the panel's width via a CSS
  // variable on <html> so <main> and the fixed bottom composer can shrink while
  // the panel is open (and restore when it closes or this component unmounts).
  useEffect(() => {
    const root = document.documentElement;
    root.style.setProperty('--pdf-panel-width', isOpen ? 'min(600px, 100vw)' : '0px');
    return () => {
      root.style.setProperty('--pdf-panel-width', '0px');
    };
  }, [isOpen]);

  const handleOpenPreview = async () => {
    let generatedPdfUrl: string | null = null;
    try {
      console.log('📄 PdfIconButton: PDF button clicked, calling backend API');
      console.log('   Filename:', pdfFilename);

      // Check if this is a backend API call or an artifact download
      if (pdfUrl.startsWith('/api/generate-pdf')) {
        console.log('   → Making POST request to backend PDF generation API');

        // Extract content from the URL query parameter
        const urlParams = new URLSearchParams(pdfUrl.split('?')[1]);
        const encodedContent = urlParams.get('content') || '';
        // Decode the URL-encoded content
        const content = encodedContent ? decodeURIComponent(encodedContent) : '';

        // Get JWT token for authentication
        const jwtToken = await getJWTToken();

        // Build headers with JWT token if available
        const headers: Record<string, string> = {
          'Content-Type': 'application/json',
        };
        if (jwtToken) {
          headers['Authorization'] = `Bearer ${jwtToken}`;
        }

        // Call the backend API using POST with JSON body (matching other API calls)
        const response = await fetch('/api/generate-pdf', {
          method: 'POST',
          headers: headers,
          body: JSON.stringify({
            content: content,
            filename: pdfFilename
          }),
          credentials: 'include', // Include cookies for authentication
        });

        console.log('   ← Backend response status:', response.status);
        console.log('   ← Backend response content-type:', response.headers.get('content-type'));

        // Check if response is JSON (error) or PDF
        const contentType = response.headers.get('content-type');
        if (!response.ok) {
          let errorDetails = await response.text();
          console.error('   ❌ Backend error:', errorDetails);
          
          // If response is JSON, parse it for better error message
          if (contentType && contentType.includes('application/json')) {
            try {
              const errorData = JSON.parse(errorDetails);
              errorDetails = errorData.error || errorData.details || errorDetails;
            } catch {
              // Keep original error text
            }
          }
          throw new Error(`Backend returned status ${response.status}: ${errorDetails}`);
        }

        // Verify we got PDF content
        if (contentType && !contentType.includes('application/pdf')) {
          const errorDetails = await response.text();
          console.error('   ❌ Expected PDF but got:', contentType);
          throw new Error(`Expected application/pdf but got ${contentType || 'unknown'}`);
        }

        // Get the PDF as blob directly (backend returns PDF bytes, not JSON)
        const blob = await response.blob();
        
        // DEBUG: Log blob details
        console.log('   📦 Blob details:', {
          size: blob.size,
          type: blob.type,
          text: await blob.text().catch(() => 'Could not read blob as text')
        });

        // Verify we got a valid PDF blob
        if (blob.size === 0) {
          throw new Error('Received empty PDF from backend');
        }

        // Store the blob for later use
        setPdfBlob(blob);
        
        // Create object URL for the blob
        generatedPdfUrl = URL.createObjectURL(blob);
        console.log('   ✅ PDF generated successfully, blob URL created:', generatedPdfUrl);
        setGeneratedPdfUrl(generatedPdfUrl);
        setIsOpen(true);
      } else if (pdfUrl.startsWith('/api/artifacts/')) {
        console.log('   → Downloading existing PDF artifact from backend');

        // Download the existing artifact
        const response = await fetch(pdfUrl, {
          method: 'GET',
          credentials: 'include',
        });

        if (!response.ok) {
          throw new Error(`Backend returned status ${response.status}`);
        }

        const blob = await response.blob();
        setPdfBlob(blob);
        const url = URL.createObjectURL(blob);
        setGeneratedPdfUrl(url);
        setIsOpen(true);
      } else {
        console.log('   → Using direct PDF URL:', pdfUrl);

        // Use the direct URL
        setGeneratedPdfUrl(pdfUrl);
        setIsOpen(true);
      }
    } catch (error) {
      console.error('❌ Error generating PDF preview:', error);
      alert('Failed to generate PDF preview. Please try again.');
    } finally {
      // Cleanup on error - revoke URL if it was created but not set in state
      if (generatedPdfUrl && !isOpen) {
        URL.revokeObjectURL(generatedPdfUrl);
      }
    }
  };

  const handleClosePreview = () => {
    if (generatedPdfUrl) {
      URL.revokeObjectURL(generatedPdfUrl);
    }
    if (pdfBlob) {
      // Don't revoke the blob - it's needed for download
      setPdfBlob(null);
    }
    setIsOpen(false);
    setGeneratedPdfUrl(null);
  };

  return (
    <>
      <Button
        onClick={handleOpenPreview}
        variant="ghost"
        size="icon"
        className={`h-12 w-12 rounded-full transition-colors ${className} ${isOpen ? 'bg-primary text-primary-foreground' : 'hover:bg-primary hover:text-primary-foreground'}`}
        aria-label="View PDF Preview"
      >
        <Eye className="h-6 w-6" />
      </Button>

      {isOpen && generatedPdfUrl && (
        <div data-pdf-panel-root className="fixed top-0 right-0 h-full w-[min(600px,100vw)] bg-background border-l border-border z-40 shadow-lg overflow-hidden">
          <PdfViewerSplitView
            pdfUrl={generatedPdfUrl}
            pdfFilename={pdfFilename}
            downloadId={downloadId}
            content={content}
            pdfBlob={pdfBlob}
            onClose={handleClosePreview}
          />
        </div>
      )}
    </>
  );
}