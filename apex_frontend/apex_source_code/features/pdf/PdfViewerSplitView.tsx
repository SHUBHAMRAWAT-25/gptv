"use client";

import { useState, useRef, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { Download, X, FileText, File } from "lucide-react";
import { downloadChatArtifact } from "@/lib/api/api-client";
import { useToast } from "@/hooks/use-toast";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { BlobPdfIframe } from "@/components/ui/blob-pdf-iframe";

interface PdfViewerSplitViewProps {
  pdfUrl: string;
  pdfFilename: string;
  downloadId: string;
  content: string;
  pdfBlob?: Blob | null;
  onClose?: () => void;
}

export function PdfViewerSplitView({
  pdfUrl,
  pdfFilename,
  downloadId,
  content,
  pdfBlob,
  onClose,
}: PdfViewerSplitViewProps) {
  const { toast } = useToast();
  const [splitPosition, setSplitPosition] = useState(30);
  const [isDragging, setIsDragging] = useState(false);
  const [pdfLoadError, setPdfLoadError] = useState<string | null>(null);
  const [downloadUrl, setDownloadUrl] = useState<string | null>(null);
  const [localDownloadUrl, setLocalDownloadUrl] = useState<string | null>(null);
  const [iframeUrl, setIframeUrl] = useState<string | null>(null);
  
  // DEBUG: Log when viewer is opened
  useEffect(() => {
    console.log('📄 PdfViewerSplitView opened with URL:', pdfUrl);
    console.log('📄 PdfViewerSplitView URL type:', typeof pdfUrl);
    console.log('📄 PdfViewerSplitView URL length:', pdfUrl.length);
  }, [pdfUrl]);

  const pdfContainerRef = useRef<any>(null);
  const dragHandleRef = useRef<any>(null);
  const blobUrlRef = useRef<string | null>(null);

  const handleMouseDown = (e: any) => {
    e.preventDefault();
    setIsDragging(true);

    const handleMouseMove = (e: any) => {
      if (!isDragging || !pdfContainerRef.current) return;

      const containerRect = pdfContainerRef.current.getBoundingClientRect();
      const newPosition = ((e.clientX - containerRect.left) / containerRect.width) * 100;

      const limitedPosition = Math.min(Math.max(newPosition, 10), 70);
      setSplitPosition(limitedPosition);
    };

    const handleMouseUp = () => {
      setIsDragging(false);
      document.removeEventListener("mousemove", handleMouseMove);
      document.removeEventListener("mouseup", handleMouseUp);
    };

    document.addEventListener("mousemove", handleMouseMove);
    document.addEventListener("mouseup", handleMouseUp);
  };

  // Keep blob URL alive while viewer is open
  useEffect(() => {
    console.log('📄 PdfViewerSplitView useEffect: Setting blobUrlRef to:', pdfUrl);
    // Store the blob URL reference to keep it alive
    blobUrlRef.current = pdfUrl;

    // Create a download URL from the passed blob if available
    if (pdfBlob) {
      const url = URL.createObjectURL(pdfBlob);
      setDownloadUrl(url);
      setLocalDownloadUrl(url);
      console.log('📄 Created download URL from passed blob:', url);
    } else {
      // Fallback: fetch the PDF from the blob URL and create a download URL
      const createDownloadUrl = async () => {
        try {
          const response = await fetch(pdfUrl);
          if (response.ok) {
            const blob = await response.blob();
            const url = URL.createObjectURL(blob);
            setDownloadUrl(url);
            setLocalDownloadUrl(url);
            console.log('📄 Created download URL from fetch:', url);
          }
        } catch (error) {
          console.error('❌ Error creating download URL:', error);
        }
      };
      createDownloadUrl();
    }

    // Create iframe URL from the passed blob if available
    if (pdfBlob) {
      const url = URL.createObjectURL(pdfBlob);
      setIframeUrl(url);
      console.log('📄 Created iframe URL from passed blob:', url);
    } else {
      setIframeUrl(pdfUrl);
    }

    // NOTE: We don't revoke the URL here because the iframe needs it to load
    // The URL will be revoked in PdfIconButton's handleClosePreview
  }, [pdfUrl, pdfBlob]);

  // Cleanup effect for download URL
  useEffect(() => {
    return () => {
      if (downloadUrl) {
        URL.revokeObjectURL(downloadUrl);
        console.log('📄 Revoked download URL:', downloadUrl);
      }
      if (localDownloadUrl) {
        URL.revokeObjectURL(localDownloadUrl);
        console.log('📄 Revoked local download URL:', localDownloadUrl);
      }
      if (iframeUrl) {
        URL.revokeObjectURL(iframeUrl);
        console.log('📄 Revoked iframe URL:', iframeUrl);
      }
    };
  }, [downloadUrl, localDownloadUrl, iframeUrl]);

  const handleDownload = async () => {
    try {
      // Use the pre-created download URL
      if (downloadUrl) {
        const a = document.createElement('a');
        a.href = downloadUrl;
        a.download = pdfFilename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        // Don't revoke the URL here - it will be revoked in cleanup
      } else {
        // Fallback: fetch the PDF from the blob URL and download it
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
        
        // Clean up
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

  // Cleanup effect for local download URL
  useEffect(() => {
    return () => {
      if (localDownloadUrl) {
        URL.revokeObjectURL(localDownloadUrl);
        console.log('📄 Revoked local download URL:', localDownloadUrl);
      }
    };
  }, [localDownloadUrl]);

  function escapeHtml(text: string): string {
    if (!text) return '';
    return text
      .replace(/&/g, '&')
      .replace(/</g, '<')
      .replace(/>/g, '>')
      .replace(/"/g, '"')
      .replace(/'/g, '&#039;');
  }

  return (
    <div className="w-full h-full flex flex-col bg-background overflow-hidden">
      <div className="p-4 flex items-center justify-between border-b border-border">
        <div className="flex items-center gap-2">
          <FileText className="h-4 w-4 text-primary" />
          <h3 className="font-semibold text-foreground">PDF Viewer</h3>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7"
            onClick={handleDownload}
            title="Download PDF"
          >
            <File className="h-3.5 w-3.5" />
          </Button>
          {onClose && (
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              onClick={onClose}
              title="Cancel"
            >
              <X className="h-3.5 w-3.5" />
            </Button>
          )}
        </div>
      </div>

      <div
        ref={pdfContainerRef}
        className="flex w-full h-full overflow-hidden"
        style={{
          backgroundColor: "hsl(240 10% 95%)",
        }}
      >
        {/* Document Content Panel - Hidden as per user request */}
        {/* <div
          className="flex flex-col overflow-y-auto bg-card border-r border-border"
          style={{
            width: `${splitPosition}%`,
            minWidth: "10%",
            maxWidth: "70%",
          }}
        >
          <div className="border-b border-border p-4 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-primary" />
              <h3 className="font-semibold text-foreground">Document Content</h3>
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7"
                onClick={handleDownload}
                title="Download PDF"
              >
                <File className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>

          <div className="flex-1 p-4 overflow-y-auto">
            <div className="prose prose-sm max-w-none text-sm leading-relaxed whitespace-pre-wrap">
              {content}
            </div>
          </div>
        </div>

        <div
          ref={dragHandleRef}
          className="w-2 bg-primary/20 hover:bg-primary/40 cursor-col-resize transition-colors flex items-center justify-center"
          onMouseDown={handleMouseDown}
        >
          <div className="h-full w-0.5 bg-primary rounded-full"></div>
        </div> */}

        <div
          className="flex flex-col overflow-y-auto bg-background w-full"
        >

          <div className="flex-1 flex items-center justify-center p-4 bg-muted/20">
            {pdfLoadError ? (
              <div className="text-center p-8 bg-destructive/10 border border-destructive/50 rounded-lg">
                <div className="text-destructive mb-2">
                  <FileText className="h-8 w-8 mx-auto" />
                </div>
                <h3 className="font-semibold text-destructive mb-2">PDF Loading Error</h3>
                <p className="text-sm text-destructive/80 mb-4">{pdfLoadError}</p>
                <Button
                  variant="outline"
                  onClick={handleDownload}
                  className="gap-2"
                >
                  <File className="h-4 w-4" />
                  Download PDF
                </Button>
              </div>
            ) : (
              <div className="w-full h-full flex flex-col">
                <div style={{ display: 'none' }}>
                  {/* Hidden div to keep blob URL alive */}
                  <iframe src={pdfUrl} style={{ width: '1px', height: '1px', border: 'none' }} />
                </div>
                <BlobPdfIframe
                  src={iframeUrl || pdfUrl}
                  className="border border-border rounded-lg bg-white shadow-sm w-full h-full flex-1"
                  style={{
                    minHeight: '400px',
                  }}
                  title="PDF Preview"
                  onLoad={() => {
                    console.log('✅ PDF iframe loaded successfully');
                  }}
                />
                <div className="mt-2 text-center text-sm text-muted-foreground">
                  <p>PDF loaded successfully. If you don't see the PDF, try downloading it.</p>
                </div>
              </div>
            )}

            <style>{`
              /* Ensure the download link works properly */
              a[download] {
                display: none;
              }
            `}</style>
          </div>
        </div>
      </div>
    </div>
  );
}

export default PdfViewerSplitView;