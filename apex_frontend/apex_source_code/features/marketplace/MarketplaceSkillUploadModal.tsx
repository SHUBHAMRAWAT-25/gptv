"use client";

import { useState, useRef } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Upload, X, Loader2, CheckCircle, AlertCircle } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import { getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { getJWTToken } from "@/lib/api/api-client";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";

export type SkillUploadModalState = "form" | "loading" | "success" | "error";

interface MarketplaceSkillUploadModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess?: () => void;
}

export function MarketplaceSkillUploadModal({
  isOpen,
  onClose,
  onSuccess,
}: MarketplaceSkillUploadModalProps) {
  const { toast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [state, setState] = useState<SkillUploadModalState>("form");
  const [formData, setFormData] = useState({
    name: "",
    description: "",
    category: "",
    tags: "",
  });

  const [markdownFile, setMarkdownFile] = useState<File | null>(null);
  const [successData, setSuccessData] = useState({ skillName: "", requestId: 0 });
  const [errorMessage, setErrorMessage] = useState("");
  const [wordCount, setWordCount] = useState(0);
  const MAX_WORDS = 3000;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files[0]) {
      const file = files[0];
      if (file.type === "text/markdown" || file.name.endsWith(".md") || file.name.endsWith(".markdown")) {
        setMarkdownFile(file);
        toast({
          title: "File selected",
          description: `${file.name} ready to upload`
        });
      } else {
        toast({
          variant: "destructive",
          title: "Invalid file",
          description: "Please select a Markdown file (.md or .markdown)"
        });
      }
    }
  };

  const handleInputChange = (
    e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>
  ) => {
    const { name, value } = e.target;
    setFormData((prev) => ({ ...prev, [name]: value }));

    // Count words for description field
    if (name === "description") {
      const words = value.trim() === '' ? 0 : value.trim().split(/\s+/).length;
      setWordCount(words);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!markdownFile) {
      toast({
        variant: "destructive",
        title: "Error",
        description: "Please select a Markdown file"
      });
      return;
    }

    if (
      !formData.name.trim() ||
      !formData.description.trim() ||
      !formData.category.trim()
    ) {
      toast({
        variant: "destructive",
        title: "Error",
        description: "Please fill in all required fields"
      });
      return;
    }

    setState("loading");
    try {
      const loginId = await getLoginId();
      const sessionId = getSessionId();
      const jwtToken = await getJWTToken();

      const headers: HeadersInit = {};
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const uploadFormData = new FormData();
      uploadFormData.append("markdown_file", markdownFile);
      uploadFormData.append("name", formData.name);
      uploadFormData.append("description", formData.description);
      uploadFormData.append("category", formData.category);
      uploadFormData.append("tags", formData.tags || "");

      const res = await fetch(
        `/api/skills-marketplace/upload?loginId=${encodeURIComponent(loginId)}&sessionId=${encodeURIComponent(sessionId)}`,
        {
          method: "POST",
          headers,
          body: uploadFormData,
          credentials: "include"
        }
      );

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        const errorMessage = typeof errorData.detail === 'string'
          ? errorData.detail
          : typeof errorData.message === 'string'
            ? errorData.message
            : JSON.stringify(errorData) || "Upload failed";
        throw new Error(errorMessage);
      }

      const data = await res.json();

      // Success!
      setSuccessData({
        skillName: formData.name,
        requestId: data.request_id || 0,
      });
      setState("success");
      onSuccess?.();
    } catch (error) {
      console.error("Error uploading skill:", error);
      setErrorMessage(error instanceof Error ? error.message : "Failed to upload skill");
      setState("error");
    }
  };

  const handleDownloadSample = () => {
    const sampleMarkdown = `# Sample Skill

## Description
This is a sample skill to demonstrate the Markdown structure for APEX Marketplace.

## Features
- Feature 1: Description of first feature
- Feature 2: Description of second feature
- Feature 3: Description of third feature

## Usage
\`\`\`markdown
Example usage of the skill
\`\`\`

## Requirements
- Input: Description of required input
- Output: Description of expected output

## Example
\`\`\`markdown
Input:
\`\`\`
{
  "parameter": "value"
}
\`\`\`

Output:
\`\`\`
{
  "result": "output"
}
\`\`\`
\`\`\`

## Notes
Additional notes about the skill usage and limitations.`;
    const blob = new Blob([sampleMarkdown], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'sample_skill.md';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const handleClose = () => {
    // Reset state when closing modal
    setState("form");
    setFormData({ name: "", description: "", category: "", tags: "" });
    setMarkdownFile(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
    setErrorMessage("");
    onClose();
  };

  return (
    <Dialog open={isOpen} onOpenChange={handleClose}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
        {/* Form State */}
        {state === "form" && (
          <form onSubmit={handleSubmit}>
            <DialogHeader>
              <DialogTitle>Submit Skill to Marketplace</DialogTitle>
              <DialogDescription>
                Upload your Markdown skill for review by our admin team
              </DialogDescription>
            </DialogHeader>

            <div className="space-y-6 py-4">
              {/* File Upload */}
              <div>
                <label className="block text-sm font-medium text-foreground mb-2">
                  Markdown File *
                </label>
                <div className="flex gap-2 mb-2">
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".md,.markdown"
                    onChange={handleFileChange}
                    className="hidden"
                  />
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="flex-1 border-2 border-dashed border-border rounded-lg p-6 text-center hover:border-primary transition-colors"
                  >
                    <Upload className="h-8 w-8 mx-auto mb-2 text-muted-foreground" />
                    <p className="text-sm font-medium text-foreground">
                      Click to upload Markdown file
                    </p>
                    <p className="text-xs text-muted-foreground mt-1">
                      or drag and drop
                    </p>
                  </button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleDownloadSample}
                  >
                    <Upload className="h-4 w-4 mr-2" />
                    Download Sample MD
                  </Button>
                </div>
                {markdownFile && (
                  <div className="mt-2 flex items-center justify-between bg-secondary p-3 rounded-md">
                    <span className="text-sm text-foreground">{markdownFile.name}</span>
                    <button
                      type="button"
                      onClick={() => {
                        setMarkdownFile(null);
                        if (fileInputRef.current) fileInputRef.current.value = "";
                      }}
                      className="text-muted-foreground hover:text-foreground"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                )}
              </div>

              {/* Skill Name */}
              <div>
                <label className="block text-sm font-medium text-foreground mb-2">
                  Skill Name *
                </label>
                <Input
                  type="text"
                  name="name"
                  value={formData.name}
                  onChange={handleInputChange}
                  placeholder="e.g., Data Analysis Skill"
                  required
                />
              </div>

              {/* Description */}
              <div>
                <label className="block text-sm font-medium text-foreground mb-2">
                  Description *
                </label>
                <div className="relative">
                  <textarea
                    name="description"
                    value={formData.description}
                    onChange={handleInputChange}
                    placeholder="Describe what this skill does..."
                    rows={3}
                    className="w-full px-3 py-2 bg-background border border-border rounded-md text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary pr-20"
                    required
                  />
                  <div className="absolute bottom-2 right-2 text-xs text-white bg-gray-800 dark:bg-gray-700 px-2 py-1 rounded">
                    {wordCount} / {MAX_WORDS} words
                  </div>
                </div>
              </div>

              {/* Category */}
              <div>
                <label className="block text-sm font-medium text-foreground mb-2">
                  Category *
                </label>
                <select
                  name="category"
                  value={formData.category}
                  onChange={handleInputChange}
                  className="w-full px-3 py-2 bg-background border border-border rounded-md text-foreground focus:outline-none focus:ring-2 focus:ring-primary"
                  required
                >
                  <option value="">Select a category</option>
                  <option value="Data Analysis">Data Analysis</option>
                  <option value="Document Processing">Document Processing</option>
                  <option value="Customer Support">Customer Support</option>
                  <option value="Finance">Finance</option>
                  <option value="HR">HR</option>
                  <option value="Developer">Developer</option>
                  <option value="Testing & QA">Testing & QA</option>
                  <option value="DevOps">DevOps</option>
                  <option value="Project Management">Project Management</option>
                  <option value="Documentation">Documentation</option>
                  <option value="Security">Security</option>
                  <option value="Database">Database</option>
                  <option value="SDLC Automation">SDLC Automation</option>
                  <option value="Other">Other</option>
                </select>
              </div>

              {/* Tags */}
              <div>
                <label className="block text-sm font-medium text-foreground mb-2">
                  Tags (comma-separated)
                </label>
                <Input
                  type="text"
                  name="tags"
                  value={formData.tags}
                  onChange={handleInputChange}
                  placeholder="e.g., analytics, automation, reporting"
                />
              </div>

              {/* Info */}
              <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-4">
                <p className="text-sm text-blue-900 dark:text-blue-200">
                  ℹ️ Your skill will be reviewed by admins before appearing in the marketplace.
                </p>
              </div>

              {/* Actions */}
              <div className="flex gap-3">
                <Button type="submit" className="flex-1">
                  Submit Skill
                </Button>
                <Button type="button" variant="outline" onClick={handleClose}>
                  Cancel
                </Button>
              </div>
            </div>
          </form>
        )}

        {/* Loading State */}
        {state === "loading" && (
          <div className="flex flex-col items-center justify-center py-12">
            <Loader2 className="h-12 w-12 animate-spin text-primary mb-4" />
            <p className="text-lg font-semibold text-foreground">Uploading...</p>
            <p className="text-sm text-muted-foreground mt-2">
              Please wait while we process your skill
            </p>
          </div>
        )}

        {/* Success State */}
        {state === "success" && (
          <div className="flex flex-col items-center justify-center py-8 space-y-4">
            <CheckCircle className="h-16 w-16 text-green-500" />
            <div className="text-center">
              <h3 className="text-xl font-semibold text-foreground">
                Upload Successful!
              </h3>
              <p className="text-sm text-muted-foreground mt-2">
                Your skill has been submitted for review
              </p>
            </div>

            <div className="space-y-2 w-full">
              <div>
                <p className="text-xs text-muted-foreground mb-1">Skill Name</p>
                <p className="font-semibold text-foreground text-center">
                  {successData.skillName}
                </p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground mb-1">Request ID</p>
                <p className="font-mono text-sm bg-secondary p-2 rounded text-foreground text-center">
                  #{successData.requestId}
                </p>
              </div>
            </div>

            <div className="bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-lg p-3 w-full">
              <p className="text-sm text-green-900 dark:text-green-200">
                ✓ We'll notify you when it's approved
              </p>
            </div>

            <Button onClick={handleClose} className="w-full">
              Close
            </Button>
          </div>
        )}

        {/* Error State */}
        {state === "error" && (
          <div className="flex flex-col items-center justify-center py-8 space-y-4">
            <AlertCircle className="h-16 w-16 text-red-500" />
            <div className="text-center">
              <h3 className="text-xl font-semibold text-foreground">
                Upload Failed
              </h3>
              <p className="text-sm text-muted-foreground mt-2">
                There was an issue uploading your skill
              </p>
            </div>

            <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-3 w-full">
              <p className="text-xs font-semibold text-red-900 dark:text-red-200 mb-1">
                Error:
              </p>
              <p className="text-sm text-red-800 dark:text-red-300 font-mono break-words">
                {errorMessage}
              </p>
            </div>

            <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-3 w-full">
              <p className="text-xs text-blue-900 dark:text-blue-200">
                💡 Make sure your Markdown file is valid and all required fields are filled.
              </p>
            </div>

            <div className="flex gap-3 w-full">
              <Button
                onClick={() => setState("form")}
                variant="outline"
                className="flex-1"
              >
                Try Again
              </Button>
              <Button onClick={handleClose} variant="outline" className="flex-1">
                Cancel
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}