"use client";

import { Download, File, FileSpreadsheet, FileText, Loader2, Presentation } from "lucide-react";
import { cn } from "@/lib/utils";
import { downloadChatArtifact } from "@/lib/api-client";
import { useToast } from "@/hooks/use-toast";
import {
  artifactFormatLabel,
  inferArtifactType,
  type ChatArtifact,
  type ChatArtifactType,
} from "@/lib/chat-artifacts";
import { useState } from "react";

function ArtifactIcon({ type }: { type: ChatArtifactType }) {
  const cls = "h-4 w-4 shrink-0";
  switch (type) {
    case "excel":
      return <FileSpreadsheet className={cn(cls, "text-emerald-600 dark:text-emerald-400")} aria-hidden />;
    case "word":
      return <FileText className={cn(cls, "text-blue-600 dark:text-blue-400")} aria-hidden />;
    case "txt":
      return <FileText className={cn(cls, "text-slate-600 dark:text-slate-300")} aria-hidden />;
    case "ppt":
      return <Presentation className={cn(cls, "text-amber-600 dark:text-amber-400")} aria-hidden />;
    case "html":
      return <FileText className={cn(cls, "text-orange-600 dark:text-orange-400")} aria-hidden />;
    case "pdf":
      return <FileText className={cn(cls, "text-red-600 dark:text-red-400")} aria-hidden />;
    default:
      return <File className={cn(cls, "text-yellow-500")} aria-hidden />;
  }
}

interface ArtifactCardProps {
  artifact: ChatArtifact;
  selected?: boolean;
  onPreview: (artifact: ChatArtifact) => void;
}

export function ArtifactCard({ artifact, selected, onPreview }: ArtifactCardProps) {
  const { toast } = useToast();
  const [downloading, setDownloading] = useState(false);
  const type = inferArtifactType(artifact.type, artifact.filename);
  const label = artifactFormatLabel(type);

  const handleDownload = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (downloading) return;
    setDownloading(true);
    try {
      await downloadChatArtifact(artifact.downloadId, artifact.filename);
    } catch (err) {
      toast({
        variant: "destructive",
        title: "Could not download file",
        description: err instanceof Error ? err.message : "Download failed",
      });
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div
      className={cn(
        "inline-flex items-stretch max-w-full rounded-lg border bg-muted/40 text-sm font-medium text-foreground",
        "transition-colors",
        selected
          ? "border-primary ring-2 ring-primary/30 bg-primary/5"
          : "border-border hover:bg-muted/70"
      )}
    >
      <button
        type="button"
        onClick={() => onPreview(artifact)}
        className="inline-flex items-center gap-2 px-3 py-2 text-left min-w-0 focus-visible:outline-none"
        title={`Preview ${artifact.filename}`}
      >
        <ArtifactIcon type={type} />
        <span className="truncate max-w-[min(100%,220px)]">{artifact.filename}</span>
        <span className="text-xs text-muted-foreground shrink-0">({label})</span>
      </button>
      <button
        type="button"
        onClick={handleDownload}
        disabled={downloading}
        className="inline-flex items-center px-2 border-l border-border text-muted-foreground hover:text-foreground hover:bg-muted/80 rounded-r-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        title={`Download ${artifact.filename}`}
        aria-label={`Download ${artifact.filename}`}
      >
        {downloading ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
        ) : (
          <Download className="h-3.5 w-3.5" />
        )}
      </button>
    </div>
  );
}
