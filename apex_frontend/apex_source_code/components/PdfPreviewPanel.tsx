"use client";

import { useState, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { Download, X, FileText, File } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import { BlobPdfIframe } from "@/components/ui/blob-pdf-iframe";

interface PdfPreviewPanelProps {
  pdfUrl: string;
  pdfFilename: string;
  pdfBlob?: Blob | null;
  onClose: () => void;
}

export function PdfPreviewPanel({ pdfUrl, pdfFilename, pdfBlob, onClose }: PdfPreviewPanelProps) {
  const { toast } = useToast();
  const [iframeUrl, setIframeUrl] = useState<string | null>(null);
  const [downloadUrl, setDownloadUrl] = useState<string | null>(null);
  const [pdfLoadError, setPdfLoadError] = useState<string | null>(null);

  // Create iframe and download URLs
  useEffect(() => {
    let createdUrl: string | null = null;

    if (pdfBlob) {
      createdUrl = URL.createObjectURL(pdfBlob);
      setIframeUrl(createdUrl);
      setDownloadUrl(createdUrl);
    } else {
      setIframeUrl(pdfUrl);
      // Fetch the PDF to create a download URL
      const createDownloadUrl = async () => {
        try {
          const response = await fetch(pdfUrl);
          if (response.ok) {
            const blob = await response.blob();
            createdUrl = URL.createObjectURL(blob);
            setDownloadUrl(createdUrl);
          }
        } catch (error) {
          console.error('❌ Error creating download URL:', error);
        }
      };
      createDownloadUrl();
    }

    return () => {
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [pdfUrl, pdfBlob]);

  const handleDownload = async () => {
    try {
      if (downloadUrl) {
        const a = document.createElement('a');
        a.href = downloadUrl;
        a.download = pdfFilename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      } else {
        const response = await fetch(pdfUrl);
        if (!response.ok) {
          throw new Error(`Failed to fetch PDF: ${response.status} ${response.statusText}`);
        }
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = pdfFilename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      }
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Download failed";
      toast({
        variant: "destructive",
        title: "Could not download file",
        description: msg,
      });
    }
  };

  return (
    <div className="flex flex-col h-full w-full bg-background">
      {/* Header */}
      <div className="border-b border-border px-3 py-2.5 flex items-center justify-between flex-shrink-0 bg-card">
        <div className="flex items-center gap-2 min-w-0">
          <FileText className="h-4 w-4 text-primary flex-shrink-0" />
          <h3 className="font-semibold text-foreground text-sm truncate" title={pdfFilename}>
            {pdfFilename}
          </h3>
        </div>
        <div className="flex items-center gap-1 flex-shrink-0">
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7"
            onClick={handleDownload}
            title="Download PDF"
          >
            <Download className="h-3.5 w-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7"
            onClick={onClose}
            title="Close PDF preview"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {/* PDF Preview */}
      <div className="flex-1 overflow-hidden p-3 min-h-0">
        {pdfLoadError ? (
          <div className="text-center p-8 bg-destructive/10 border border-destructive/50 rounded-lg h-full flex flex-col items-center justify-center">
            <div className="text-destructive mb-2">
              <FileText className="h-8 w-8 mx-auto" />
            </div>
            <h3 className="font-semibold text-destructive mb-2">PDF Loading Error</h3>
            <p className="text-sm text-destructive/80 mb-4">{pdfLoadError}</p>
            <Button variant="outline" onClick={handleDownload} className="gap-2">
              <File className="h-4 w-4" />
              Download PDF
            </Button>
          </div>
        ) : (
          <div className="w-full h-full flex flex-col">
            <BlobPdfIframe
              src={iframeUrl || pdfUrl}
              className="border border-border rounded-lg bg-white shadow-sm w-full h-full flex-1"
              style={{ minHeight: '300px' }}
              title="PDF Preview"
              onLoad={() => {
                console.log('✅ PDF iframe loaded successfully in side panel');
              }}
              onError={() => {
                setPdfLoadError("Failed to load PDF");
              }}
            />
            <div className="mt-2 text-center text-xs text-muted-foreground">
              <p>PDF loaded successfully. If you don't see the PDF, try downloading it.</p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default PdfPreviewPanel;
