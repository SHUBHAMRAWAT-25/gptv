"use client";

import { useEffect, useState, useRef } from "react";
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  XCircle,
  Eye,
  Download
} from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { getJWTToken } from "@/lib/api/api-client";

interface PendingRequest {
  id: number;
  agent_name: string;
  description: string;
  category: string;
  tags?: string[];
  yaml_version?: string;
  yaml_filename?: string;
  yaml_content?: string;
  submitted_by_username: string;
  submitted_at: string;
  status: string;
}

interface AdminPendingReviewPanelProps {
  loginId: string;
  sessionId?: string;
}

export function AdminPendingReviewPanel({
  loginId,
  sessionId,
}: AdminPendingReviewPanelProps) {
  const [requests, setRequests] = useState<PendingRequest[]>([]);
  const [allRequests, setAllRequests] = useState<PendingRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const [selectedRequest, setSelectedRequest] = useState<PendingRequest | null>(null);
  const [remark, setRemark] = useState("");
  const [processing, setProcessing] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [reviewSuccess, setReviewSuccess] = useState(false);

  useEffect(() => {
    console.log("[AdminPendingReviewPanel] useEffect triggered:", { loginId, sessionId });
    if (loginId && loginId.trim()) {
      fetchPendingRequests();
    } else {
      console.log("[AdminPendingReviewPanel] Skipping fetch - loginId is empty");
      setLoading(false);
    }
  }, [loginId, sessionId]);

  const fetchPendingRequests = async () => {
    if (!loginId || !loginId.trim()) {
      console.log("[fetchPendingRequests] Skipping - loginId is empty");
      return;
    }

    console.log("[fetchPendingRequests] Fetching pending requests...", { loginId, sessionId });
    
    setLoading(true);
    setError(null);

    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = {};
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const params = new URLSearchParams({
        login_id: loginId,
        ...(sessionId && { session_id: sessionId }),
      });

      const url = `/api/agents-marketplace/admin/requests?${params}`;
      console.log("[fetchPendingRequests] Fetching URL:", url);

      const response = await fetch(url, { headers });

      console.log("[fetchPendingRequests] Response status:", response.status, response.statusText);

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        console.error("[fetchPendingRequests] Error response:", errorData);
        
        // Provide more helpful error messages for common cases
        let errorMessage = errorData.message || "Failed to fetch pending requests";
        if (response.status === 403) {
          errorMessage = "Access denied. You must be an admin to view pending requests.";
        } else if (response.status === 401) {
          errorMessage = "Unauthorized. Please log in again.";
        } else if (response.status === 400) {
          errorMessage = `Bad request: ${errorMessage}`;
        }
        
        throw new Error(errorMessage);
      }

      const data = await response.json();
      console.log("[fetchPendingRequests] Received data:", data);
      // Sort requests by submitted_at in ascending order (earliest to latest)
      const sortedRequests = (data.requests || []).sort((a, b) => {
        return new Date(a.submitted_at).getTime() - new Date(b.submitted_at).getTime();
      });
      setAllRequests(sortedRequests);
      setRequests(sortedRequests.slice(0, pageSize));
    } catch (err) {
      console.error("[fetchPendingRequests] Error:", err);
      setError(err instanceof Error ? err.message : "An error occurred");
    } finally {
      setLoading(false);
    }
  };

  const handleDownloadYaml = async (requestId: number, filename: string) => {
    console.log("Downloading YAML for request:", requestId);
    if (!requestId) {
      console.error("Download failed: No request ID provided");
      return;
    }

    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = {};
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const params = new URLSearchParams({
        login_id: loginId,
        ...(sessionId && { session_id: sessionId }),
      });

      const response = await fetch(
        `/api/agents-marketplace/admin/requests/${requestId}/yaml?${params.toString()}`,
        { headers }
      );

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        console.error("Download failed:", errorData);
        throw new Error(errorData.message || "Failed to download YAML file");
      }

      // Get the filename from content-disposition header or use the provided filename
      const disposition = response.headers.get("content-disposition") || "";
      const match = disposition.match(/filename="?([^";]+)"?/i);
      const downloadFilename = match?.[1] ?? filename;

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.style.display = "none";
      a.href = url;
      a.download = downloadFilename;
      document.body.appendChild(a);
      a.click();

      // Give browser a moment to start download before revoking
      setTimeout(() => {
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      }, 100);
    } catch (error) {
      console.error("Error downloading YAML:", error);
      alert(`Failed to download YAML: ${error instanceof Error ? error.message : 'Unknown error'}`);
    }
  };

  const handleApprove = async () => {
    if (!selectedRequest) return;
    if (!remark.trim()) {
      setReviewError("Remark is required. Please provide a reason for approval.");
      return;
    }
    setProcessing(true);
    setReviewError(null);

    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = { "Content-Type": "application/json" };
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const body: any = {
        login_id: loginId,
        ...(sessionId && { session_id: sessionId }),
        status: "approved",
        review_notes: remark
      };

      const response = await fetch(
        `/api/agents-marketplace/admin/requests/${selectedRequest.id}/approve`,
        {
          method: "POST",
          headers,
          body: JSON.stringify(body),
        }
      );

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to approve request");
      }

      setReviewSuccess(true);
      setTimeout(() => {
        closeDialog();
        fetchPendingRequests();
      }, 1500);
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : "Failed to approve");
    } finally {
      setProcessing(false);
    }
  };

  const handleReject = async () => {
    if (!selectedRequest) return;
    if (!remark.trim()) {
      setReviewError("Remark is required. Please provide a reason for rejection.");
      return;
    }
    setProcessing(true);
    setReviewError(null);

    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = { "Content-Type": "application/json" };
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const body = {
        login_id: loginId,
        ...(sessionId && { session_id: sessionId }),
        status: "rejected",
        review_notes: remark
      };

      const response = await fetch(
        `/api/agents-marketplace/admin/requests/${selectedRequest.id}/reject`,
        {
          method: "POST",
          headers,
          body: JSON.stringify(body),
        }
      );

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to reject request");
      }

      setReviewSuccess(true);
      setTimeout(() => {
        closeDialog();
        fetchPendingRequests();
      }, 1500);
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : "Failed to reject");
    } finally {
      setProcessing(false);
    }
  };

  const closeDialog = () => {
    if (!processing) {
      setSelectedRequest(null);
      setRemark("");
      setReviewError(null);
      setReviewSuccess(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Pending Request Queue</CardTitle>
          <CardDescription>
            Review and approve/reject new agent submissions from users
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
              <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
            </div>
          ) : requests.length === 0 ? (
            <div className="rounded-lg border border-dashed py-8 text-center">
              <p className="text-gray-500">No pending requests</p>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Agent</TableHead>
                      <TableHead>Submitted By</TableHead>
                      <TableHead>Category</TableHead>
                      <TableHead>Version</TableHead>
                      <TableHead>Submitted At</TableHead>
                      <TableHead>Actions</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {requests.map((req) => (
                      <TableRow key={req.id}>
                        <TableCell className="font-medium">
                          {req.agent_name}
                        </TableCell>
                        <TableCell>{req.submitted_by_username}</TableCell>
                        <TableCell>{req.category}</TableCell>
                        <TableCell>
                          <Badge variant="outline">
                            v{req.yaml_version || "1.0.0"}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-sm text-gray-500">
                          {new Date(req.submitted_at).toLocaleDateString()}
                        </TableCell>
                        <TableCell>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setSelectedRequest(req)}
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
                      <span className="text-sm text-gray-600">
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

      <Dialog open={!!selectedRequest} onOpenChange={closeDialog}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Review New Agent Request</DialogTitle>
            <DialogDescription>
              Review the details and properties of this new agent submission
            </DialogDescription>
          </DialogHeader>

          {selectedRequest && (
            <div className="space-y-6">
              {/* Key Information Section */}
              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-1">
                  <Label className="text-xs text-muted-foreground">Agent ID</Label>
                  <p className="font-medium text-sm bg-secondary/50 p-2 rounded">{selectedRequest.id}</p>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs text-muted-foreground">Status</Label>
                  <Badge variant="outline" className="capitalize">
                    {selectedRequest.status}
                  </Badge>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-1">
                  <Label className="text-xs text-muted-foreground">Name</Label>
                  <p className="font-medium">{selectedRequest.agent_name}</p>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs text-muted-foreground">Category</Label>
                  <p className="font-medium">{selectedRequest.category}</p>
                </div>
              </div>

              <div className="space-y-1">
                <Label className="text-xs text-muted-foreground">Description</Label>
                <p className="text-sm rounded-md bg-secondary/50 p-3">
                  {selectedRequest.description}
                </p>
              </div>

              <div className="space-y-1">
                <Label className="text-xs text-muted-foreground">Tags</Label>
                <div className="flex flex-wrap gap-2 mt-1">
                  {selectedRequest.tags && selectedRequest.tags.length > 0 ? (
                    selectedRequest.tags.map((tag) => (
                      <Badge key={tag} variant="secondary">{tag}</Badge>
                    ))
                  ) : <span className="text-sm text-gray-500">No tags provided</span>}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-1">
                  <Label className="text-xs text-muted-foreground">Submitted At</Label>
                  <p className="text-sm text-gray-600">
                    {new Date(selectedRequest.submitted_at).toLocaleString()}
                  </p>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs text-muted-foreground">Submitted By</Label>
                  <p className="text-sm text-gray-600">{selectedRequest.submitted_by_username}</p>
                </div>
              </div>

              <div className="space-y-1">
                <Label className="text-xs text-muted-foreground">Session Verification</Label>
                <div className="text-sm text-gray-600 p-2 bg-secondary/50 rounded">
                  <p>Login ID: <span className="font-mono">{loginId}</span></p>
                  <p>Session ID: <span className="font-mono">{sessionId || 'Not provided'}</span></p>
                </div>
              </div>

              <div className="flex flex-col gap-3 rounded-lg border border-dashed p-3 sm:flex-row sm:items-center sm:justify-between bg-primary/5">
                <div className="flex items-center gap-2 text-sm">
                  <Download className="h-4 w-4 text-primary" />
                  <span className="font-medium">{selectedRequest.yaml_filename || "agent.yaml"}</span>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    console.log("Download button clicked for request:", selectedRequest.id);
                    handleDownloadYaml(selectedRequest.id, selectedRequest.yaml_filename || "agent.yaml");
                  }}
                  className="bg-white hover:bg-primary/5 text-primary border-border"
                >
                  <Download className="mr-2 h-4 w-4" />
                  Download User's YAML
                </Button>
              </div>



              <div className="space-y-2">
                <Label htmlFor="remark">Remark *</Label>
                <Textarea
                  id="remark"
                  placeholder="Please provide your reason for approval/rejection..."
                  value={remark}
                  onChange={(e) => setRemark(e.target.value)}
                  disabled={processing}
                  rows={4}
                  className="min-h-[100px]"
                />
                <p className="text-xs text-red-500">* Required field</p>
              </div>

              {reviewError && (
                <Alert variant="destructive">
                  <AlertCircle className="h-4 w-4" />
                  <AlertDescription>{reviewError}</AlertDescription>
                </Alert>
              )}

              {reviewSuccess && (
                <Alert className="border-green-200 bg-green-50">
                  <CheckCircle2 className="h-4 w-4 text-green-600" />
                  <AlertDescription className="text-green-800">
                    Request processed successfully!
                  </AlertDescription>
                </Alert>
              )}
            </div>
          )}

          <DialogFooter className="mt-2">
            <Button variant="outline" onClick={closeDialog} disabled={processing}>
              Cancel
            </Button>
            {selectedRequest?.status === "pending" && (
              <>
                <Button
                  variant="destructive"
                  onClick={handleReject}
                  disabled={processing}
                >
                  {processing && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                  Reject
                </Button>
                <Button onClick={handleApprove} disabled={processing}>
                  {processing && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                  Approve Agent
                </Button>
              </>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
