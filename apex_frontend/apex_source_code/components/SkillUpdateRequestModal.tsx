"use client";

import { useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Label } from "@/components/ui/label";
import { AlertCircle, CheckCircle2, Loader2, Upload } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";

interface SkillUpdateRequestModalProps {
  isOpen: boolean;
  onClose: () => void;
  skillId: number;
  skillName: string;
  currentData: {
    name: string;
    description: string;
    category: string;
    tags: string[];
    md_version: string;
  };
  loginId: string;
  sessionId?: string;
  onSuccess?: () => void;
}

const CATEGORIES = [
  "Data Analysis",
  "Document Processing",
  "Customer Support",
  "Finance",
  "HR",
  "Developer",
  "Testing & QA",
  "DevOps",
  "Project Management",
  "Documentation",
  "Security",
  "Database",
  "SDLC Automation",
  "Other",
];

export function SkillUpdateRequestModal({
  isOpen,
  onClose,
  skillId,
  skillName,
  currentData,
  loginId,
  sessionId,
  onSuccess,
}: SkillUpdateRequestModalProps) {
  const [formData, setFormData] = useState({
    proposed_name: currentData.name,
    proposed_description: currentData.description,
    proposed_category: currentData.category,
    proposed_tags: currentData.tags.join(", "),
    proposed_md_version: currentData.md_version,
  });

  const [mdFile, setMdFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [wordCount, setWordCount] = useState(0);
  const MAX_WORDS = 3000;

  const handleInputChange = (
    e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>
  ) => {
    const { name, value } = e.target;
    setFormData((prev) => ({
      ...prev,
      [name]: value,
    }));
  };

  const handleDescriptionChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const value = e.target.value;
    setFormData((prev) => ({
      ...prev,
      proposed_description: value,
    }));

    // Count words
    const words = value.trim() === '' ? 0 : value.trim().split(/\s+/).length;
    setWordCount(words);
  };

  const handleSelectChange = (value: string) => {
    setFormData((prev) => ({
      ...prev,
      proposed_category: value,
    }));
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const file = e.target.files[0];
      if (!file.name.endsWith(".md") && !file.name.endsWith(".markdown")) {
        setError("Please select a Markdown file (.md or .markdown)");
        return;
      }
      if (file.size > 1_000_000) {
        setError("File size must be less than 1MB");
        return;
      }
      setMdFile(file);
      setError(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setLoading(true);

    try {
      if (!mdFile) {
        setError("Please select a Markdown file");
        setLoading(false);
        return;
      }

      // Create FormData for multipart submission
      const submitFormData = new FormData();
      submitFormData.append("proposed_name", formData.proposed_name);
      submitFormData.append(
        "proposed_description",
        formData.proposed_description
      );
      submitFormData.append("proposed_category", formData.proposed_category);
      submitFormData.append("proposed_tags", formData.proposed_tags);
      submitFormData.append(
        "proposed_md_version",
        formData.proposed_md_version
      );
      submitFormData.append("proposed_md", mdFile);

      const params = new URLSearchParams({
        loginId,
        ...(sessionId && { sessionId }),
      });

      const response = await fetch(
        `/api/skills-marketplace/${skillId}/request-update?${params}`,
        {
          method: "POST",
          body: submitFormData,
        }
      );

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(
          errorData.message || "Failed to submit update request"
        );
      }

      const data = await response.json();
      setSuccess(true);

      // Reset form
      setTimeout(() => {
        setFormData({
          proposed_name: currentData.name,
          proposed_description: currentData.description,
          proposed_category: currentData.category,
          proposed_tags: currentData.tags.join(", "),
          proposed_md_version: currentData.md_version,
        });
        setMdFile(null);
        setSuccess(false);
        onClose();
        if (onSuccess) {
          onSuccess();
        }
      }, 2000);
    } catch (err) {
      const errorMessage =
        err instanceof Error ? err.message : "An error occurred";
      setError(errorMessage);
      console.error("Update request error:", err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={onClose}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Request Skill Update</DialogTitle>
          <DialogDescription>
            Submit an update request for "{skillName}". An admin will review
            and approve your changes.
          </DialogDescription>
        </DialogHeader>

        {error && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}

        {success && (
          <Alert className="border-green-200 bg-green-50">
            <CheckCircle2 className="h-4 w-4 text-green-600" />
            <AlertDescription className="text-green-800">
              Update request submitted successfully! Pending admin approval.
            </AlertDescription>
          </Alert>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Skill Name */}
          <div className="space-y-2">
            <Label htmlFor="proposed_name">Skill Name</Label>
            <Input
              id="proposed_name"
              name="proposed_name"
              placeholder="New skill name"
              value={formData.proposed_name}
              onChange={handleInputChange}
              required
              disabled={loading}
            />
          </div>

          {/* Description */}
          <div className="space-y-2">
            <Label htmlFor="proposed_description">Description</Label>
            <div className="relative">
              <Textarea
                id="proposed_description"
                name="proposed_description"
                placeholder="Detailed description of what this skill does"
                value={formData.proposed_description}
                onChange={handleDescriptionChange}
                required
                disabled={loading}
                rows={3}
                className="pr-20"
              />
              <div className="absolute bottom-2 right-2 text-xs text-white bg-gray-800 dark:bg-gray-700 px-2 py-1 rounded">
                {wordCount} / {MAX_WORDS} words
              </div>
            </div>
          </div>

          {/* Category & Tags Row */}
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label htmlFor="proposed_category">Category</Label>
              <Select
                value={formData.proposed_category}
                onValueChange={handleSelectChange}
                disabled={loading}
              >
                <SelectTrigger id="proposed_category">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CATEGORIES.map((cat) => (
                    <SelectItem key={cat} value={cat}>
                      {cat}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-2">
              <Label htmlFor="proposed_tags">Tags (comma-separated)</Label>
              <Input
                id="proposed_tags"
                name="proposed_tags"
                placeholder="e.g., analytics, automation, reporting"
                value={formData.proposed_tags}
                onChange={handleInputChange}
                disabled={loading}
              />
            </div>
          </div>

          {/* MD Version */}
          <div className="space-y-2">
            <Label htmlFor="proposed_md_version">MD Version</Label>
            <Input
              id="proposed_md_version"
              name="proposed_md_version"
              placeholder="e.g., 1.1.0"
              value={formData.proposed_md_version}
              onChange={handleInputChange}
              required
              disabled={loading}
            />
          </div>

          {/* MD File Upload */}
          <div className="space-y-2">
            <Label htmlFor="md-file">Markdown Configuration File</Label>
            <div className="relative">
              <input
                id="md-file"
                type="file"
                accept=".md,.markdown"
                onChange={handleFileChange}
                disabled={loading}
                className="hidden"
              />
              <label
                htmlFor="md-file"
                className="flex items-center justify-center gap-2 rounded-lg border-2 border-dashed border-gray-300 px-4 py-6 text-sm text-gray-600 hover:cursor-pointer hover:border-gray-400 hover:bg-gray-50"
              >
                <Upload className="h-4 w-4" />
                {mdFile ? mdFile.name : "Click to upload Markdown file"}
              </label>
            </div>
            {mdFile && (
              <p className="text-xs text-green-600">
                ✓ File selected: {mdFile.name} ({(mdFile.size / 1024).toFixed(2)} KB)
              </p>
            )}
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={onClose}
              disabled={loading}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={loading || !mdFile}>
              {loading && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              {loading ? "Submitting..." : "Submit Update Request"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}