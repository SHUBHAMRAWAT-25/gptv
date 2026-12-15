"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Download, FileWarning, Loader2, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  downloadBlobAsFile,
  downloadChatArtifact,
  fetchChatArtifactBlob,
} from "@/lib/api-client";
import { cn } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";

export type PreviewArtifactType = "pdf" | "excel" | "docx" | "text";

export type DockedPreview = {
  downloadId: string;
  filename: string;
  artifactType: PreviewArtifactType;
  /** Optional assistant text for context (not required for docked split). */
  responseContent?: string;
};

type DocumentPreviewPanelProps = {
  preview: DockedPreview;
  onClose: () => void;
};

function labelForType(t: PreviewArtifactType): string {
  switch (t) {
    case "excel":
      return "Excel";
    case "docx":
      return "Word";
    case "text":
      return "Text";
    default:
      return "PDF";
  }
}

function ensureFilename(name: string, artifactType: PreviewArtifactType): string {
  const base = (name || "document").trim() || "document";
  const lower = base.toLowerCase();
  if (artifactType === "pdf" && !lower.endsWith(".pdf")) return `${base.replace(/\.[^.]+$/, "")}.pdf`;
  if (artifactType === "excel" && !/\.xlsx?$/i.test(lower)) return `${base.replace(/\.[^.]+$/, "")}.xlsx`;
  if (artifactType === "docx" && !lower.endsWith(".docx")) return `${base.replace(/\.[^.]+$/, "")}.docx`;
  if (artifactType === "text" && !lower.endsWith(".txt")) return `${base.replace(/\.[^.]+$/, "")}.txt`;
  return base;
}

/**
 * Inline document preview for chat split view (same screen — not a new tab/window).
 */
export function DocumentPreviewPanel({ preview, onClose }: DocumentPreviewPanelProps) {
  const { downloadId, filename, artifactType } = preview;
  const { toast } = useToast();
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [blob, setBlob] = useState<Blob | null>(null);
  const [iframeUrl, setIframeUrl] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const objectUrlRef = useRef<string | null>(null);

  const revokeUrl = useCallback(() => {
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
  }, []);

  const resetPreviewState = useCallback(() => {
    revokeUrl();
    setBlob(null);
    setIframeUrl(null);
    setLoadError(null);
    setLoading(false);
  }, [revokeUrl]);

  useEffect(() => {
    if (!downloadId) return;

    let cancelled = false;
    resetPreviewState();
    setLoading(true);

    (async () => {
      try {
        const rawBlob = await fetchChatArtifactBlob(downloadId);
        if (cancelled) return;

        if (artifactType === "pdf") {
          const nextBlob =
            rawBlob.type === "application/pdf"
              ? rawBlob
              : new Blob([await rawBlob.arrayBuffer()], { type: "application/pdf" });
          const head = new Uint8Array(await nextBlob.slice(0, 5).arrayBuffer());
          const magic = String.fromCharCode(...head);
          if (!magic.startsWith("%PDF")) {
            throw new Error("This file does not look like a valid PDF. Try regenerating the report.");
          }
          const url = URL.createObjectURL(nextBlob);
          objectUrlRef.current = url;
          setBlob(nextBlob);
          setIframeUrl(url);
        } else {
          // For non-PDF files, just store the blob for download
          setBlob(rawBlob);
        }
        setLoading(false);
      } catch (e) {
        if (cancelled) return;
        resetPreviewState();
        setLoadError(
          e instanceof Error
            ? e.message || `Could not load ${labelForType(artifactType)}.`
            : `This ${labelForType(artifactType)} is invalid or corrupted and cannot be previewed.`
        );
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [downloadId, artifactType, resetPreviewState]);

  useEffect(() => {
    return () => {
      revokeUrl();
    };
  }, [revokeUrl]);

  const displayName = ensureFilename(filename, artifactType);
  const typeLabel = labelForType(artifactType);

  const handleDownload = useCallback(async () => {
    const name = ensureFilename(filename, artifactType);
    setDownloading(true);
    try {
      if (blob) {
        downloadBlobAsFile(blob, name);
        return;
      }
      await downloadChatArtifact(downloadId, name);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Download failed";
      toast({
        variant: "destructive",
        title: `Could not download ${labelForType(artifactType)}`,
        description: msg,
      });
    } finally {
      setDownloading(false);
    }
  }, [artifactType, blob, downloadId, filename, toast]);

  const canDownload = !loading && (!!blob || !!downloadId) && !downloading;

  return (
    <div className="flex h-full min-h-0 w-full flex-col border-l border-border bg-background">
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-3 py-2.5">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-foreground">{displayName}</p>
          <p className="truncate text-[11px] text-muted-foreground">{typeLabel} preview</p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <Button
            type="button"
            size="sm"
            className="h-8"
            disabled={!canDownload}
            onClick={() => void handleDownload()}
          >
            {downloading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Download className="h-4 w-4" />
            )}
            Download
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="h-8 w-8"
            onClick={onClose}
            title="Close preview"
            aria-label="Close preview"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>
      </header>

      <div className="relative min-h-0 flex-1" aria-busy={loading}>
        {loading && (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-background/80 text-muted-foreground">
            <Loader2 className="h-8 w-8 animate-spin text-primary" />
            <p className="text-sm">Loading {typeLabel} preview…</p>
          </div>
        )}

        {!loading && loadError && (
          <div className="flex h-full min-h-[240px] flex-col items-center justify-center gap-3 px-6 text-center">
            <FileWarning className="h-10 w-10 text-destructive" />
            <p className="text-sm font-medium text-foreground">Unable to preview this {typeLabel}</p>
            <p className="max-w-md text-xs text-muted-foreground sm:text-sm">
              {/ARTIFACT_NOT_FOUND|expired|not found/i.test(loadError)
                ? "This file link expired. Please ask again to create a fresh file."
                : loadError}
            </p>
            {downloadId && (
              <Button
                type="button"
                size="sm"
                onClick={() => void handleDownload()}
                disabled={downloading}
              >
                <Download className="h-4 w-4" />
                Try download anyway
              </Button>
            )}
          </div>
        )}

        {!loading && !loadError && artifactType === "pdf" && iframeUrl && (
          <iframe
            key={iframeUrl}
            src={iframeUrl}
            title={displayName}
            className="h-full w-full border-0 bg-white"
          />
        )}

        {!loading && !loadError && artifactType !== "pdf" && (
          <div className="flex h-full min-h-[240px] flex-col items-center justify-center gap-3 px-6 text-center">
            <FileWarning className="h-10 w-10 text-destructive" />
            <p className="text-sm font-medium text-foreground">Preview not available for {typeLabel} files</p>
            <p className="max-w-md text-xs text-muted-foreground sm:text-sm">
              {typeLabel} files can be downloaded but cannot be previewed in the browser.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
