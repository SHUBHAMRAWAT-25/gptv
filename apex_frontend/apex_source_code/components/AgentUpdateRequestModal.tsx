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

interface AgentUpdateRequestModalProps {
  isOpen: boolean;
  onClose: () => void;
  agentId: number;
  agentName: string;
  currentData: {
    name: string;
    description: string;
    category: string;
    tags: string[];
    yaml_version: string;
  };
  loginId: string;
  sessionId?: string;
  onSuccess?: () => void;
}

const CATEGORIES = [
  "Sales",
  "Marketing",
  "Customer Service",
  "HR",
  "Finance",
  "Operations",
  "IT Support",
  "Research",
  "Analytics",
  "Other",
];

export function AgentUpdateRequestModal({
  isOpen,
  onClose,
  agentId,
  agentName,
  currentData,
  loginId,
  sessionId,
  onSuccess,
}: AgentUpdateRequestModalProps) {
  const [formData, setFormData] = useState({
    proposed_name: currentData.name,
    proposed_description: currentData.description,
    proposed_category: currentData.category,
    proposed_tags: currentData.tags.join(", "),
    proposed_yaml_version: currentData.yaml_version,
  });

  const [yamlFile, setYamlFile] = useState<File | null>(null);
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
      if (!file.name.endsWith(".yaml") && !file.name.endsWith(".yml")) {
        setError("Please select a YAML file (.yaml or .yml)");
        return;
      }
      if (file.size > 1_000_000) {
        setError("File size must be less than 1MB");
        return;
      }
      setYamlFile(file);
      setError(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setLoading(true);

    try {
      if (!yamlFile) {
        setError("Please select a YAML file");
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
        "proposed_yaml_version",
        formData.proposed_yaml_version
      );
      submitFormData.append("proposed_yaml", yamlFile);

      const params = new URLSearchParams({
        loginId,
        ...(sessionId && { sessionId }),
      });

      const response = await fetch(
        `/api/agents-marketplace/${agentId}/request-update?${params}`,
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
          proposed_yaml_version: currentData.yaml_version,
        });
        setYamlFile(null);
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
          <DialogTitle>Request Agent Update</DialogTitle>
          <DialogDescription>
            Submit an update request for "{agentName}". An admin will review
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
          {/* Agent Name */}
          <div className="space-y-2">
            <Label htmlFor="proposed_name">Agent Name</Label>
            <Input
              id="proposed_name"
              name="proposed_name"
              placeholder="New agent name"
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
                placeholder="Detailed description of what this agent does"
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
                placeholder="e.g., ai, automation, sales"
                value={formData.proposed_tags}
                onChange={handleInputChange}
                disabled={loading}
              />
            </div>
          </div>

          {/* YAML Version */}
          <div className="space-y-2">
            <Label htmlFor="proposed_yaml_version">YAML Version</Label>
            <Input
              id="proposed_yaml_version"
              name="proposed_yaml_version"
              placeholder="e.g., 1.1.0"
              value={formData.proposed_yaml_version}
              onChange={handleInputChange}
              required
              disabled={loading}
            />
          </div>

          {/* YAML File Upload */}
          <div className="space-y-2">
            <Label htmlFor="yaml-file">YAML Configuration File</Label>
            <div className="relative">
              <input
                id="yaml-file"
                type="file"
                accept=".yaml,.yml"
                onChange={handleFileChange}
                disabled={loading}
                className="hidden"
              />
              <label
                htmlFor="yaml-file"
                className="flex items-center justify-center gap-2 rounded-lg border-2 border-dashed border-gray-300 px-4 py-6 text-sm text-gray-600 hover:cursor-pointer hover:border-gray-400 hover:bg-gray-50"
              >
                <Upload className="h-4 w-4" />
                {yamlFile ? yamlFile.name : "Click to upload YAML file"}
              </label>
            </div>
            {yamlFile && (
              <p className="text-xs text-green-600">
                ✓ File selected: {yamlFile.name} ({(yamlFile.size / 1024).toFixed(2)} KB)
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
            <Button type="submit" disabled={loading || !yamlFile}>
              {loading && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              {loading ? "Submitting..." : "Submit Update Request"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
