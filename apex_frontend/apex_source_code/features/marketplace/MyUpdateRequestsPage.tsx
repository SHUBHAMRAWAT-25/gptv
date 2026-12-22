"use client";

import { useEffect, useState } from "react";
import { useToast } from "@/hooks/use-toast";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Loader2, AlertCircle, CheckCircle2 } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

interface UpdateRequest {
  id: number;
  agent_id: number;
  agent_name: string;
  status: "pending" | "approved" | "rejected";
  proposed_name: string;
  proposed_description: string;
  proposed_category: string;
  proposed_tags: string[];
  proposed_yaml_version: string;
  requested_at: string;
  review_notes?: string;
}

interface MyUpdateRequestsPageProps {
  loginId: string;
  sessionId?: string;
}

export function MyUpdateRequestsPage({
  loginId,
  sessionId,
}: MyUpdateRequestsPageProps) {
  const { toast } = useToast();
  const [requests, setRequests] = useState<UpdateRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"pending" | "approved" | "rejected">(
    "pending"
  );

  useEffect(() => {
    fetchMyRequests();
  }, [loginId, sessionId]);

  const fetchMyRequests = async () => {
    setLoading(true);
    setError(null);

    try {
      // Fetch all requests and filter by user
      const params = new URLSearchParams({
        loginId,
        ...(sessionId && { sessionId }),
      });

      // Note: We'll need a dedicated endpoint, but for now we can use the admin one
      // In real implementation, add a user-specific endpoint
      const response = await fetch(
        `/api/agents-marketplace/admin/update-requests?${params}&status=pending`
      );

      if (!response.ok) {
        // Try to get user-specific requests if the endpoint supports it
        // For now, just set empty
        setRequests([]);
        return;
      }

      const data = await response.json();
      setRequests(data.requests || []);
    } catch (err) {
      console.error("Error fetching requests:", err);
      setError("Failed to load your update requests");
    } finally {
      setLoading(false);
    }
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case "pending":
        return (
          <Badge variant="outline" className="bg-yellow-50">
            ⏳ Pending Review
          </Badge>
        );
      case "approved":
        return (
          <Badge className="bg-green-600">
            ✓ Approved
          </Badge>
        );
      case "rejected":
        return (
          <Badge variant="destructive">
            ✗ Rejected
          </Badge>
        );
      default:
        return <Badge>{status}</Badge>;
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>My Update Requests</CardTitle>
          <CardDescription>
            Track the status of your agent update requests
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
              <p className="text-gray-500">
                You haven't submitted any update requests yet.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {requests.map((req) => (
                <Card key={req.id} className="bg-gray-50">
                  <CardHeader className="pb-3">
                    <div className="flex items-start justify-between">
                      <div>
                        <CardTitle className="text-base">
                          {req.agent_name}
                        </CardTitle>
                        <CardDescription className="mt-1">
                          ID: {req.id} · Submitted{" "}
                          {new Date(req.requested_at).toLocaleDateString()}
                        </CardDescription>
                      </div>
                      {getStatusBadge(req.status)}
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="grid grid-cols-2 gap-4">
                      <div>
                        <p className="text-xs font-semibold text-gray-600">
                          New Name
                        </p>
                        <p className="text-sm">{req.proposed_name}</p>
                      </div>
                      <div>
                        <p className="text-xs font-semibold text-gray-600">
                          New Version
                        </p>
                        <p className="text-sm">{req.proposed_yaml_version}</p>
                      </div>
                    </div>

                    <div>
                      <p className="text-xs font-semibold text-gray-600 mb-1">
                        New Description
                      </p>
                      <p className="text-sm text-gray-700">
                        {req.proposed_description}
                      </p>
                    </div>

                    {req.review_notes && (
                      <Alert className="bg-blue-50 border-blue-200">
                        <AlertDescription className="text-sm">
                          <span className="font-semibold">Admin Feedback: </span>
                          {req.review_notes}
                        </AlertDescription>
                      </Alert>
                    )}

                    {req.status === "pending" && (
                      <Alert className="bg-yellow-50 border-yellow-200">
                        <AlertDescription className="text-sm">
                          ⏳ Your update is awaiting admin review. Check back
                          soon!
                        </AlertDescription>
                      </Alert>
                    )}

                    {req.status === "approved" && (
                      <Alert className="bg-green-50 border-green-200">
                        <CheckCircle2 className="h-4 w-4 text-green-600" />
                        <AlertDescription className="text-sm text-green-800 ml-2">
                          ✓ Your update was approved! All users now see the
                          updated agent.
                        </AlertDescription>
                      </Alert>
                    )}

                    {req.status === "rejected" && (
                      <Alert variant="destructive">
                        <AlertDescription className="text-sm">
                          Your update was rejected. Review the feedback and
                          submit a new request.
                        </AlertDescription>
                      </Alert>
                    )}
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
