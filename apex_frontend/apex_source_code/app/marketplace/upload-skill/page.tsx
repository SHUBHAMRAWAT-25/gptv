"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { MarketplaceLayout } from "@/features/marketplace/MarketplaceLayout";
import { UploadResponseModal, type UploadModalStatus } from "@/features/chat/UploadResponseModal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Upload, X, Loader2 } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import { getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { getJWTToken } from "@/lib/api/api-client";

export default function UploadSkillPage() {
  const router = useRouter();
  const { toast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isScrolledDown, setIsScrolledDown] = useState(false);

  const [formData, setFormData] = useState({
    name: "",
    description: "",
    category: "",
    tags: "",
  });

  const [markdownFile, setMarkdownFile] = useState<File | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [wordCount, setWordCount] = useState(0);
  const MAX_WORDS = 3000;

  // Modal state
  const [modalStatus, setModalStatus] = useState<UploadModalStatus>(null);
  const [modalData, setModalData] = useState({
    skillName: "",
    requestId: 0,
    errorDetails: "",
  });

  useEffect(() => {
    setMounted(true);
  }, []);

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

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => {
    const { name, value } = e.target;
    setFormData((prev) => ({ ...prev, [name]: value }));
  };

  const handleDescriptionChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const value = e.target.value;
    setFormData((prev) => ({ ...prev, description: value }));

    // Count words
    const words = value.trim() === '' ? 0 : value.trim().split(/\s+/).length;
    setWordCount(words);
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

    if (!formData.name.trim() || !formData.description.trim() || !formData.category.trim()) {
      toast({
        variant: "destructive",
        title: "Error",
        description: "Please fill in all required fields"
      });
      return;
    }

    setIsUploading(true);
    setModalStatus("loading");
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
        `/api/skills/upload?loginId=${encodeURIComponent(loginId)}&sessionId=${encodeURIComponent(sessionId)}`,
        {
          method: "POST",
          headers,
          body: uploadFormData,
          credentials: "include"
        }
      );

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        // Ensure error message is a string, not an object
        const errorMessage = typeof errorData.detail === 'string'
          ? errorData.detail
          : typeof errorData.message === 'string'
            ? errorData.message
            : JSON.stringify(errorData) || "Upload failed";
        throw new Error(errorMessage);
      }

      const data = await res.json();

      // Success!
      setModalStatus("success");
      setModalData({
        skillName: formData.name,
        requestId: data.request_id || 0,
        errorDetails: "",
      });

      // Reset form
      setFormData({ name: "", description: "", category: "", tags: "" });
      setMarkdownFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    } catch (error) {
      console.error("Error uploading skill:", error);

      // Error!
      setModalStatus("error");
      setModalData({
        skillName: formData.name,
        requestId: 0,
        errorDetails: error instanceof Error ? error.message : "Failed to upload skill",
      });
    } finally {
      setIsUploading(false);
    }
  };

  const handleModalClose = () => {
    setModalStatus(null);
  };

  const handleModalConfirm = () => {
    if (modalStatus === "success") {
      // Optionally redirect to browse page
      // router.push("/marketplace");
    }
  };

  return (
    <MarketplaceLayout isScrolledDown={isScrolledDown}>
      {/* Upload Response Modal */}
      <UploadResponseModal
        isOpen={modalStatus !== null}
        status={modalStatus}
        title={
          modalStatus === "success"
            ? "Skill Submitted Successfully"
            : modalStatus === "error"
              ? "Upload Error"
              : "Uploading..."
        }
        agentName={modalData.skillName}
        requestId={modalData.requestId}
        errorDetails={modalData.errorDetails}
        message={
          modalStatus === "success"
            ? "Your skill has been submitted and will be reviewed by our admin team shortly."
            : modalStatus === "error"
              ? "Please check your form and try again."
              : undefined
        }
        subtitle={
          modalStatus === "success"
            ? "You can view the status from the pending requests list."
            : undefined
        }
        confirmLabel={modalStatus === "success" ? "Close" : "Try Again"}
        onClose={handleModalClose}
        onConfirm={handleModalConfirm}
      />

      {/* Upload Form */}
      <div className="max-w-2xl">
        <form onSubmit={handleSubmit} className="bg-card border border-border rounded-lg p-8">
          <div className="space-y-6">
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
                  className="flex-shrink-0"
                  onClick={() => {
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
                  }}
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
                  onChange={handleDescriptionChange}
                  placeholder="Describe what this skill does..."
                  rows={4}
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

            {/* Submit */}
            <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-4">
              <p className="text-sm text-blue-900 dark:text-blue-200">
                ℹ️ Your skill will be reviewed by admins before appearing in the marketplace.
              </p>
            </div>

            <div className="flex gap-4">
              <Button type="submit" disabled={isUploading} className="flex-1">
                {isUploading ? (
                  <>
                    <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                    Uploading...
                  </>
                ) : (
                  "Submit Skill"
                )}
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setFormData({ name: "", description: "", category: "", tags: "" });
                  setMarkdownFile(null);
                  if (fileInputRef.current) fileInputRef.current.value = "";
                }}
              >
                Reset
              </Button>
            </div>
          </div>
        </form>
      </div>
    </MarketplaceLayout>
  );
}