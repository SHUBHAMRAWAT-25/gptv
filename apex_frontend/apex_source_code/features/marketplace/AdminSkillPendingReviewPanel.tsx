"use client";

import { useEffect, useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { NSELoader } from "@/components/NSELoader";
import { useToast } from "@/hooks/use-toast";
import { getJWTToken } from "@/lib/api/api-client";
import { Eye, Check, X, FileText, User, Calendar, Tag, EyeOff, Download } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { AlertCircle } from "lucide-react";
import { Textarea } from "@/components/ui/textarea";

interface SkillRequest {
  id: number;
  skill_name: string;
  description: string;
  category: string;
  tags: string[];
  markdown_filename: string;
  markdown_file_exists: boolean;
  submitted_by: string;
  submitted_by_username: string;
  submitted_at: string;
  status: string;
}

interface ReviewModalData {
  request: SkillRequest | null;
  isOpen: boolean;
  isDownloading: boolean;
  isApproving: boolean;
  isRejecting: boolean;
  reviewNotes: string;
  error: string | null;
}

export function AdminSkillPendingReviewPanel({
  loginId,
  sessionId,
}: {
  loginId: string;
  sessionId: string;
}) {
  const { toast } = useToast();
  const [requests, setRequests] = useState<SkillRequest[]>([]);
  const [allRequests, setAllRequests] = useState<SkillRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [sortField, setSortField] = useState<"submitted_at" | "skill_name" | "category" | "submitted_by_username">("submitted_at");
  const [sortDirection, setSortDirection] = useState<"asc" | "desc">("asc");
  const [reviewModal, setReviewModal] = useState<ReviewModalData>({
    request: null,
    isOpen: false,
    isDownloading: false,
    isApproving: false,
    isRejecting: false,
    reviewNotes: "",
    error: null,
  });

  useEffect(() => {
    if (!loginId) return;
    loadRequests();
  }, [loginId]);

  useEffect(() => {
    if (!loginId) return;
    loadRequests();
  }, [loginId, page, pageSize, sortField, sortDirection]);

  const loadRequests = async () => {
    setLoading(true);
    setError(null);
    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = {};
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const params = new URLSearchParams({
        loginId: loginId,
        sessionId: sessionId,
        page: page.toString(),
        page_size: pageSize.toString(),
        sort_field: sortField,
        sort_direction: sortDirection,
      });

      const res = await fetch(
        `/api/skills-marketplace/admin/requests?${params}`,
        {
          method: "GET",
          headers,
          credentials: "include",
        }
      );

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to load skill requests");
      }

      const data = await res.json();
      // Sort requests based on sortField and sortDirection
      const sortedRequests = [...(data.requests || [])].sort((a, b) => {
        const aValue = a[sortField as keyof SkillRequest];
        const bValue = b[sortField as keyof SkillRequest];

        if (sortField === "submitted_at") {
          return sortDirection === "asc"
            ? new Date(aValue as string).getTime() - new Date(bValue as string).getTime()
            : new Date(bValue as string).getTime() - new Date(aValue as string).getTime();
        } else {
          const aStr = String(aValue);
          const bStr = String(bValue);
          return sortDirection === "asc"
            ? aStr.localeCompare(bStr)
            : bStr.localeCompare(aStr);
        }
      });

      setAllRequests(sortedRequests);
      setRequests(sortedRequests.slice(0, pageSize));
    } catch (error) {
      console.error("Error loading skill requests:", error);
      setError(error instanceof Error ? error.message : "Failed to load skill requests");
      toast({
        variant: "destructive",
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to load skill requests",
      });
    } finally {
      setLoading(false);
    }
  };

  const handleDownloadMarkdown = async (requestId: number, filename: string) => {
    if (!reviewModal.request) return;

    setReviewModal((prev) => ({ ...prev, isDownloading: true, error: null }));

    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = {};
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const res = await fetch(
        `/api/skills-marketplace/admin/requests/${requestId}/markdown?loginId=${loginId}&sessionId=${sessionId}`,
        {
          method: "GET",
          headers,
          credentials: "include",
        }
      );

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to download markdown file");
      }

      // Create download link
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);

      toast({
        title: "Success",
        description: "Markdown file downloaded successfully",
      });
    } catch (error) {
      console.error("Error downloading markdown file:", error);
      setReviewModal((prev) => ({
        ...prev,
        error: error instanceof Error ? error.message : "Failed to download markdown file",
      }));
      toast({
        variant: "destructive",
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to download markdown file",
      });
    } finally {
      setReviewModal((prev) => ({ ...prev, isDownloading: false }));
    }
  };

  const handleApprove = async () => {
    if (!reviewModal.request || !reviewModal.reviewNotes.trim()) {
      setReviewModal((prev) => ({
        ...prev,
        error: "Please provide review notes before approving",
      }));
      return;
    }

    setReviewModal((prev) => ({ ...prev, isApproving: true, error: null }));

    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = {
        "Content-Type": "application/json",
      };
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const res = await fetch(
        `/api/skills-marketplace/admin/requests/${reviewModal.request.id}/approve`,
        {
          method: "POST",
          headers,
          body: JSON.stringify({
            loginId,
            sessionId,
            review_notes: reviewModal.reviewNotes,
          }),
          credentials: "include",
        }
      );

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to approve skill request");
      }

      toast({
        title: "Success",
        description: "Skill request approved successfully",
      });

      // Close modal and refresh list
      setReviewModal({
        request: null,
        isOpen: false,
        isDownloading: false,
        isApproving: false,
        isRejecting: false,
        reviewNotes: "",
        error: null,
      });
      await loadRequests();
    } catch (error) {
      console.error("Error approving skill request:", error);
      setReviewModal((prev) => ({
        ...prev,
        error: error instanceof Error ? error.message : "Failed to approve skill request",
      }));
      toast({
        variant: "destructive",
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to approve skill request",
      });
    } finally {
      setReviewModal((prev) => ({ ...prev, isApproving: false }));
    }
  };

  const handleReject = async () => {
    if (!reviewModal.request || !reviewModal.reviewNotes.trim()) {
      setReviewModal((prev) => ({
        ...prev,
        error: "Please provide review notes before rejecting",
      }));
      return;
    }

    setReviewModal((prev) => ({ ...prev, isRejecting: true, error: null }));

    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = {
        "Content-Type": "application/json",
      };
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const res = await fetch(
        `/api/skills-marketplace/admin/requests/${reviewModal.request.id}/reject`,
        {
          method: "POST",
          headers,
          body: JSON.stringify({
            loginId,
            sessionId,
            review_notes: reviewModal.reviewNotes,
          }),
          credentials: "include",
        }
      );

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to reject skill request");
      }

      toast({
        title: "Success",
        description: "Skill request rejected successfully",
      });

      // Close modal and refresh list
      setReviewModal({
        request: null,
        isOpen: false,
        isDownloading: false,
        isApproving: false,
        isRejecting: false,
        reviewNotes: "",
        error: null,
      });
      await loadRequests();
    } catch (error) {
      console.error("Error rejecting skill request:", error);
      setReviewModal((prev) => ({
        ...prev,
        error: error instanceof Error ? error.message : "Failed to reject skill request",
      }));
      toast({
        variant: "destructive",
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to reject skill request",
      });
    } finally {
      setReviewModal((prev) => ({ ...prev, isRejecting: false }));
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Pending Skill Requests</CardTitle>
          <CardDescription>
            Review and approve/reject new skill submissions from users
          </CardDescription>
        </CardHeader>
        <CardContent>
          {error && (
            <Alert variant="destructive" className="mb-4">
              <AlertCircle className="h-4 w-4" />
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          {loading ? (
            <div className="flex items-center justify-center py-8">
              <NSELoader label="Loading pending skill requests..." compact={true} />
            </div>
          ) : requests.length === 0 ? (
            <div className="rounded-lg border border-dashed py-8 text-center">
              <p className="text-muted-foreground">No pending skill requests found</p>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Skill Name</TableHead>
                      <TableHead>Submitted By</TableHead>
                      <TableHead>Category</TableHead>
                      <TableHead>Submitted At</TableHead>
                      <TableHead>Actions</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {requests.map((request) => (
                      <TableRow key={request.id}>
                        <TableCell className="font-medium">
                          {request.skill_name}
                        </TableCell>
                        <TableCell>{request.submitted_by_username}</TableCell>
                        <TableCell>{request.category}</TableCell>
                        <TableCell className="text-sm text-muted-foreground">
                          {new Date(request.submitted_at).toLocaleDateString()}
                        </TableCell>
                        <TableCell>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() =>
                              setReviewModal({
                                request,
                                isOpen: true,
                                isDownloading: false,
                                isApproving: false,
                                isRejecting: false,
                                reviewNotes: "",
                                error: null,
                              })
                            }
                          >
                            <Eye className="mr-1 h-4 w-4" />
                            Review
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>

              {/* Pagination Controls */}
              {allRequests.length > pageSize && (
                <div className="flex items-center justify-between px-2">
                  <div className="flex items-center space-x-6">
                    <div className="flex items-center space-x-2">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          if (page > 1) {
                            setPage(page - 1);
                            setRequests(
                              allRequests.slice((page - 2) * pageSize, (page - 1) * pageSize)
                            );
                          }
                        }}
                        disabled={page === 1}
                      >
                        Previous
                      </Button>
                      <span className="text-sm text-muted-foreground">
                        Page {page} of {Math.ceil(allRequests.length / pageSize)}
                      </span>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          if (page < Math.ceil(allRequests.length / pageSize)) {
                            setPage(page + 1);
                            setRequests(
                              allRequests.slice(page * pageSize, (page + 1) * pageSize)
                            );
                          }
                        }}
                        disabled={page === Math.ceil(allRequests.length / pageSize)}
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Review Modal */}
      {reviewModal.isOpen && reviewModal.request && (
        <div className="fixed inset-0 bg-black/50 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-lg max-w-2xl w-full max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold">Review Skill Request</h3>
                <button
                  onClick={() =>
                    setReviewModal({
                      request: null,
                      isOpen: false,
                      isDownloading: false,
                      isApproving: false,
                      isRejecting: false,
                      reviewNotes: "",
                      error: null,
                    })
                  }
                  className="text-muted-foreground hover:text-foreground"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              {reviewModal.error && (
                <Alert variant="destructive" className="mb-4">
                  <AlertCircle className="h-4 w-4" />
                  <AlertDescription>{reviewModal.error}</AlertDescription>
                </Alert>
              )}

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-foreground mb-1">Skill Name</label>
                  <p className="text-sm text-muted-foreground">{reviewModal.request.skill_name}</p>
                </div>

                <div>
                  <label className="block text-sm font-medium text-foreground mb-1">Description</label>
                  <p className="text-sm text-muted-foreground">{reviewModal.request.description}</p>
                </div>

                <div>
                  <label className="block text-sm font-medium text-foreground mb-1">Category</label>
                  <p className="text-sm text-muted-foreground">{reviewModal.request.category}</p>
                </div>

                <div>
                  <label className="block text-sm font-medium text-foreground mb-1">Tags</label>
                  <p className="text-sm text-muted-foreground">
                    {reviewModal.request.tags.length > 0
                      ? reviewModal.request.tags.join(", ")
                      : "None"}
                  </p>
                </div>

                <div>
                  <label className="block text-sm font-medium text-foreground mb-1">Submitted by</label>
                  <p className="text-sm text-muted-foreground">{reviewModal.request.submitted_by_username}</p>
                </div>

                <div>
                  <label className="block text-sm font-medium text-foreground mb-1">Submitted at</label>
                  <p className="text-sm text-muted-foreground">
                    {new Date(reviewModal.request.submitted_at).toLocaleString()}
                  </p>
                </div>

                <div>
                  <label className="block text-sm font-medium text-foreground mb-1">Markdown File</label>
                  <p className="text-sm text-muted-foreground">
                    {reviewModal.request.markdown_filename}
                  </p>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      handleDownloadMarkdown(
                        reviewModal.request.id,
                        reviewModal.request.markdown_filename
                      )
                    }
                    disabled={reviewModal.isDownloading}
                    className="mt-2"
                  >
                    {reviewModal.isDownloading ? (
                      <>
                        <span className="animating text-xs mr-2">⏳</span>
                        Downloading...
                      </>
                    ) : (
                      <>
                        <Download className="h-4 w-4 mr-2" />
                        Download User's MD File
                      </>
                    )}
                  </Button>
                </div>

                <div>
                  <label className="block text-sm font-medium text-foreground mb-1">Remark *</label>
                  
                  <Textarea
                    value={reviewModal.reviewNotes}
                    onChange={(e) =>
                      setReviewModal((prev) => ({
                        ...prev,
                        reviewNotes: e.target.value,
                      }))
                    }
                    placeholder="Please provide your reason for approval/rejection..."
                    rows={4}
                    className="min-h-[100px]"
                  />
                  <p className="text-xs text-red-500">* Required field</p>
                </div>

                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    onClick={() => setReviewModal({
                      request: null,
                      isOpen: false,
                      isDownloading: false,
                      isApproving: false,
                      isRejecting: false,
                      reviewNotes: "",
                      error: null,
                    })}
                  >
                    Cancel
                  </Button>
                  <Button
                    variant="destructive"
                    onClick={handleReject}
                    disabled={reviewModal.isRejecting || !reviewModal.reviewNotes.trim()}
                  >
                    {reviewModal.isRejecting ? (
                      <>
                        <span className="animating text-xs mr-2">⏳</span>
                        Rejecting...
                      </>
                    ) : (
                      <>
                        <X className="h-4 w-4 mr-2" />
                        Reject 
                      </>
                    )}
                  </Button>
                  <Button
                    onClick={handleApprove}
                    disabled={reviewModal.isApproving || !reviewModal.reviewNotes.trim()}
                  >
                    {reviewModal.isApproving ? (
                      <>
                        <span className="animating text-xs mr-2">⏳</span>
                        Approving...
                      </>
                    ) : (
                      <>
                        <Check className="h-4 w-4 mr-2" />
                        Approve Skill
                      </>
                    )}
                  </Button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}