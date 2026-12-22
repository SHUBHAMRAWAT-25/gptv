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
  Download,
} from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { getJWTToken } from "@/lib/api/api-client";

interface UpdateRequest {
  id: number;
  agent_id: number;
  agent_name: string;
  requested_by: string;
  status: "pending" | "approved" | "rejected";
  proposed_name: string;
  proposed_description: string;
  proposed_category: string;
  proposed_tags: string[];
  proposed_yaml_version: string;
  proposed_yaml_filename: string;
  proposed_yaml_content: string;
  requested_at: string;
  review_notes?: string;
}

interface AdminUpdateReviewPanelProps {
  loginId: string;
  sessionId?: string;
}

export function AdminUpdateReviewPanel({
  loginId,
  sessionId,
}: AdminUpdateReviewPanelProps) {
  console.log("[AdminUpdateReviewPanel] Component rendered with:", { loginId, sessionId });

  const [requests, setRequests] = useState<UpdateRequest[]>([]);
  const [allRequests, setAllRequests] = useState<UpdateRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"pending" | "updated">(
    "pending"
  );
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const [selectedRequest, setSelectedRequest] = useState<UpdateRequest | null>(
    null
  );
  const [reviewNotes, setReviewNotes] = useState("");
  const [processing, setProcessing] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [reviewSuccess, setReviewSuccess] = useState(false);

  // Fetch update requests
  useEffect(() => {
    console.log("[AdminUpdateReviewPanel] useEffect triggered:", { loginId, sessionId, activeTab });
    if (loginId && loginId.trim()) {
      fetchUpdateRequests(activeTab);
    } else {
      console.log("[AdminUpdateReviewPanel] Skipping fetch - loginId empty");
      setLoading(false);
    }
  }, [activeTab, loginId, sessionId]);

  // Also trigger when loginId becomes available
  useEffect(() => {
    if (loginId && loginId.trim() && requests.length === 0 && !loading) {
      console.log("[AdminUpdateReviewPanel] loginId became available, fetching...");
      fetchUpdateRequests(activeTab);
    }
  }, [loginId]);

  const fetchUpdateRequests = async (tab: string) => {
    console.log("[AdminUpdateReviewPanel] fetchUpdateRequests called with tab:", tab);
    
    // Skip if loginId not available
    if (!loginId || !loginId.trim()) {
      console.log("[AdminUpdateReviewPanel] Skipping fetch - loginId not valid:", loginId);
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);

    try {
      let status = tab === "pending" ? "pending" : null;
      
      // For "updated" tab, fetch both approved and rejected
      if (tab === "updated") {
        try {
          // Fetch approved requests
          const approvedParams = new URLSearchParams({
            loginId,
            ...(sessionId && { sessionId }),
            status: "approved",
          });
          const approvedRes = await fetch(
            `/api/agents-marketplace/admin/update-requests?${approvedParams}`
          );
          if (!approvedRes.ok) {
            const errorData = await approvedRes.json().catch(() => ({}));
            throw new Error(
              errorData.message || "Failed to fetch approved requests"
            );
          }
          const approvedData = await approvedRes.json();
          const approvedRequests = approvedData.requests || [];

          // Fetch rejected requests
          const rejectedParams = new URLSearchParams({
            loginId,
            ...(sessionId && { sessionId }),
            status: "rejected",
          });
          const rejectedRes = await fetch(
            `/api/agents-marketplace/admin/update-requests?${rejectedParams}`
          );
          if (!rejectedRes.ok) {
            const errorData = await rejectedRes.json().catch(() => ({}));
            throw new Error(
              errorData.message || "Failed to fetch rejected requests"
            );
          }
          const rejectedData = await rejectedRes.json();
          const rejectedRequests = rejectedData.requests || [];

          // Combine both
          const combinedRequests = [...approvedRequests, ...rejectedRequests];
          setAllRequests(combinedRequests);
          setRequests(combinedRequests.slice(0, pageSize));
          setLoading(false);
          return;
        } catch (err) {
          throw err;
        }
      }

      const params = new URLSearchParams({
        loginId,
        ...(sessionId && { sessionId }),
        ...(status && { status }),
      });

      console.log("[AdminUpdateReviewPanel] Fetching with params:", params.toString());
      
      const response = await fetch(
        `/api/agents-marketplace/admin/update-requests?${params}`
      );

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        console.error("[AdminUpdateReviewPanel] Response error:", errorData);
        throw new Error(
          errorData.message || "Failed to fetch update requests"
        );
      }

      const data = await response.json();
      console.log("[AdminUpdateReviewPanel] Received data:", data);
      // Sort requests by requested_at in ascending order (earliest to latest)
      const sortedRequests = (data.requests || []).sort((a, b) => {
        return new Date(a.requested_at).getTime() - new Date(b.requested_at).getTime();
      });
      setAllRequests(sortedRequests);
      setRequests(sortedRequests.slice(0, pageSize));
    } catch (err) {
      const errorMessage =
        err instanceof Error ? err.message : "An error occurred";
      console.error("[AdminUpdateReviewPanel] Fetch error:", errorMessage);
      setError(errorMessage);
    } finally {
      setLoading(false);
    }
  };

  const handleApprove = async () => {
    if (!selectedRequest) return;

    setProcessing(true);
    setReviewError(null);

    try {
      const body = {
        review_notes: reviewNotes,
      };

      const params = new URLSearchParams({
        loginId,
        ...(sessionId && { sessionId }),
        action: "approve",
      });

      const response = await fetch(
        `/api/agents-marketplace/admin/update-requests/${selectedRequest.id}?${params}`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify(body),
        }
      );

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to approve request");
      }

      setReviewSuccess(true);

      // Refresh list after 1.5 seconds
      setTimeout(() => {
        setSelectedRequest(null);
        setReviewNotes("");
        setReviewSuccess(false);
        fetchUpdateRequests(activeTab);
      }, 1500);
    } catch (err) {
      const errorMessage =
        err instanceof Error ? err.message : "An error occurred";
      setReviewError(errorMessage);
      console.error("Approval error:", err);
    } finally {
      setProcessing(false);
    }
  };

  const handleReject = async () => {
    if (!selectedRequest) return;

    setProcessing(true);
    setReviewError(null);

    try {
      const body = {
        review_notes: reviewNotes,
      };

      const params = new URLSearchParams({
        loginId,
        ...(sessionId && { sessionId }),
        action: "reject",
      });

      const response = await fetch(
        `/api/agents-marketplace/admin/update-requests/${selectedRequest.id}?${params}`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify(body),
        }
      );

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to reject request");
      }

      setReviewSuccess(true);

      // Refresh list after 1.5 seconds
      setTimeout(() => {
        setSelectedRequest(null);
        setReviewNotes("");
        setReviewSuccess(false);
        fetchUpdateRequests(activeTab);
      }, 1500);
    } catch (err) {
      const errorMessage =
        err instanceof Error ? err.message : "An error occurred";
      setReviewError(errorMessage);
      console.error("Rejection error:", err);
    } finally {
      setProcessing(false);
    }
  };

  const closeDialog = () => {
    if (!processing) {
      setSelectedRequest(null);
      setReviewNotes("");
      setReviewError(null);
      setReviewSuccess(false);
    }
  };

  const handleDownloadYaml = async (requestId: number, filename: string) => {
    console.log("Downloading YAML for update request:", requestId);
    if (!requestId) {
      console.error("Download failed: No request ID provided");
      return;
    }

    try {
      const headers: HeadersInit = {};
      const jwtToken = await getJWTToken();
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const params = new URLSearchParams({
        loginId,
        ...(sessionId && { sessionId }),
      });

      const response = await fetch(
        `/api/agents-marketplace/admin/update-requests/${requestId}/yaml?${params.toString()}`,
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

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Agent Update Requests</CardTitle>
          <CardDescription>
            Review and approve/reject agent update requests from users
          </CardDescription>
        </CardHeader>
        <CardContent>
          {error && (
            <Alert variant="destructive" className="mb-4">
              <AlertCircle className="h-4 w-4" />
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          <Tabs
            value={activeTab}
            onValueChange={(value) =>
              setActiveTab(value as "pending" | "updated")
            }
          >
            <TabsList className="mb-4">
              <TabsTrigger value="pending">
                Pending
              </TabsTrigger>
              <TabsTrigger value="updated">
                Updated 
              </TabsTrigger>
            </TabsList>

            <TabsContent value={activeTab}>
              {loading ? (
                <div className="flex items-center justify-center py-8">
                  <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
                </div>
              ) : requests.length === 0 ? (
                <div className="rounded-lg border border-dashed py-8 text-center">
                  <p className="text-gray-500">
                    No {activeTab === "pending" ? "pending" : "updated"} update requests
                  </p>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="overflow-x-auto">
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead>Agent</TableHead>
                          <TableHead>Requested By</TableHead>
                          <TableHead>New Name</TableHead>
                          <TableHead>Category</TableHead>
                          <TableHead>Version</TableHead>
                          <TableHead>Requested At</TableHead>
                          {activeTab === "updated" && <TableHead>Status</TableHead>}
                          <TableHead>Actions</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {requests.map((req) => (
                          <TableRow key={req.id}>
                            <TableCell className="font-medium">
                              {req.agent_name}
                            </TableCell>
                            <TableCell>{req.requested_by}</TableCell>
                            <TableCell>{req.proposed_name}</TableCell>
                            <TableCell>{req.proposed_category}</TableCell>
                            <TableCell>
                              <Badge variant="outline">
                                {req.proposed_yaml_version}
                              </Badge>
                            </TableCell>
                            <TableCell className="text-sm text-gray-500">
                              {new Date(req.requested_at).toLocaleDateString()}
                            </TableCell>
                            {activeTab === "updated" && (
                              <TableCell>
                                <Badge
                                  variant={
                                    req.status === "approved" ? "default" : "secondary"
                                  }
                                >
                                  {req.status === "approved" ? "✓ Approved" : "✗ Rejected"}
                                </Badge>
                              </TableCell>
                            )}
                            <TableCell>
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => {
                                  setSelectedRequest(req);
                                  setReviewNotes(req.review_notes || "");
                                }}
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
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>

      {/* Review Dialog */}
      <Dialog open={!!selectedRequest} onOpenChange={closeDialog}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>Review Update Request</DialogTitle>
            <DialogDescription>
              Review the proposed changes for the agent update
            </DialogDescription>
          </DialogHeader>

          {selectedRequest && (
            <div className="space-y-4">
              {/* Current vs Proposed */}
              <div className="grid grid-cols-2 gap-4">
                <Card className="bg-blue-50">
                  <CardHeader className="pb-3">
                    <CardTitle className="text-base">Current Agent</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2 text-sm">
                    <div>
                      <span className="font-semibold">Name: </span>
                      {selectedRequest.agent_name}
                    </div>
                    <div>
                      <span className="font-semibold">Category: </span>
                      (current)
                    </div>
                  </CardContent>
                </Card>

                <Card className="bg-green-50">
                  <CardHeader className="pb-3">
                    <CardTitle className="text-base">Proposed Changes</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2 text-sm">
                    <div>
                      <span className="font-semibold">New Name: </span>
                      {selectedRequest.proposed_name}
                    </div>
                    <div>
                      <span className="font-semibold">New Category: </span>
                      {selectedRequest.proposed_category}
                    </div>
                    <div>
                      <span className="font-semibold">New Version: </span>
                      <Badge className="ml-2">
                        {selectedRequest.proposed_yaml_version}
                      </Badge>
                    </div>
                  </CardContent>
                </Card>
              </div>

              {/* Description */}
              <div className="space-y-2">
                <Label>Proposed Description</Label>
                <div className="rounded-lg border bg-gray-50 p-3 text-sm">
                  {selectedRequest.proposed_description}
                </div>
              </div>

              {/* Tags */}
              <div className="space-y-2">
                <Label>Proposed Tags</Label>
                <div className="flex flex-wrap gap-2">
                  {selectedRequest.proposed_tags.map((tag) => (
                    <Badge key={tag} variant="secondary">
                      {tag}
                    </Badge>
                  ))}
                </div>
              </div>

              {/* File Info */}
              <div className="flex flex-col gap-3 rounded-lg border border-dashed p-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-2 text-sm text-gray-600">
                  <Download className="h-4 w-4 text-gray-400" />
                  <span>{selectedRequest.proposed_yaml_filename}</span>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    console.log("Update download button clicked for request:", selectedRequest.id);
                    handleDownloadYaml(selectedRequest.id, selectedRequest.proposed_yaml_filename);
                  }}
                  className="bg-white hover:bg-primary/5 text-primary border-border"
                >
                  <Download className="mr-2 h-4 w-4" />
                  Download YAML
                </Button>
              </div>

              {/* Requested By */}
              <div className="space-y-1 rounded-lg bg-gray-50 p-3">
                <p className="text-sm text-gray-600">
                  Requested by: <span className="font-medium">{selectedRequest.requested_by}</span>
                </p>
                <p className="text-xs text-gray-500">
                  {new Date(selectedRequest.requested_at).toLocaleString()}
                </p>
              </div>

              {/* Review Notes */}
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
                    Update request processed successfully!
                  </AlertDescription>
                </Alert>
              )}

              {selectedRequest.status === "pending" && (
                <div className="space-y-2">
                  <Label htmlFor="review-notes">Review Notes (Optional)</Label>
                  <Textarea
                    id="review-notes"
                    placeholder="Add notes for the requester..."
                    value={reviewNotes}
                    onChange={(e) => setReviewNotes(e.target.value)}
                    disabled={processing}
                    rows={3}
                  />
                </div>
              )}

              {selectedRequest.status !== "pending" && (
                <div className="rounded-lg bg-gray-50 p-3">
                  <p className="text-sm">
                    <span className="font-semibold">Status: </span>
                    <Badge
                      className="ml-2"
                      variant={
                        selectedRequest.status === "approved"
                          ? "default"
                          : "secondary"
                      }
                    >
                      {selectedRequest.status.toUpperCase()}
                    </Badge>
                  </p>
                  {selectedRequest.review_notes && (
                    <p className="mt-2 text-sm text-gray-700">
                      <span className="font-semibold">Notes: </span>
                      {selectedRequest.review_notes}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          <DialogFooter>
            <Button variant="outline" onClick={closeDialog} disabled={processing}>
              Close
            </Button>
            {selectedRequest?.status === "pending" && (
              <>
                <Button
                  variant="destructive"
                  onClick={handleReject}
                  disabled={processing}
                >
                  {processing && (
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  )}
                  <XCircle className="mr-2 h-4 w-4" />
                  Reject
                </Button>
                <Button onClick={handleApprove} disabled={processing}>
                  {processing && (
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  )}
                  <CheckCircle2 className="mr-2 h-4 w-4" />
                  Approve & Apply
                </Button>
              </>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
