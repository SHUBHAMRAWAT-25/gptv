"use client";

import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { CheckCircle, AlertCircle, Loader2, X } from "lucide-react";

export type UploadModalStatus = "loading" | "success" | "error" | null;

interface UploadModalProps {
  isOpen: boolean;
  status: UploadModalStatus;
  title?: string;
  message?: string;
  subtitle?: string;
  agentName?: string;
  requestId?: number;
  errorDetails?: string;
  onClose: () => void;
  onConfirm?: () => void;
  confirmLabel?: string;
}

export function UploadResponseModal({
  isOpen,
  status,
  title,
  message,
  subtitle,
  agentName,
  requestId,
  errorDetails,
  onClose,
  onConfirm,
  confirmLabel = "Close",
}: UploadModalProps) {
  if (status === "loading") {
    return (
      <Dialog open={isOpen} onOpenChange={onClose}>
        <DialogContent className="max-w-md">
          <div className="flex flex-col items-center justify-center py-8">
            <Loader2 className="h-12 w-12 animate-spin text-primary mb-4" />
            <p className="text-lg font-semibold text-foreground">Uploading...</p>
            <p className="text-sm text-muted-foreground mt-2">
              Please wait while we process your agent
            </p>
          </div>
        </DialogContent>
      </Dialog>
    );
  }

  if (status === "success") {
    return (
      <Dialog open={isOpen} onOpenChange={onClose}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <CheckCircle className="h-6 w-6 text-green-500" />
              {title || "Upload Successful"}
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-4 py-4">
            <div>
              <p className="text-sm text-muted-foreground mb-1">Agent Name</p>
              <p className="font-semibold text-foreground text-lg">{agentName}</p>
            </div>
            
            <div>
              <p className="text-sm text-muted-foreground mb-1">Request ID</p>
              <p className="font-mono text-sm bg-secondary p-2 rounded text-foreground">
                #{requestId}
              </p>
            </div>

            <div className="bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-lg p-4">
              <p className="text-sm text-green-900 dark:text-green-200">
                ✓ Your agent has been submitted successfully and is now pending review by our admin team.
              </p>
            </div>

            {message && (
              <p className="text-sm text-muted-foreground">
                {message}
              </p>
            )}

            {subtitle && (
              <p className="text-xs text-muted-foreground italic">
                {subtitle}
              </p>
            )}
          </div>

          <div className="flex gap-3">
            <Button
              onClick={() => {
                onConfirm?.();
                onClose();
              }}
              className="flex-1"
            >
              {confirmLabel}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    );
  }

  if (status === "error") {
    return (
      <Dialog open={isOpen} onOpenChange={onClose}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <AlertCircle className="h-6 w-6 text-red-500" />
              {title || "Upload Failed"}
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-4 py-4">
            <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-4">
              <p className="text-sm font-semibold text-red-900 dark:text-red-200 mb-2">
                Error
              </p>
              <p className="text-sm text-red-800 dark:text-red-300">
                You are not able to update. Please try again after some time.
              </p>
            </div>

            {subtitle && (
              <p className="text-xs text-muted-foreground italic">
                {subtitle}
              </p>
            )}
          </div>

          <div className="flex gap-3">
            <Button
              onClick={() => {
                onConfirm?.();
                onClose();
              }}
              className="flex-1"
            >
              {confirmLabel}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    );
  }

  return null;
}
