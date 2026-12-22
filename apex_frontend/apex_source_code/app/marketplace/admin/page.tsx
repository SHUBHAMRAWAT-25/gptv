"use client";

import { useEffect, useState } from "react";
import { MarketplaceLayout } from "@/features/marketplace/MarketplaceLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NSELoader } from "@/components/NSELoader";
import { Check, X, Users } from "lucide-react";
import { cn } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";
import { getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { getJWTToken } from "@/lib/api/api-client";
import { AdminUpdateReviewPanel } from "@/features/marketplace/AdminUpdateReviewPanel";
import { AdminPendingReviewPanel } from "@/features/marketplace/AdminPendingReviewPanel";
import { AdminSkillPendingReviewPanel } from "@/features/marketplace/AdminSkillPendingReviewPanel";
import { ExternalLink } from "lucide-react";
import Link from "next/link";

interface Admin {
  id: number;
  username: string;
  name: string;
  is_superadmin: boolean;
}

type Tab = "requests" | "skillRequests" | "updateRequests" | "admins";

export default function AdminDashboardPage() {
  const { toast } = useToast();
  const [isScrolledDown, setIsScrolledDown] = useState(false);

  const [activeTab, setActiveTab] = useState<Tab>("requests");
  const [loginId, setLoginId] = useState<string>("");
  const [isSuperAdmin, setIsSuperAdmin] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);
  const [mounted, setMounted] = useState(false);

  // Admins Tab
  const [admins, setAdmins] = useState<Admin[]>([]);
  const [loadingAdmins, setLoadingAdmins] = useState(false);
  const [newAdminName, setNewAdminName] = useState("");
  const [newAdminUsername, setNewAdminUsername] = useState("");
  const [addingAdmin, setAddingAdmin] = useState(false);

  useEffect(() => {
    setMounted(true);
    
    const fetchLoginId = async () => {
      const userId = await getLoginId();
      const userIdStr = typeof userId === "string" ? userId : "";
      setLoginId(userIdStr);
      
      console.log("🔍 Admin Dashboard Debug:", {
        userId: userIdStr,
      });
    };
    
    fetchLoginId();
  }, []);

  useEffect(() => {
    // Fetch user role from backend to determine admin/superadmin status
    if (!loginId) return;
    
    const fetchUserRole = async () => {
      try {
        const res = await fetch(`/api/agents-marketplace/user/role?loginId=${loginId}&sessionId=${getSessionId()}`);
        if (res.ok) {
          const data = await res.json();
          setIsSuperAdmin(data.is_superadmin || false);
          setIsAdmin(data.is_admin || false);
          console.log("🔍 User Role:", data);
        }
      } catch (error) {
        console.error("Error fetching user role:", error);
      }
    };
    
    fetchUserRole();
  }, [loginId]);

  useEffect(() => {
    // Guard: do not fire until loginId has been resolved from the API.
    // Without this guard, loadRequests fires on mount with loginId=""
    // because getLoginId() is async and hasn't resolved yet.
    if (!loginId) return;

    if (activeTab === "requests") {
      // AdminPendingReviewPanel handles its own loading
    } else if (activeTab === "skillRequests") {
      // AdminSkillPendingReviewPanel handles its own loading
    } else if (activeTab === "updateRequests") {
      // AdminUpdateReviewPanel handles its own loading
    } else if (activeTab === "admins" && isSuperAdmin) {
      loadAdmins();
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, loginId]);

  const loadAdmins = async () => {
    setLoadingAdmins(true);
    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = {};
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const res = await fetch(
        `/api/agents-marketplace/admin/admins?loginId=${loginId}&sessionId=${getSessionId()}`,
        {
          method: "GET",
          headers,
          credentials: "include"
        }
      );

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to load admins");
      }

      const data = await res.json();
      setAdmins(data.admins || []);
    } catch (error) {
      console.error("Error loading admins:", error);
      toast({
        variant: "destructive",
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to load admins"
      });
    } finally {
      setLoadingAdmins(false);
    }
  };


  const handleAddAdmin = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!newAdminName.trim() || !newAdminUsername.trim()) {
      toast({
        variant: "destructive",
        title: "Error",
        description: "Please fill in all fields"
      });
      return;
    }

    setAddingAdmin(true);
    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = { "Content-Type": "application/json" };
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const res = await fetch(`/api/agents-marketplace/admin/admins`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          name: newAdminName,
          username: newAdminUsername,
          loginId,
          sessionId: getSessionId()
        }),
        credentials: "include"
      });

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to add admin");
      }

      toast({
        title: "Success",
        description: "Admin added successfully"
      });

      setNewAdminName("");
      setNewAdminUsername("");
      await loadAdmins();
    } catch (error) {
      console.error("Error adding admin:", error);
      toast({
        variant: "destructive",
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to add admin"
      });
    } finally {
      setAddingAdmin(false);
    }
  };

  const handleDeleteAdmin = async (adminId: number) => {
    if (!confirm("Are you sure you want to delete this admin?")) return;

    try {
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = { "Content-Type": "application/json" };
      if (jwtToken) {
        headers["Authorization"] = `Bearer ${jwtToken}`;
      }

      const res = await fetch(`/api/agents-marketplace/admin/admins/${adminId}`, {
        method: "DELETE",
        headers,
        body: JSON.stringify({
          loginId,
          sessionId: getSessionId()
        }),
        credentials: "include"
      });

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.message || "Failed to delete admin");
      }

      toast({
        title: "Success",
        description: "Admin deleted successfully"
      });

      await loadAdmins();
    } catch (error) {
      console.error("Error deleting admin:", error);
      toast({
        variant: "destructive",
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to delete admin"
      });
    }
  };

  return (
    <MarketplaceLayout isScrolledDown={isScrolledDown}>
      <div className="flex items-center justify-between mb-8">
        {/* Tabs */}
        <div className="flex gap-4 flex-wrap">
          <button
            onClick={() => setActiveTab("requests")}
            className={cn(
              "px-4 py-2 rounded-lg font-medium transition-colors",
              activeTab === "requests"
                ? "bg-primary text-primary-foreground"
                : "bg-secondary text-secondary-foreground hover:bg-secondary/80"
            )}
          >
            Pending Agent Requests
          </button>
          <button
            onClick={() => setActiveTab("skillRequests")}
            className={cn(
              "px-4 py-2 rounded-lg font-medium transition-colors",
              activeTab === "skillRequests"
                ? "bg-primary text-primary-foreground"
                : "bg-secondary text-secondary-foreground hover:bg-secondary/80"
            )}
          >
            Pending Skill Requests
          </button>
          <button
            onClick={() => setActiveTab("updateRequests")}
            className={cn(
              "px-4 py-2 rounded-lg font-medium transition-colors",
              activeTab === "updateRequests"
                ? "bg-primary text-primary-foreground"
                : "bg-secondary text-secondary-foreground hover:bg-secondary/80"
            )}
          >
            Update Requests
          </button>
          {isSuperAdmin && (
            <button
              onClick={() => setActiveTab("admins")}
              className={cn(
                "px-4 py-2 rounded-lg font-medium transition-colors flex items-center gap-2",
                activeTab === "admins"
                  ? "bg-primary text-primary-foreground"
                  : "bg-secondary text-secondary-foreground hover:bg-secondary/80"
              )}
            >
              <Users className="h-4 w-4" />
              Manage Admins
            </button>
          )}
        </div>

        {/* Action Button: Go to normal dashboard */}
        <Button variant="outline" asChild>
          <Link href="/marketplace" className="flex items-center gap-2">
            View Marketplace <ExternalLink className="h-4 w-4" />
          </Link>
        </Button>
      </div>

      {/* Agent Requests Tab */}
      {activeTab === "requests" && (
        <div className="space-y-6">
          <AdminPendingReviewPanel loginId={loginId} sessionId={getSessionId()} />
        </div>
      )}

      {/* Skill Requests Tab */}
      {activeTab === "skillRequests" && (
        <div className="space-y-6">
          <AdminSkillPendingReviewPanel loginId={loginId} sessionId={getSessionId()} />
        </div>
      )}

      {/* Update Requests Tab */}
      {activeTab === "updateRequests" && (
        <div className="space-y-6">
          <AdminUpdateReviewPanel loginId={loginId} sessionId={getSessionId()} />
        </div>
      )}

      {/* Admins Tab */}
      {activeTab === "admins" && isSuperAdmin && (
        <div className="space-y-8">
          {/* Add Admin Form */}
          <div className="bg-card border border-border rounded-lg p-6">
            <h2 className="text-xl font-semibold text-foreground mb-6">Add New Admin</h2>
            <form onSubmit={handleAddAdmin} className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Input
                placeholder="Full Name"
                value={newAdminName}
                onChange={(e) => setNewAdminName(e.target.value)}
                disabled={addingAdmin}
              />
              <Input
                placeholder="Username"
                value={newAdminUsername}
                onChange={(e) => setNewAdminUsername(e.target.value)}
                disabled={addingAdmin}
              />
              <Button type="submit" disabled={addingAdmin}>
                {addingAdmin ? (
                  <>
                    <span className="animating text-xs mr-2">⏳</span>
                    Adding...
                  </>
                ) : (
                  "Add Admin"
                )}
              </Button>
            </form>
          </div>

          {/* Admins List */}
          <div className="bg-card border border-border rounded-lg p-6">
            <h2 className="text-xl font-semibold text-foreground mb-6">Current Admins</h2>
            {loadingAdmins ? (
              <NSELoader label="Loading admins..." compact={true} />
            ) : admins.length === 0 ? (
              <p className="text-muted-foreground">No admins found</p>
            ) : (
              <div className="space-y-3">
                {admins.map((admin) => (
                  <div
                    key={admin.id}
                    className="flex items-center justify-between bg-secondary/50 p-4 rounded-lg"
                  >
                    <div>
                      <p className="font-medium text-foreground">{admin.name}</p>
                      <p className="text-sm text-muted-foreground">@{admin.username}</p>
                    </div>
                    <div className="flex items-center gap-3">
                      {admin.is_superadmin && (
                        <span className="px-2.5 py-1 text-xs bg-purple-100 dark:bg-purple-900/30 text-purple-700 dark:text-purple-400 rounded-full">
                          Superadmin
                        </span>
                      )}
                      {!admin.is_superadmin && (
                        <Button
                          onClick={() => handleDeleteAdmin(admin.id)}
                          size="sm"
                          variant="destructive"
                        >
                          Delete
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Access Denied Message */}
      {activeTab === "admins" && !isSuperAdmin && (
        <div className="bg-destructive/10 border border-destructive/20 text-destructive rounded-lg p-6 text-center">
          <p>You don't have permission to access admin management.</p>
        </div>
      )}
    </MarketplaceLayout>
  );
}
