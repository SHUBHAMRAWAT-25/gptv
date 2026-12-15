"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Download, X, FileText, File } from "lucide-react";
import { useToast } from "@/hooks/use-toast";

interface ActualPdfViewerProps {
  pdfUrl: string;
  pdfFilename: string;
  onClose?: () => void;
}

export function ActualPdfViewer({
  pdfUrl,
  pdfFilename,
  onClose,
}: ActualPdfViewerProps) {
  const { toast } = useToast();
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const handleDownload = () => {
    try {
      const link = document.createElement('a');
      link.href = pdfUrl;
      link.download = pdfFilename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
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
    <div className="fixed inset-0 bg-background/80 backdrop-blur-sm z-50 flex">
      {onClose && (
        <Button
          variant="ghost"
          size="icon"
          className="absolute top-4 left-4 z-10 h-8 w-8 rounded-full bg-background/80 hover:bg-background active:bg-purple-600"
          onClick={onClose}
        >
          <X className="h-4 w-4" />
        </Button>
      )}

      <div className="flex w-full h-full overflow-hidden bg-background">
        <div className="flex-1 flex flex-col overflow-y-auto bg-card border-r border-border">
          <div className="border-b border-border p-4 flex items-center justify-between">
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
            </div>
          </div>

          <div className="flex-1 flex items-center justify-center p-4">
            {isLoading && (
              <div className="text-center">
                <p className="text-muted-foreground">Loading PDF...</p>
              </div>
            )}

            {error && (
              <div className="text-center text-red-500">
                <p>Error loading PDF: {error}</p>
                <Button
                  onClick={() => window.location.reload()}
                  className="mt-4"
                >
                  Retry
                </Button>
              </div>
            )}

            {!isLoading && !error && (
              <iframe
                src={`${pdfUrl}&preview=true`}
                className="border border-border rounded-lg bg-white shadow-sm w-full h-full"
                style={{
                  maxHeight: "calc(100vh - 120px)",
                }}
                title="PDF Preview"
                onLoad={() => setIsLoading(false)}
                onError={() => {
                  setError("Failed to load PDF");
                  setIsLoading(false);
                }}
                sandbox="allow-same-origin allow-scripts allow-popups allow-forms"
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default ActualPdfViewer;