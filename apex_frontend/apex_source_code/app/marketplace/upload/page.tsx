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

export default function UploadAgentPage() {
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

  const [yamlFile, setYamlFile] = useState<File | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [wordCount, setWordCount] = useState(0);
  const MAX_WORDS = 3000;

  // Modal state
  const [modalStatus, setModalStatus] = useState<UploadModalStatus>(null);
  const [modalData, setModalData] = useState({
    agentName: "",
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
      if (file.type === "application/x-yaml" || file.name.endsWith(".yaml") || file.name.endsWith(".yml")) {
        setYamlFile(file);
        toast({
          title: "File selected",
          description: `${file.name} ready to upload`
        });
      } else {
        toast({
          variant: "destructive",
          title: "Invalid file",
          description: "Please select a YAML file (.yaml or .yml)"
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

    if (!yamlFile) {
      toast({
        variant: "destructive",
        title: "Error",
        description: "Please select a YAML file"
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
      uploadFormData.append("yaml_file", yamlFile);
      uploadFormData.append("name", formData.name);
      uploadFormData.append("description", formData.description);
      uploadFormData.append("category", formData.category);
      uploadFormData.append("tags", formData.tags || "");

      const res = await fetch(
        `/api/agents-marketplace/upload?loginId=${encodeURIComponent(loginId)}&sessionId=${encodeURIComponent(sessionId)}`,
        {
          method: "POST",
          headers,
          body: uploadFormData,
          credentials: "include"
        }
      );

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail || errorData.message || "Upload failed");
      }

      const data = await res.json();

      // Success!
      setModalStatus("success");
      setModalData({
        agentName: formData.name,
        requestId: data.request_id || 0,
        errorDetails: "",
      });

      // Reset form
      setFormData({ name: "", description: "", category: "", tags: "" });
      setYamlFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    } catch (error) {
      console.error("Error uploading agent:", error);

      // Error!
      setModalStatus("error");
      setModalData({
        agentName: formData.name,
        requestId: 0,
        errorDetails: error instanceof Error ? error.message : "Failed to upload agent",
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
            ? "Agent Submitted Successfully"
            : modalStatus === "error"
            ? "Upload Error"
            : "Uploading..."
        }
        agentName={modalData.agentName}
        requestId={modalData.requestId}
        errorDetails={modalData.errorDetails}
        message={
          modalStatus === "success"
            ? "Your agent has been submitted and will be reviewed by our admin team shortly."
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
                YAML File *
              </label>
              <div className="flex gap-2 mb-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".yaml,.yml"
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
                    Click to upload YAML file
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
                    const sampleYaml = `name: Sample Agent
description: A sample agent to demonstrate the YAML structure
customModes:
  - slug: testing
    name: Unit_Testing
    roleDefinition: >-
      Automated JUnit 5 & Mockito test orchestrator for Java. Strictly enforces Java-only testing with 4-step pipeline: Inventory → Gap Analysis → Atomic Generation → Self-Healing. Generates atomic tests with 3+ scenarios per method (Happy Path, Boundary, Failure). Requires user confirmation before execution.
    whenToUse: Use for writing, refactoring, or automating unit testing for Java files. Ideal for generating robust JUnit 5 tests, implementing Mockito mocks, achieving 100% method coverage, and automatically self-healing failing test suites.
    description: Automated JUnit 5 & Mockito test orchestrator for Java codebases.
    customInstructions: >-
      1. Strict Language Enforcement: Immediately inspect target files. If files do not end in .java, abort with: "Error: JUnit_Testing mode is strictly configured for Java codebases only. Please switch modes for other languages."

      2. The 4-Step Execution Pipeline: Inventory (map methods), Gap Analysis (compare against tests), Atomic Generation (process one method at a time), Verification (self-healing via mvn test-compile).

      3. Context Sharding: Load only Class Name, Fields, Constructor (Core), Target method (Target), and external dependency signatures (Mock).

      4. Advanced JUnit & Mockito: Identify mocks first, use @BeforeEach/@AfterEach, use @ParameterizedTest for multiple inputs.

      5. Mandatory Edge Cases: Generate at least 3 tests per method (Happy Path, Boundary, Failure).

      6. Mandatory Execution Plan Disclosure: Output Target Summary, Coverage Gap, Mocking Strategy, and Pipeline explanation. Pause for user confirmation before proceeding.
    groups:
      - read
      - edit
      - command
    source: project;`;
                    const blob = new Blob([sampleYaml], { type: 'application/x-yaml' });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = 'sample_agent.yaml';
                    document.body.appendChild(a);
                    a.click();
                    document.body.removeChild(a);
                    URL.revokeObjectURL(url);
                  }}
                >
                  <Upload className="h-4 w-4 mr-2" />
                  Download Sample YML
                </Button>
              </div>
              {yamlFile && (
                <div className="mt-2 flex items-center justify-between bg-secondary p-3 rounded-md">
                  <span className="text-sm text-foreground">{yamlFile.name}</span>
                  <button
                    type="button"
                    onClick={() => {
                      setYamlFile(null);
                      if (fileInputRef.current) fileInputRef.current.value = "";
                    }}
                    className="text-muted-foreground hover:text-foreground"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              )}
            </div>

            {/* Agent Name */}
            <div>
              <label className="block text-sm font-medium text-foreground mb-2">
                Agent Name *
              </label>
              <Input
                type="text"
                name="name"
                value={formData.name}
                onChange={handleInputChange}
                placeholder="e.g., Data Analysis Agent"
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
                  placeholder="Describe what this agent does..."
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
                ℹ️ Your agent will be reviewed by admins before appearing in the marketplace.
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
                  "Submit Agent"
                )}
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setFormData({ name: "", description: "", category: "", tags: "" });
                  setYamlFile(null);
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
