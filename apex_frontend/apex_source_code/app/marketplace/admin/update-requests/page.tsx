"use client";

import { useEffect, useState } from "react";
import { MarketplaceLayout } from "@/features/marketplace/MarketplaceLayout";
import { AdminUpdateReviewPanel } from "@/features/marketplace/AdminUpdateReviewPanel";
import { AdminSkillUpdateReviewPanel } from "@/features/marketplace/AdminSkillUpdateReviewPanel";
import { getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { NSELoader } from "@/components/NSELoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { AlertCircle } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export default function AdminUpdateRequestsPage() {
  const [loginId, setLoginId] = useState("");
  const [loading, setLoading] = useState(true);
  const [isAdmin, setIsAdmin] = useState(false);
  const [activeTab, setActiveTab] = useState<"agents" | "skills">("agents");

  useEffect(() => {
    const checkAdmin = async () => {
      try {
        const id = await getLoginId();
        if (typeof id === "string") {
          setLoginId(id);

          // Check if user is admin
          const params = new URLSearchParams({
            login_id: id,
          });
          const res = await fetch(
            `/api/agents-marketplace/user/role?${params}`
          );
          const roleData = await res.json();
          setIsAdmin(roleData.is_admin || false);
        }
      } catch (error) {
        console.error("Error checking admin status:", error);
      } finally {
        setLoading(false);
      }
    };
    checkAdmin();
  }, []);

  if (loading) {
    return <NSELoader label="Loading admin panel..." />;
  }

  if (!isAdmin) {
    return (
      <div className="min-h-screen bg-background">
        <div className="container max-w-4xl mx-auto py-8">
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertDescription>
              You don't have permission to access this page. Admin access required.
            </AlertDescription>
          </Alert>
        </div>
      </div>
    );
  }

  return (
    <MarketplaceLayout>
      <div className="container max-w-6xl mx-auto py-8">
        <div className="mb-6">
          <h1 className="text-3xl font-bold">Update Requests</h1>
          <p className="text-gray-600 mt-2">
            Review and approve/reject user requests to update marketplace items
          </p>
        </div>

        <Tabs value={activeTab} onValueChange={(value) => setActiveTab(value as "agents" | "skills")} className="mb-6">
          <TabsList>
            <TabsTrigger value="agents">Agent Updates</TabsTrigger>
            <TabsTrigger value="skills">Skill Updates</TabsTrigger>
          </TabsList>
        </Tabs>

        <Tabs value={activeTab} onValueChange={(value) => setActiveTab(value as "agents" | "skills")}>
          <TabsContent value="agents">
            <div className="mb-6">
              <h2 className="text-2xl font-semibold">Agent Update Requests</h2>
              <p className="text-gray-600 mt-1">
                Review and approve/reject user requests to update marketplace agents
              </p>
            </div>
            <AdminUpdateReviewPanel loginId={loginId} sessionId={getSessionId()} />
          </TabsContent>

          <TabsContent value="skills">
            <div className="mb-6">
              <h2 className="text-2xl font-semibold">Skill Update Requests</h2>
              <p className="text-gray-600 mt-1">
                Review and approve/reject user requests to update marketplace skills
              </p>
            </div>
            <AdminSkillUpdateReviewPanel loginId={loginId} sessionId={getSessionId()} />
          </TabsContent>
        </Tabs>
      </div>
    </MarketplaceLayout>
  );
}
