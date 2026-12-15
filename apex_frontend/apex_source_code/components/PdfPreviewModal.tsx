"use client";

import {
  DocumentPreviewPanel,
  type DockedPreview,
  type PreviewArtifactType,
} from "@/components/DocumentPreviewPanel";

type PdfPreviewModalProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  downloadId: string;
  filename: string;
  responseContent?: string;
};

/**
 * Legacy API — when open, renders the docked panel shell.
 * Prefer ChatArea split + DocumentPreviewPanel.
 */
export function PdfPreviewModal({
  open,
  onOpenChange,
  downloadId,
  filename,
  responseContent,
}: PdfPreviewModalProps) {
  if (!open) return null;
  const preview: DockedPreview = {
    downloadId,
    filename,
    artifactType: "pdf",
    responseContent,
  };
  return (
    <div className="fixed inset-0 z-50 flex bg-background/80 p-4 md:p-8">
      <div className="mx-auto h-full w-full max-w-5xl overflow-hidden rounded-xl border border-border shadow-lg">
        <DocumentPreviewPanel preview={preview} onClose={() => onOpenChange(false)} />
      </div>
    </div>
  );
}

export type { PreviewArtifactType };
