"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { AlertCircle, ImageIcon, Loader2 } from "lucide-react";
import { getSessionId } from "@/lib/api-client-helpers";
import { getJWTToken } from "@/lib/api-client";

interface ImageGenerationModalProps {
  isOpen: boolean;
  onClose: () => void;
}

async function authHeaders(): Promise<Record<string, string>> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Session-Id": getSessionId(),
  };
  try {
    const token = await getJWTToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  } catch {
    /* session-only */
  }
  return headers;
}

export function ImageGenerationModal({ isOpen, onClose }: ImageGenerationModalProps) {
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [stubMode, setStubMode] = useState(false);
  const [needsApiKey, setNeedsApiKey] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [size, setSize] = useState("1024x1024");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [imageSrc, setImageSrc] = useState<string | null>(null);

  const loadStatus = useCallback(async () => {
    try {
      const res = await fetch("/api/image-generation/status", {
        headers: await authHeaders(),
        cache: "no-store",
      });
      const data = (await res.json()) as {
        configured?: boolean;
        stub?: boolean;
        needs_api_key?: boolean;
        provider?: string;
      };
      setConfigured(Boolean(data.configured));
      setStubMode(Boolean(data.stub));
      setNeedsApiKey(Boolean(data.needs_api_key));
    } catch {
      setConfigured(false);
    }
  }, []);

  useEffect(() => {
    if (isOpen) {
      void loadStatus();
      setError(null);
    } else {
      setImageSrc(null);
      setLoading(false);
    }
  }, [isOpen, loadStatus]);

  const handleGenerate = async () => {
    const trimmed = prompt.trim();
    if (!trimmed) {
      setError("Enter a prompt describing the image you want.");
      return;
    }
    setLoading(true);
    setError(null);
    setImageSrc(null);
    try {
      const res = await fetch("/api/image-generation/generate", {
        method: "POST",
        headers: await authHeaders(),
        body: JSON.stringify({ prompt: trimmed, size }),
      });
      const data = (await res.json()) as {
        success?: boolean;
        error?: string;
        image_url?: string;
        image_b64?: string;
        image_format?: string;
      };
      if (!data.success) {
        setError(data.error || "Image generation failed.");
        return;
      }
      if (data.image_url) {
        setImageSrc(data.image_url);
      } else if (data.image_b64) {
        const fmt = data.image_format || "png";
        const mime =
          fmt === "svg" ? "image/svg+xml" : fmt === "jpeg" ? "image/jpeg" : fmt === "webp" ? "image/webp" : "image/png";
        setImageSrc(`data:${mime};base64,${data.image_b64}`);
      } else {
        setError("No image was returned.");
      }
    } catch {
      setError("Could not reach the server. Try again later.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <ImageIcon className="h-5 w-5 text-[#312B8B]" />
            Image generation
          </DialogTitle>
          <DialogDescription>
            Create an image from a text prompt. API endpoint and key are read from server configuration (llm.env).
          </DialogDescription>
        </DialogHeader>

        {stubMode && (
          <div className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 dark:bg-amber-950/30 dark:border-amber-800 p-3 text-sm text-amber-900 dark:text-amber-100">
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
            <p>
              <strong>Stub mode</strong> (<code className="text-xs">IMAGE_GEN_STUB=1</code>) only checks the UI — it does{" "}
              <strong>not</strong> call an image AI, so you will not get a real person or scene. Turn stub off and set{" "}
              <code className="text-xs">IMAGE_GEN_API_URL</code> / <code className="text-xs">IMAGE_GEN_API_KEY</code> in{" "}
              <code className="text-xs">llm.env</code>, then restart the backend.
            </p>
          </div>
        )}

        {needsApiKey && (
          <div className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 dark:bg-amber-950/30 dark:border-amber-800 p-3 text-sm text-amber-900 dark:text-amber-100">
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
            <p>
              Get a <strong>free</strong> Pollinations key at{" "}
              <a
                href="https://enter.pollinations.ai"
                target="_blank"
                rel="noreferrer"
                className="underline font-medium"
              >
                enter.pollinations.ai
              </a>
              , add <code className="text-xs">IMAGE_GEN_API_KEY=sk_…</code> to <code className="text-xs">llm.env</code>
              , and restart the backend.
            </p>
          </div>
        )}

        {configured === false && !stubMode && !needsApiKey && (
          <div className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 dark:bg-amber-950/30 dark:border-amber-800 p-3 text-sm text-amber-900 dark:text-amber-100">
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
            <p>
              Set <code className="text-xs">IMAGE_GEN_API_URL</code> and{" "}
              <code className="text-xs">IMAGE_GEN_API_KEY</code> in backend llm.env, then restart the API server.
            </p>
          </div>
        )}

        <div className="space-y-3">
          <div className="space-y-1.5">
            <Label htmlFor="img-gen-prompt">Prompt</Label>
            <Textarea
              id="img-gen-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="A serene mountain landscape at sunset, digital art"
              rows={4}
              disabled={loading}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="img-gen-size">Size</Label>
            <select
              id="img-gen-size"
              value={size}
              onChange={(e) => setSize(e.target.value)}
              disabled={loading}
              className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm"
            >
              <option value="1024x1024">1024×1024</option>
              <option value="1024x1792">1024×1792</option>
              <option value="1792x1024">1792×1024</option>
            </select>
          </div>

          {error && (
            <p className="text-sm text-red-600 dark:text-red-400 flex items-start gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              {error}
            </p>
          )}

          <Button
            type="button"
            onClick={() => void handleGenerate()}
            disabled={loading || configured === false || needsApiKey}
            className="w-full"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                Generating…
              </>
            ) : (
              "Generate image"
            )}
          </Button>

          {imageSrc && (
            <div className="rounded-lg border border-gray-200 dark:border-gray-700 overflow-hidden bg-muted/30">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={imageSrc} alt="Generated" className="w-full h-auto max-h-[min(50vh,420px)] object-contain" />
              <div className="p-2 flex justify-end gap-2 border-t border-gray-100 dark:border-gray-700">
                <Button variant="outline" size="sm" asChild>
                  <a href={imageSrc} download="generated-image.png" target="_blank" rel="noreferrer">
                    Download
                  </a>
                </Button>
              </div>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}