"use client";
import { useState, useCallback, useEffect } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { X, Upload } from "lucide-react";
import { cn } from "@/lib/utils";

interface Step1UploadProps {
  uploadedFiles: File[];
  onFilesChange: (files: File[]) => void;
  onNext: () => void;
}


export function Step1Upload({
  uploadedFiles,
  onFilesChange,
  onNext,
}: Step1UploadProps) {
  const [isDragOver, setIsDragOver] = useState(false);

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(true);
  };

  const handleDragLeave = () => {
    setIsDragOver(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);
    const files = Array.from(e.dataTransfer.files).filter((file) => {
      const ext = file.name.split(".").pop()?.toLowerCase();
      return ["txt", "docx", "pdf"].includes(ext || "");
    });
    onFilesChange([...uploadedFiles, ...files]);
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []).filter((file) => {
      const ext = file.name.split(".").pop()?.toLowerCase();
      return ["txt", "docx", "pdf"].includes(ext || "");
    });
    onFilesChange([...uploadedFiles, ...files]);
    // Reset input to allow selecting the same file again
    e.target.value = "";
  };

  const handleRemoveFile = (index: number) => {
    const newFiles = uploadedFiles.filter((_, i) => i !== index);
    onFilesChange(newFiles);
  };

  const formatFileSize = (bytes: number) => {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  };

  const getFileIcon = (fileName: string) => {
    const ext = fileName.split(".").pop()?.toLowerCase();
    if (ext === "pdf") return "📄";
    if (ext === "docx") return "📝";
    if (ext === "txt") return "📃";
    return "📄";
  };

  return (
    <div className="max-w-4xl mx-auto bg-white rounded-2xl shadow-lg p-8 mt-2">
      <h2 className="text-xl font-bold">Upload Document</h2>
      <p className="text-sm text-muted-foreground">
        Limit 500MB per file • TXT, DOCX, PDF
      </p>

      <div
        className={cn(
          "border-2 border-dashed rounded-xl p-12 mt-2 text-center transition-colors",
          isDragOver
            ? "border-primary bg-primary/5"
            : "border-purple-400/40"
        )}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        <Upload className="h-16 w-16 mx-auto mb-4 text-primary" />

        <p className="text-lg font-medium mb-2">
          Drag your file(s) to start uploading
        </p>

        <p className="text-muted-foreground mb-4">OR</p>

        <label>
          <input
            type="file"
            multiple
            accept=".txt,.docx,.pdf"
            onChange={handleFileSelect}
            className="hidden"
          />
          <Button asChild>
            <span>Browse files</span>
          </Button>
        </label>
      </div>

      <p className="text-sm text-muted-foreground mt-2">
        Only support TXT, DOCX, PDF files
      </p>

      {/* Uploaded Files List */}
      {uploadedFiles.length > 0 && (
        <div className="space-y-2 mt-6">
          <h3 className="text-sm font-semibold text-foreground mb-2">
            Uploaded Files ({uploadedFiles.length})
          </h3>
          {uploadedFiles.map((file, index) => (
            <div
              key={`${file.name}-${index}`}
              className="flex items-center justify-between p-3 bg-muted rounded-lg border border-border hover:bg-muted/80 transition-colors"
            >
              <div className="flex items-center gap-3 flex-1 min-w-0">
                <span className="text-2xl flex-shrink-0">{getFileIcon(file.name)}</span>
                <div className="flex-1 min-w-0">
                  <p className="font-medium text-sm truncate" title={file.name}>
                    {file.name}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {formatFileSize(file.size)}
                  </p>
                </div>
              </div>
              <Button
                variant="ghost"
                size="icon"
                onClick={() => handleRemoveFile(index)}
                className="flex-shrink-0 ml-2"
                aria-label={`Remove ${file.name}`}
              >
                <X className="h-4 w-4" />
              </Button>
            </div>
          ))}
        </div>
      )}

      <div className="flex justify-end gap-3 mt-6">
        <Button variant="outline">Cancel</Button>
        <Button
          onClick={onNext}
          disabled={uploadedFiles.length === 0}
        >
          Next
        </Button>
      </div>
    </div>
  );
}
