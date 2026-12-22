"use client";

import { useState, useRef } from "react";
import { FileText, UploadCloud, X, CheckCircle2, AlertCircle, File, Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle, CardDescription, CardContent, CardFooter } from "@/components/ui/card";
import { useToast } from "@/hooks/use-toast";
import { getLoginId, getLoginIdSync, getSessionId } from "@/lib/api/api-client-helpers";
import { getAssistantModeHint } from "@/lib/config";
import { ChatInput } from "@/features/chat/ChatInput";
import { ChatArea, Message } from "@/features/chat/ChatArea";
import { getContentTypeFromFile } from "@/lib/api/api-client";
import { PdfGeneratorButton } from "@/features/pdf/PdfGeneratorButton";
import { useTemporaryChat } from "@/context/TemporaryChatContext";

interface FileWithPreview extends File {
  preview?: string;
  url?: string;
  id?: string;
  content_type?: string;
}

export default function PdfSummaryPage() {
  const { toast } = useToast();
  const { isTemporaryChatEnabled } = useTemporaryChat();
  const [messages, setMessages] = useState<Message[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [uploadedFiles, setUploadedFiles] = useState<FileWithPreview[]>([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [summary, setSummary] = useState<string>("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [selectedMode, setSelectedMode] = useState<string | null>("pdf summary");
  const [suggestedPrompt, setSuggestedPrompt] = useState<string>("");

  const samplePrompts = [
    "Summarize this PDF document with key points and action items",
    "Extract executive summary from this PDF",
    "Analyze this PDF and provide a concise summary",
    "Identify risks and opportunities in this document",
  ];

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0) return;

    const validFiles: FileWithPreview[] = [];
    const invalidFiles: File[] = [];

    for (let i = 0; i < files.length; i++) {
      const file = files[i];

      if (file.size > 524288000) {
        invalidFiles.push(file);
        continue;
      }

      const allowedTypes = ['application/pdf', 'application/msword', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                           'application/vnd.ms-powerpoint', 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
                           'text/plain', 'application/vnd.ms-excel', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'];
      if (!allowedTypes.includes(file.type) && !file.name.match(/\.(pdf|docx?|pptx?|txt|csv|xlsx?)$/i)) {
        invalidFiles.push(file);
        continue;
      }

      validFiles.push(file);
    }

    if (invalidFiles.length > 0) {
      toast({
        title: "Invalid files",
        description: `${invalidFiles.length} file(s) were not accepted. Only PDF, Word, PowerPoint, Excel, and text files are supported (max 500MB each).`,
        variant: "destructive",
      });
    }

    if (validFiles.length > 0) {
      setUploadedFiles(prev => [...prev, ...validFiles]);
    }

    if (e.target) {
      e.target.value = '';
    }
  };

  const removeFile = (index: number) => {
    setUploadedFiles(prev => prev.filter((_, i) => i !== index));
  };

  const triggerFileInput = () => {
    fileInputRef.current?.click();
  };

  const generateSummary = async () => {
    if (uploadedFiles.length === 0) {
      toast({
        title: "No files uploaded",
        description: "Please upload at least one file to generate a summary.",
        variant: "destructive",
      });
      return;
    }

    setIsGenerating(true);
    setSummary("");

    try {
      const uploadedFileData: Array<{ id: string; name: string; url: string; content_type: string }> = [];

      for (let i = 0; i < uploadedFiles.length; i++) {
        const file = uploadedFiles[i];
        const formData = new FormData();
        formData.append('file', file);
        const loginId = await getLoginId();
        formData.append('userId', loginId || '');
        formData.append('sessionId', getSessionId());

        const response = await fetch('/api/upload', {
          method: 'POST',
          headers: {},
          body: formData,
        });

        if (!response.ok) {
          const errorData = await response.json();
          throw new Error(errorData.message || 'Upload failed');
        }

        const result = await response.json();
        uploadedFileData.push({
          id: result.data.id,
          name: file.name,
          url: result.data.url,
          content_type: getContentTypeFromFile(file),
        });
      }

      const hint = getAssistantModeHint("pdf summary") || "pdf summary";

      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          messageText: `Please analyze the following documents and provide a comprehensive summary: ${uploadedFileData.map(f => f.name).join(', ')}`,
          conversationId: getSessionId(),
          context: uploadedFileData.map(f => f.id),
          hint: hint,
          loginId: getLoginIdSync(),
          sessionId: getSessionId(),
          files: uploadedFileData.map(f => ({
            filename: f.name,
            content_type: f.content_type,
          })),
          tool_id: 'chatbot',
          mode: 'chat',
          detailed: false,
          isTemporaryChat: isTemporaryChatEnabled,
        }),
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.message || 'Summary generation failed');
      }

      const reader = response.body?.getReader();
      const decoder = new TextDecoder();
      let result = '';

      if (reader) {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          result += decoder.decode(value, { stream: true });
        }
      }

      setSummary(result);
      setMessages([
        {
          id: String(Date.now()),
          role: "user",
          content: `Analyze these documents and provide a summary: ${uploadedFileData.map(f => f.name).join(', ')}`,
          attachmentFileIds: uploadedFileData.map(f => f.id),
          attachmentFileNames: uploadedFileData.map(f => f.name),
        },
        {
          id: String(Date.now() + 1),
          role: "assistant",
          content: result,
        }
      ]);

    } catch (error) {
      console.error('Error generating summary:', error);
      toast({
        title: "Error generating summary",
        description: "An unknown error occurred",
        variant: "destructive",
      });
    } finally {
      setIsGenerating(false);
    }
  };

  const handleSendMessage = async (content: string) => {
    if (uploadedFiles.length === 0) {
      toast({
        title: "No files uploaded",
        description: "Please upload files first to continue the conversation.",
        variant: "destructive",
      });
      return;
    }

    setIsLoading(true);

    try {
      const uploadedFileData: Array<{ id: string; name: string; url: string; content_type: string }> = [];

      for (let i = 0; i < uploadedFiles.length; i++) {
        const file = uploadedFiles[i];
        if (!file.id) {
          const formData = new FormData();
          formData.append('file', file);
          const loginId = await getLoginId();
          formData.append('userId', loginId || '');
          formData.append('sessionId', getSessionId());

          const response = await fetch('/api/upload', {
            method: 'POST',
            headers: {},
            body: formData,
          });

          if (!response.ok) {
            const errorData = await response.json();
            throw new Error(errorData.message || 'Upload failed');
          }

          const result = await response.json();
          uploadedFileData.push({
            id: result.data.id,
            name: file.name,
            url: result.data.url,
            content_type: getContentTypeFromFile(file),
          });
        } else {
          uploadedFileData.push({
            id: file.id,
            name: file.name,
            url: file.url || "",
            content_type: file.content_type || getContentTypeFromFile(file),
          });
        }
      }

      const hint = getAssistantModeHint("pdf summary") || "pdf summary";

      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          messageText: content,
          conversationId: getSessionId(),
          context: uploadedFileData.map(f => f.id),
          hint: hint,
          loginId: getLoginIdSync(),
          sessionId: getSessionId(),
          files: uploadedFileData.map(f => ({
            filename: f.name,
            content_type: f.content_type,
          })),
          tool_id: 'chatbot',
          mode: 'chat',
          detailed: false,
          isTemporaryChat: isTemporaryChatEnabled,
        }),
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.message || 'Chat request failed');
      }

      const reader = response.body?.getReader();
      const decoder = new TextDecoder();
      let result = '';

      if (reader) {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          result += decoder.decode(value, { stream: true });
        }
      }

      setMessages(prev => [...prev, {
        id: String(Date.now()),
        role: "user",
        content: content,
      }, {
        id: String(Date.now() + 1),
        role: "assistant",
        content: result,
      }]);

    } catch (error) {
      console.error('Error sending message:', error);
      toast({
        title: "Error sending message",
        description: "An unknown error occurred",
        variant: "destructive",
      });
    } finally {
      setIsLoading(false);
    }
  };

  const clearAll = () => {
    setUploadedFiles([]);
    setSummary("");
    setMessages([]);
  };

  return (
    <div className="flex flex-col min-h-screen bg-background">
      <div className="flex-1 container mx-auto px-4 py-8">
        <div className="mb-8">
          <h1 className="text-3xl font-bold text-foreground">PDF & Document Summary</h1>
          <p className="text-muted-foreground mt-2">
            Upload PDF, Word, PowerPoint, Excel, or text files to generate comprehensive summaries with key insights, risks, and action items.
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-1">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <FileText className="h-5 w-5" />
                  Upload Documents
                </CardTitle>
                <CardDescription>
                  Supported formats: PDF, DOCX, PPTX, XLSX, TXT (Max 500MB each)
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="space-y-4">
                  <div
                    onClick={triggerFileInput}
                    className="border-2 border-dashed border-primary/20 rounded-lg p-6 text-center cursor-pointer hover:border-primary/40 transition-colors"
                  >
                    <UploadCloud className="h-8 w-8 mx-auto mb-2 text-primary" />
                    <p className="font-medium text-foreground">Click to upload or drag and drop</p>
                    <p className="text-sm text-muted-foreground mt-1">PDF, DOCX, PPTX, XLSX, TXT</p>
                    <input
                      type="file"
                      ref={fileInputRef}
                      onChange={handleFileSelect}
                      accept=".pdf,.doc,.docx,.ppt,.pptx,.txt,.xls,.xlsx,.csv"
                      multiple
                      className="hidden"
                    />
                  </div>

                  {uploadedFiles.length > 0 && (
                    <div className="space-y-3">
                      <div className="flex justify-between items-center">
                        <h3 className="font-medium text-foreground">Uploaded Files</h3>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={clearAll}
                          className="text-destructive hover:text-destructive/80"
                        >
                          Clear All
                        </Button>
                      </div>

                      <div className="space-y-2">
                        {uploadedFiles.map((file, index) => (
                          <div
                            key={index}
                            className="flex items-center justify-between p-2 border rounded-lg bg-muted/50"
                          >
                            <div className="flex items-center gap-2">
                              <File className="h-4 w-4" />
                              <span className="text-sm font-medium truncate max-w-[150px]">
                                {file.name}
                              </span>
                            </div>
                            <span className="text-xs text-muted-foreground">
                              {(file.size / 1024 / 1024).toFixed(2)} MB
                            </span>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => removeFile(index)}
                              className="text-muted-foreground hover:text-destructive"
                            >
                              <X className="h-4 w-4" />
                            </Button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="pt-4">
                    <h3 className="font-medium text-foreground mb-2">Quick Actions</h3>
                    <div className="space-y-2">
                      {samplePrompts.map((prompt, index) => (
                        <Button
                          key={index}
                          variant="outline"
                          size="sm"
                          className="w-full justify-start"
                          onClick={() => setSuggestedPrompt(prompt)}
                        >
                          {prompt}
                        </Button>
                      ))}
                    </div>
                  </div>
                </div>
              </CardContent>
              <CardFooter>
                <Button
                  className="w-full bg-red-600 hover:bg-red-700 text-white"
                  onClick={generateSummary}
                  disabled={uploadedFiles.length === 0 || isGenerating}
                >
                  {isGenerating ? (
                    <>
                      <span className="animate-pulse">Generating Summary</span>
                    </>
                  ) : (
                    "Generate Summary"
                  )}
                </Button>
              </CardFooter>
            </Card>
          </div>

          <div className="lg:col-span-2">
            {summary ? (
              <div className="space-y-6">
                <Card>
                  <CardHeader>
                    <div className="flex items-center justify-between">
                      <CardTitle className="flex items-center gap-2">
                        <CheckCircle2 className="h-5 w-5 text-green-500" />
                        Summary Generated
                      </CardTitle>
                      <PdfGeneratorButton text={summary} filename="summary.pdf" />
                    </div>
                    <CardDescription>
                      Preview and download your generated summary as a PDF
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <div className="prose max-w-none">
                      <div dangerouslySetInnerHTML={{ __html: summary.replace(/\n/g, '<br>') }} />
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader>
                    <CardTitle>Continue the Conversation</CardTitle>
                    <CardDescription>
                      Ask follow-up questions about the document or request additional analysis
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <ChatArea
                      messages={messages}
                      isLoading={isLoading}
                      onFollowUpClick={handleSendMessage}
                    />
                    <ChatInput
                      onSendMessage={handleSendMessage}
                      disabled={isLoading || uploadedFiles.length === 0}
                      selectedMode={selectedMode}
                      onModeChange={setSelectedMode}
                      suggestedPrompt={suggestedPrompt}
                    />
                  </CardContent>
                </Card>
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center h-full min-h-[400px] text-center">
                <div className="mb-4">
                  <AlertCircle className="h-12 w-12 text-muted-foreground" />
                </div>
                <h3 className="text-xl font-medium text-foreground mb-2">No Summary Yet</h3>
                <p className="text-muted-foreground mb-6">
                  Upload documents and click "Generate Summary" to get started
                </p>
                <Button
                  onClick={triggerFileInput}
                  className="bg-primary hover:bg-primary/90 text-white"
                >
                  <UploadCloud className="h-4 w-4 mr-2" />
                  Upload Documents
                </Button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}