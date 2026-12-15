"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import Link from "next/link";
import { MarketplaceLayout } from "@/components/MarketplaceLayout";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { NSELoader } from "@/components/NSELoader";
import { ThumbIcon, DownloadIcon, SearchIcon } from "@/components/IconComponents";
import { Upload } from "lucide-react";
import { AgentUpdateRequestModal } from "@/components/AgentUpdateRequestModal";
import { cn } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";
import { getLoginId, getSessionId } from "@/lib/api-client-helpers";

export interface Agent {
  id: number;
  name: string;
  slug: string;
  description: string;
  category: string;
  tags: string | null;
  yaml_version: string;
  download_count: number;
  like_count: number;
  dislike_count: number;
  status: string;
  submitted_by_username: string;
  approved_at: string;
  user_reaction: "like" | "dislike" | null;
  is_updated_agent?: boolean;
}

export interface MarketplaceResponse {
  agents: Agent[];
  total: number;
  page: number;
  limit: number;
  total_pages: number;
}

type Reaction = "like" | "dislike" | null;

export default function MarketplacePage() {
  const router = useRouter();
  const { theme } = useTheme();
  const { toast } = useToast();
  
  const [isScrolledDown, setIsScrolledDown] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [reactionOverrides, setReactionOverrides] = useState<Record<number, Reaction>>({});
  const [reactionBusy, setReactionBusy] = useState<Record<number, boolean>>({});
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [mounted, setMounted] = useState(false);
  const [loginId, setLoginId] = useState<string>("");
  const [updateModalOpen, setUpdateModalOpen] = useState(false);
  const [selectedAgentForUpdate, setSelectedAgentForUpdate] = useState<Agent | null>(null);
  const prevQueryRef = useRef("");
  const mainRef = useRef<HTMLDivElement>(null);
  const pageSize = 9;

  useEffect(() => {
    setMounted(true);
    // Fetch loginId
    const fetchLoginId = async () => {
      const id = await getLoginId();
      setLoginId(typeof id === "string" ? id : "");
    };
    fetchLoginId();
  }, []);

  const categories = useMemo(() => {
    const unique = new Set<string>();
    for (const a of agents) unique.add(a.category);
    return Array.from(unique).sort();
  }, [agents]);

  async function loadAgents() {
    setLoading(true);
    setError(null);

    try {
      const params = new URLSearchParams();
      if (query.trim()) params.set("q", query.trim());
      if (category) params.set("category", category);
      params.set("session_id", getSessionId());
      if (loginId) {
        params.set("login_id", loginId);
      }
      // Fetch ALL agents first (no pagination parameters)
      // Add sorting parameter to order by download_count in descending order
      params.set("sort", "download_count");
      params.set("order", "desc");
      // Add cache-busting parameter to prevent 304 Not Modified responses
      params.set("_t", Date.now().toString());

      const res = await fetch(`/api/agents-marketplace?${params.toString()}`, {
        credentials: "include",
        cache: "no-store",
        headers: {
          "Cache-Control": "no-cache",
          "Pragma": "no-cache"
        }
      });

      if (!res.ok) {
        const json = await res.json().catch(() => ({}));
        setError(json.message ?? "Unable to load marketplace.");
        return;
      }

      const json = await res.json() as MarketplaceResponse;
      const allAgents = json.agents ?? [];
      // Calculate total pages based on all agents
      const totalPages = Math.ceil(allAgents.length / pageSize);
      setAgents(allAgents);
      setTotalPages(totalPages);
    } catch (error) {
      console.error("Error loading marketplace:", error);
      setError("Unable to load marketplace. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  // Update URL query parameters when page, query, or category changes
  useEffect(() => {
    if (!mounted) return;

    const params = new URLSearchParams();
    if (query.trim()) params.set("search", query.trim());
    if (category) params.set("category", category);
    params.set("page", page.toString());

    const newUrl = `${window.location.pathname}?${params.toString()}`;
    window.history.pushState({}, "", newUrl);
  }, [page, query, category, mounted]);

  // Load agents from URL parameters on initial mount
  useEffect(() => {
    if (!mounted) return;

    const urlParams = new URLSearchParams(window.location.search);
    const searchParam = urlParams.get("search");
    const categoryParam = urlParams.get("category");
    const pageParam = urlParams.get("page");

    if (searchParam) setQuery(searchParam);
    if (categoryParam) setCategory(categoryParam);
    if (pageParam) setPage(parseInt(pageParam, 10));

    setMounted(true);
  }, []);

  useEffect(() => {
    loadAgents();
  }, [page, query, category]);

  useEffect(() => {
    // When loginId changes after initial mount, reload agents to get user reactions
    if (mounted && loginId) {
      loadAgents();
    }
  }, [loginId]);

  async function handleReaction(agentId: number, reaction: "like" | "dislike") {
    if (reactionBusy[agentId]) return;

    // Check if loginId is available before proceeding
    if (!loginId || loginId.trim() === "") {
      toast({
        variant: "destructive",
        title: "Error",
        description: "Please log in to like or dislike agents."
      });
      return;
    }

    const current = agents.find((agent) => agent.id === agentId);
    if (!current) return;

    const currentReaction =
      Object.prototype.hasOwnProperty.call(reactionOverrides, agentId)
        ? reactionOverrides[agentId]
        : current.user_reaction;

    let nextLikeCount = current.like_count;
    let nextDislikeCount = current.dislike_count;
    const nextReaction: Reaction = currentReaction === reaction ? null : reaction;

    if (currentReaction === "like") nextLikeCount = Math.max(0, nextLikeCount - 1);
    if (currentReaction === "dislike") nextDislikeCount = Math.max(0, nextDislikeCount - 1);
    if (nextReaction === "like") nextLikeCount += 1;
    if (nextReaction === "dislike") nextDislikeCount += 1;

    // Optimistic update
    setReactionOverrides((prev) => ({ ...prev, [agentId]: nextReaction }));
    setReactionBusy((prev) => ({ ...prev, [agentId]: true }));
    setAgents((prev) =>
      prev.map((agent) =>
        agent.id === agentId
          ? {
              ...agent,
              user_reaction: nextReaction,
              like_count: nextLikeCount,
              dislike_count: nextDislikeCount
            }
          : agent
      )
    );

    try {
      const headers: HeadersInit = { 
        "Content-Type": "application/json",
        "x-login-id": loginId,
        "x-session-id": getSessionId(),
      };

      const res = await fetch(`/api/agents-marketplace/${agentId}/reaction`, {
        method: "POST",
        headers,
        body: JSON.stringify({ reaction }),
        credentials: "include"
      });

      if (!res.ok) {
        // Revert on error
        setAgents((prev) =>
          prev.map((agent) =>
            agent.id === agentId
              ? {
                  ...agent,
                  user_reaction: currentReaction,
                  like_count: current.like_count,
                  dislike_count: current.dislike_count
                }
              : agent
          )
        );
        toast({
          variant: "destructive",
          title: "Error",
          description: "Failed to update reaction. Please try again."
        });
        return;
      }

      const json = await res.json();
      setAgents((prev) =>
        prev.map((agent) =>
          agent.id === agentId
            ? {
                ...agent,
                user_reaction: (json.reaction ?? null) as Reaction,
                like_count: Number(json.like_count ?? agent.like_count),
                dislike_count: Number(json.dislike_count ?? agent.dislike_count)
              }
            : agent
        )
      );
    } catch (error) {
      console.error("Error updating reaction:", error);
      // Revert on error
      setAgents((prev) =>
        prev.map((agent) =>
          agent.id === agentId
            ? {
                ...agent,
                user_reaction: currentReaction,
                like_count: current.like_count,
                dislike_count: current.dislike_count
              }
            : agent
        )
      );
      toast({
        variant: "destructive",
        title: "Error",
        description: "Failed to update reaction. Please try again."
      });
    } finally {
      setReactionBusy((prev) => {
        const next = { ...prev };
        delete next[agentId];
        return next;
      });
      setReactionOverrides((prev) => {
        const next = { ...prev };
        delete next[agentId];
        return next;
      });
    }
  }

  async function handleDownload(agentId: number, agentName: string) {
    try {
      const headers: HeadersInit = {
        "x-login-id": loginId,
        "x-session-id": getSessionId(),
      };

      const res = await fetch(`/api/agents-marketplace/${agentId}/download`, {
        method: "POST",
        headers,
        credentials: "include"
      });

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        const errorCode = errorData.error_code || "FETCH_ERROR";
        const errorMessage = errorData.message || "Failed to download agent.";

        toast({
          variant: "destructive",
          title: "Error",
          description: errorMessage,
        });
        return;
      }

      // Get the updated download count from the response header
      const downloadCountHeader = res.headers.get("X-Download-Count");
      const updatedDownloadCount = downloadCountHeader ? parseInt(downloadCountHeader, 10) : null;

      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;

      const disposition = res.headers.get("content-disposition") || "";
      const match = disposition.match(/filename="?([^";]+)"?/i);
      a.download = match?.[1] ?? `${agentName}.yaml`;

      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);

      // Update download count only if we got a valid count from the backend
      if (updatedDownloadCount !== null) {
        setAgents((prev) =>
          prev.map((item) =>
            item.id !== agentId
              ? item
              : {
                  ...item,
                  download_count: updatedDownloadCount
                }
          )
        );
      } else {
        // Fallback: increment by 1 if header is not present
        setAgents((prev) =>
          prev.map((item) =>
            item.id !== agentId
              ? item
              : {
                  ...item,
                  download_count: item.download_count + 1
                }
          )
        );
      }

      toast({
        title: "Success",
        description: "Agent downloaded successfully."
      });
    } catch (error) {
      console.error("Error downloading agent:", error);
      toast({
        variant: "destructive",
        title: "Error",
        description: "Failed to download agent."
      });
    }
  }

  function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    loadAgents();
  }

  function handleOpenUpdateModal(agent: Agent) {
    setSelectedAgentForUpdate(agent);
    setUpdateModalOpen(true);
  }

  function handleCloseUpdateModal() {
    setUpdateModalOpen(false);
    setSelectedAgentForUpdate(null);
  }

  return (
    <MarketplaceLayout isScrolledDown={isScrolledDown}>
      {/* Filters */}
      <div className="bg-card border border-border rounded-lg p-6 mb-8">
        <form onSubmit={handleSearch} className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="relative">
            <SearchIcon className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="Search by name or description..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="pl-10"
            />
          </div>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="px-3 py-2 bg-background border border-border rounded-md text-foreground"
          >
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <Button type="submit" className="w-full">
            Search
          </Button>
        </form>
      </div>

      {/* Loading State */}
      {loading && (
        <NSELoader label="Compiling marketplace feed..." />
      )}

      {/* Error State */}
      {error && (
        <div className="bg-destructive/10 border border-destructive/20 text-destructive rounded-lg p-4 mb-8">
          {error}
        </div>
      )}

      {/* Agents Grid */}
      {!loading && !error && (
        <>
          {agents.length === 0 ? (
            <div className="text-center py-12">
              <p className="text-muted-foreground mb-4">No agents found matching your filters.</p>
              <Button
                variant="outline"
                onClick={() => {
                  setQuery("");
                  setCategory("");
                }}
              >
                Clear Filters
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 sm:gap-6">
              {agents.slice((page - 1) * pageSize, page * pageSize).map((agent) => {
                const userReaction =
                  Object.prototype.hasOwnProperty.call(reactionOverrides, agent.id)
                    ? reactionOverrides[agent.id]
                    : agent.user_reaction;
                const isBusy = Boolean(reactionBusy[agent.id]);

                return (
                  <div
                    key={agent.id}
                    className="bg-card border border-border rounded-lg p-4 sm:p-6 hover:shadow-lg transition-shadow min-w-0 overflow-hidden"
                  >
                    {/* Card Header */}
                    <div className="flex items-start justify-between gap-2 mb-4 min-w-0">
                      <div className="flex-1 min-w-0">
                        <h3 className="text-base sm:text-lg font-semibold text-foreground break-words" title={agent.name}>{agent.name}</h3>
                        <p className="text-xs text-muted-foreground mt-1 truncate" title={agent.submitted_by_username}>
                          by {agent.submitted_by_username}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center justify-end gap-2 shrink-0">
                        {agent.is_updated_agent && (
                          <span className="inline-block px-2 py-1 text-xs font-medium bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400 rounded">
                            Updated
                          </span>
                        )}
                        <span className="inline-block px-2 py-1 text-xs font-medium bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 rounded">
                          Approved
                        </span>
                      </div>
                    </div>

                    {/* Description */}
                    <p className="text-sm text-muted-foreground mb-4 line-clamp-3 break-words" title={agent.description}>
                      {agent.description}
                    </p>

                    {/* Tags */}
                    <div className="flex flex-wrap gap-2 mb-4">
                      <span className="inline-block px-2.5 py-1 text-xs bg-secondary text-secondary-foreground rounded-full">
                        {agent.category}
                      </span>
                      <span className="inline-block px-2.5 py-1 text-xs bg-secondary text-secondary-foreground rounded-full">
                        v{agent.yaml_version}
                      </span>
                    </div>

                    {/* Stats */}
                    <div className="text-xs text-muted-foreground mb-4 pb-4 border-b border-border">
                      <span>Downloads: {agent.download_count}</span>
                    </div>

                    {/* Actions */}
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex gap-1">
                        <button
                          onClick={() => handleDownload(agent.id, agent.slug)}
                          disabled={isBusy}
                          title="Download YAML"
                          aria-label="Download YAML"
                          className="p-2 rounded hover:bg-secondary disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                        >
                          <DownloadIcon className="text-foreground" />
                        </button>

                        <button
                          onClick={() => handleOpenUpdateModal(agent)}
                          title="Request Update"
                          aria-label="Request Update"
                          className="p-2 rounded hover:bg-secondary transition-colors text-sm font-medium"
                        >
                          📝
                        </button>
                      </div>

                      <div className="flex items-center gap-1">
                        <button
                          onClick={() => handleReaction(agent.id, "like")}
                          disabled={isBusy}
                          aria-pressed={userReaction === "like"}
                          title="Like"
                          className={cn(
                            "flex items-center gap-1 px-3 py-2 rounded transition-colors disabled:opacity-50 disabled:cursor-not-allowed",
                            userReaction === "like"
                              ? "bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400"
                              : "hover:bg-secondary text-muted-foreground"
                          )}
                        >
                          <ThumbIcon active={userReaction === "like"} />
                          <span className="text-xs font-medium">{agent.like_count}</span>
                        </button>
                        <button
                          onClick={() => handleReaction(agent.id, "dislike")}
                          disabled={isBusy}
                          aria-pressed={userReaction === "dislike"}
                          title="Dislike"
                          className={cn(
                            "flex items-center gap-1 px-3 py-2 rounded transition-colors disabled:opacity-50 disabled:cursor-not-allowed",
                            userReaction === "dislike"
                              ? "bg-red-100 dark:bg-red-900/30 text-red-600 dark:text-red-400"
                              : "hover:bg-secondary text-muted-foreground"
                          )}
                        >
                          <ThumbIcon down active={userReaction === "dislike"} />
                          <span className="text-xs font-medium">{agent.dislike_count}</span>
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}

      {/* Pagination */}
      {!loading && !error && agents.length > 0 && (
        <div className="mt-8 flex items-center justify-start gap-2">
          {page > 1 && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPage(Math.max(1, page - 1))}
            >
              Previous
            </Button>
          )}

          <span className="text-sm text-muted-foreground px-2 font-medium">
            Page {page} of {totalPages}
          </span>

          {page < totalPages && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPage(Math.min(totalPages, page + 1))}
            >
              Next
            </Button>
          )}
        </div>
      )}
      
      {/* Update Agent Modal */}
      {selectedAgentForUpdate && (
        <AgentUpdateRequestModal
          isOpen={updateModalOpen}
          onClose={handleCloseUpdateModal}
          agentId={selectedAgentForUpdate.id}
          agentName={selectedAgentForUpdate.name}
          currentData={{
            name: selectedAgentForUpdate.name,
            description: selectedAgentForUpdate.description,
            category: selectedAgentForUpdate.category,
            tags: Array.isArray(selectedAgentForUpdate.tags)
              ? selectedAgentForUpdate.tags
              : (selectedAgentForUpdate.tags ? selectedAgentForUpdate.tags.split(",").map(t => t.trim()) : []),
            yaml_version: selectedAgentForUpdate.yaml_version,
          }}
          loginId={loginId}
          sessionId={getSessionId()}
          onSuccess={() => {
            handleCloseUpdateModal();
            toast({
              title: "Success",
              description: "Update request submitted successfully! Pending admin approval."
            });
            loadAgents();
          }}
        />
      )}
    </MarketplaceLayout>
  );
}
