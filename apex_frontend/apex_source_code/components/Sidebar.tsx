"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Image from "next/image";
import { useTheme } from "next-themes";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Plus,
  Search,
  Sparkles,
  MoreVertical,
  Star,
  FileDown,
  FileText,
  Braces,
  Copy,
  Loader2,
  LogOut,
  MessageCircle,
  Upload,
  Trash2,
  PackageOpen,
  Pencil,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useRouter } from "next/navigation";
import { logoutAndRedirect } from "@/lib/auth/client-logout";
import {
  deleteChat,
  getChats,
  getChatById,
  renameChat,
  setChatStarred,
  type ChatSession,
} from "@/lib/chat/chat-storage";
import { SkeletonChatList } from "@/features/chat/SkeletonChatList";
import { ApiErrorState } from "./ApiErrorState";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useToast } from "@/hooks/use-toast";
import {
  buildJsonExport,
  buildMarkdownExport,
  buildPlainTextExport,
  copyTextToClipboard,
  downloadTextFile,
  sanitizeExportFilenameBase,
} from "@/lib/chat/chat-export";
import {
  parseExportFile,
  exportToImportedChat,
  saveImportedChat,
  isImportedId,
} from "@/lib/chat/imported-chat-storage";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { SidebarResizeHandle } from "@/components/SidebarResizeHandle";

interface SidebarProps {
  isOpen: boolean;
  resizable?: boolean;
  onSidebarWidthChange?: (widthPx: number) => void;
  onSidebarResizeEnd?: (widthPx: number) => void;
  onNewChat?: () => void;
  onChatSelect?: (chatId: string) => void;
  activeChatId?: string | null;
  showchats?: boolean;
  section?: string;
  showSearch?: boolean;
  showNewChatButton?: boolean;
  showImportButton?: boolean;
  showTabs?: boolean;
  showUserProfile?: boolean;
  /** false = no chat list (e.g. Document Parser keeps no history). Default true. */
  showChatList?: boolean;
}

const toolObj = {
  Chat: "chatbot",
  "Helpdesk Chat": "helpdesk_qa",
  "Image Summary": "image_summary",
  "PDF Summary": "pdf_summary",
  "Meeting Notes": "meeting_notes",
  "Text Difference": "chatbot",
};

import { useTemporaryChat } from "@/context/TemporaryChatContext";


export function Sidebar({
  isOpen,
  resizable = false,
  onSidebarWidthChange,
  onSidebarResizeEnd,
  onNewChat,
  onChatSelect,
  activeChatId,
  showchats = false,
  section = 'Chat',
  showSearch = true,
  showNewChatButton = true,
  showImportButton = true,
  showTabs = true,
  showUserProfile = true,
  showChatList = true
}: SidebarProps) {
  const [searchQuery, setSearchQuery] = useState("");
  const [filteredChats, setFilteredChats] = useState<ChatSession[]>([]);
  const [chats, setChats] = useState<ChatSession[]>([]);
  const { theme } = useTheme();
  const { toast } = useToast();
  const [mounted, setMounted] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exportingChatId, setExportingChatId] = useState<string | null>(null);
  const [renameChatTarget, setRenameChatTarget] = useState<ChatSession | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [isRenaming, setIsRenaming] = useState(false);
  const [deleteChatTarget, setDeleteChatTarget] = useState<ChatSession | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [activeTab, setActiveTab] = useState<"CHATS" | "SAVED">("CHATS");
  const [loginId, setLoginId] = useState<string>("");
  const [isImporting, setIsImporting] = useState(false);
  const importFileRef = useRef<HTMLInputElement>(null);
  const { isTemporaryChatEnabled } = useTemporaryChat();
  const router = useRouter();

  const handleLogout = useCallback(async () => {
    await logoutAndRedirect(router);
  }, [router]);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    fetch("/api/user")
      .then((r) => r.json())
      .then((data) => {
        const id = data?.loginId || data?.data?.loginId;
        if (id) setLoginId(id);
      })
      .catch(() => {});
  }, []);

  // Load chats from API (debounced on chatUpdated so bursts coalesce; no "in flight" skip — that dropped updates)
  useEffect(() => {
    let refreshTimeout: ReturnType<typeof setTimeout> | null = null;

    const loadChats = async () => {
      try {
        if (showchats) {
          setError(null);
          const toolId = (toolObj as Record<string, string>)[section] ?? "chatbot";
          const storedChats = await getChats(toolId);
          setChats(storedChats);
          setFilteredChats(storedChats);
        } else {
          setChats([]);
        }
      } catch (error: any) {
        console.error("Error loading chats:", error);
        setError(error.errorCode || "FETCH_ERROR");
        // Inline ApiErrorState already explains the failure; avoid a duplicate alarming toast.
        setChats([]);
      } finally {
        setIsLoading(false);
      }
    };

    const scheduleLoad = () => {
      if (refreshTimeout) {
        clearTimeout(refreshTimeout);
      }
      refreshTimeout = setTimeout(() => {
        refreshTimeout = null;
        void loadChats();
      }, 350);
    };

    void loadChats();

    window.addEventListener("storage", scheduleLoad);
    window.addEventListener("chatUpdated", scheduleLoad);
    const onVisible = () => {
      if (document.visibilityState === "visible" && showchats) {
        scheduleLoad();
      }
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      window.removeEventListener("storage", scheduleLoad);
      window.removeEventListener("chatUpdated", scheduleLoad);
      document.removeEventListener("visibilitychange", onVisible);
      if (refreshTimeout) {
        clearTimeout(refreshTimeout);
      }
    };
  }, [showchats, section]);

  useEffect(() => {
    const filteredData = chats.filter(
      (chat) => {
        // Filter based on temporary mode
        const isTemporary = chat.id?.startsWith('temp_');
        const matchesSearch = chat.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
                            (chat.preview || "").toLowerCase().includes(searchQuery.toLowerCase());

        // Show only temporary chats when mode is ON, only regular chats when mode is OFF
        return (isTemporaryChatEnabled ? isTemporary : !isTemporary) && matchesSearch;
      }
    );
    setFilteredChats(filteredData);
  }, [searchQuery, chats, isTemporaryChatEnabled]);

  const handleChatClick = (chatId: string) => {
    if (!chatId || !onChatSelect) return;
    // Allow clicking on temporary chats when in temporary mode, regular chats when in regular mode
    if (isTemporaryChatEnabled && !chatId.startsWith('temp_')) {
      return; // Don't allow clicking on regular chats when in temporary mode
    }
    if (!isTemporaryChatEnabled && chatId.startsWith('temp_')) {
      return; // Don't allow clicking on temporary chats when in regular mode
    }
    onChatSelect(chatId);
  };

  const toolId = (toolObj as Record<string, string>)[section] ?? "chatbot";

  const handleToggleSaved = useCallback(
    async (chat: ChatSession, saved: boolean) => {
      if (!chat.id) return;
      if (isTemporaryChatEnabled) {
        toast({
          title: "Temporary chat",
          description: "Saved chats are not available while temporary chat is on.",
          variant: "destructive",
        });
        return;
      }
      try {
        await setChatStarred(String(chat.id), saved, toolId);
        setChats((prev) =>
          prev.map((c) => (c.id === chat.id ? { ...c, starred: saved } : c))
        );
        window.dispatchEvent(
          new CustomEvent("apexChatStarred", {
            detail: { chatId: String(chat.id), starred: saved },
          })
        );
        window.dispatchEvent(new Event("chatUpdated"));
        toast({
          title: saved ? "Chat saved" : "Removed from saved",
          description: saved
            ? "Find it anytime under Saved."
            : "It will stay in your recent chats.",
        });
      } catch (err) {
        console.error("Failed to toggle saved chat:", err);
        toast({
          title: "Could not update saved state",
          description: err instanceof Error ? err.message : "Please try again.",
          variant: "destructive",
        });
      }
    },
    [isTemporaryChatEnabled, toast, toolId]
  );

  const runExport = useCallback(
    async (chat: ChatSession, kind: "md" | "txt" | "json" | "copy") => {
      if (!chat.id) return;
      setExportingChatId(chat.id);
      try {
        const full = await getChatById(String(chat.id), toolId);
        if (!full?.messages?.length) {
          toast({
            title: "Nothing to export",
            description: "This thread has no messages in storage yet. Open the chat and wait for it to save.",
            variant: "destructive",
          });
          return;
        }
        const base = sanitizeExportFilenameBase(full.title, String(full.id));
        const now = new Date();
        if (kind === "copy") {
          const text = buildPlainTextExport(full.title, full.messages, now);
          await copyTextToClipboard(text);
          toast({ title: "Copied", description: "Full conversation copied to the clipboard." });
          return;
        }
        if (kind === "md") {
          const out = buildMarkdownExport(full.title, full.messages, now);
          downloadTextFile(`${base}.md`, out, "text/markdown");
        } else if (kind === "txt") {
          const out = buildPlainTextExport(full.title, full.messages, now);
          downloadTextFile(`${base}.txt`, out, "text/plain");
        } else {
          const out = buildJsonExport(
            full.title,
            full.messages,
            now.toISOString(),
            String(full.id)
          );
          downloadTextFile(`${base}.json`, out, "application/json");
        }
        toast({
          title: "Download started",
          description: `Saved as ${base}${kind === "md" ? ".md" : kind === "txt" ? ".txt" : ".json"}.`,
        });
      } catch (e) {
        console.error("Export failed:", e);
        toast({
          title: "Export failed",
          description: "We are currently experiencing heavy traffic. Please wait a moment and try again.",
          variant: "destructive",
        });
      } finally {
        setExportingChatId(null);
      }
    },
    [toast, toolId]
  );

  const handleImportFile = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;
      // Reset so same file can be re-selected
      if (importFileRef.current) importFileRef.current.value = "";
      setIsImporting(true);
      try {
        if (!file.name.endsWith(".json")) {
          throw new Error("Only .json files exported from Apex can be imported.");
        }
        if (file.size > 10 * 1024 * 1024) {
          throw new Error("File is too large (max 10 MB).");
        }
        const raw = await file.text();
        const exported = parseExportFile(raw);
        const imported = exportToImportedChat(exported);
        saveImportedChat(imported);
        window.dispatchEvent(new Event("chatUpdated"));
        toast({
          title: "Chat imported",
          description: `"${imported.title}" has been added to your chat history.`,
        });
      } catch (err) {
        toast({
          title: "Import failed",
          description: "We are currently experiencing heavy traffic. Please wait a moment and try again.",
          variant: "destructive",
        });
      } finally {
        setIsImporting(false);
      }
    },
    [toast]
  );

  const openRenameDialog = useCallback((chat: ChatSession) => {
    setRenameChatTarget(chat);
    setRenameDraft(chat.title || "");
  }, []);

  const handleConfirmRename = useCallback(async () => {
    if (!renameChatTarget?.id) return;
    const nextTitle = renameDraft.trim();
    if (!nextTitle) {
      toast({
        title: "Title required",
        description: "Enter a name for this chat.",
        variant: "destructive",
      });
      return;
    }
    if (isTemporaryChatEnabled) {
      toast({
        title: "Temporary chat",
        description: "Renaming is not available while temporary chat is on.",
        variant: "destructive",
      });
      return;
    }
    setIsRenaming(true);
    try {
      await renameChat(String(renameChatTarget.id), nextTitle, toolId);
      setChats((prev) =>
        prev.map((c) =>
          c.id === renameChatTarget.id ? { ...c, title: nextTitle } : c
        )
      );
      window.dispatchEvent(
        new CustomEvent("apexChatRenamed", {
          detail: { chatId: String(renameChatTarget.id), title: nextTitle },
        })
      );
      window.dispatchEvent(new Event("chatUpdated"));
      toast({ title: "Chat renamed", description: `Now titled "${nextTitle}".` });
      setRenameChatTarget(null);
    } catch (err) {
      console.error("Failed to rename chat:", err);
      toast({
        title: "Could not rename",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    } finally {
      setIsRenaming(false);
    }
  }, [renameChatTarget, renameDraft, isTemporaryChatEnabled, toast, toolId]);

  const handleConfirmDelete = useCallback(async () => {
    if (!deleteChatTarget?.id) return;
    if (isTemporaryChatEnabled) {
      toast({
        title: "Temporary chat",
        description: "Delete is not available while temporary chat is on.",
        variant: "destructive",
      });
      return;
    }
    const chatId = String(deleteChatTarget.id);
    const title = deleteChatTarget.title || "Chat";
    setIsDeleting(true);
    try {
      await deleteChat(chatId, toolId);
      setChats((prev) => prev.filter((c) => String(c.id) !== chatId));
      window.dispatchEvent(
        new CustomEvent("apexChatDeleted", { detail: { chatId } })
      );
      window.dispatchEvent(new Event("chatUpdated"));
      if (activeChatId === chatId) {
        onNewChat?.();
      }
      toast({
        title: isImportedId(chatId) ? "Imported chat removed" : "Chat deleted",
        description: `"${title}" was removed from your history.`,
      });
      setDeleteChatTarget(null);
    } catch (err) {
      console.error("Failed to delete chat:", err);
      toast({
        title: "Could not delete",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    } finally {
      setIsDeleting(false);
    }
  }, [
    deleteChatTarget,
    isTemporaryChatEnabled,
    toast,
    toolId,
    activeChatId,
    onNewChat,
  ]);

  return (
    <aside
      className={cn(
        "fixed left-0 top-0 z-40 h-[100dvh] w-[var(--sidebar-width)] border-r border-sidebar-border transition-[transform,width] duration-300 ease-in-out flex flex-col overflow-hidden",
        isOpen ? "translate-x-0" : "-translate-x-full"
      )}
      style={{
        borderRadius: "20px",
        backgroundColor: mounted && theme === "dark" ? "hsl(240 10% 6%)" : "#FFF",
        boxShadow: "0 17px 40px 4px rgba(112,144,176,0.11)",
        maxWidth: "85vw",     // never wider than 85% of viewport on very small screens
      }}
    >
      {/* Logo */}
      <div className="p-4 mb-2 min-[1440px]:p-6 min-[1440px]:mb-4 flex items-center justify-center">
        {mounted && (
          <Image
            src={
              theme === "dark"
                ? "/images/Apex Logos/Logo dark Mode V1.svg"
                : "/images/Apex Logos/Logo Light Mode.svg"
            }
            alt="APEX Logo"
            width={150}
            height={60}
            className="w-[120px] h-auto max-w-full object-contain min-[1440px]:w-[140px]"
            priority
          />
        )}
      </div>

      {/* Hidden file input for import */}
      <input
        ref={importFileRef}
        type="file"
        accept=".json"
        className="hidden"
        onChange={handleImportFile}
      />

      {/* New Chat + Import buttons */}
      {(showNewChatButton || showImportButton) && (
        <div className="px-4 mb-4 flex gap-2">
          {showNewChatButton && onNewChat && (
            <Button id="tour-new-chat" variant="sidebar" className="h-11 flex-1" onClick={onNewChat}>
              <Plus className="h-5 w-5" />
              New {section}
            </Button>
          )}
          {showImportButton && (
            <Button
              variant="outline"
              className="h-11 px-3 flex-shrink-0"
              title="Import Chat (.json)"
              disabled={isImporting}
              onClick={() => importFileRef.current?.click()}
            >
              {isImporting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Upload className="h-4 w-4" />
              )}
            </Button>
          )}
        </div>
      )}

      {/* My Chats Section */}
      {(showTabs || showSearch) && (
        <div className="px-4 mb-3">
          {showTabs && (
            <>
              <div id="tour-recent-chats" className="flex items-center gap-2 mb-3">
                <Sparkles className="h-4 w-4 text-amber-400" />
                <span className="font-semibold text-sm text-foreground">My Chats</span>
              </div>

              {/* CHATS / SAVED tabs */}
              <div className="flex items-center bg-secondary dark:bg-gray-800 rounded-xl p-1 mb-3">
                <button
                  onClick={() => setActiveTab("CHATS")}
                  className={cn(
                    "flex flex-1 items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg text-xs font-semibold transition-all duration-150",
                    activeTab === "CHATS"
                      ? "bg-white dark:bg-gray-600 text-gray-900 dark:text-gray-100 shadow-sm"
                      : "text-muted-foreground dark:text-gray-400 hover:text-foreground dark:hover:text-gray-200"
                  )}
                >
                  <MessageCircle className="h-3 w-3" />
                  CHATS
                  <span className={cn("text-[10px] font-medium px-1.5 py-0.5 rounded-full", activeTab === "CHATS" ? "bg-primary/10 text-primary" : "bg-muted dark:bg-gray-700 text-muted-foreground dark:text-gray-400")}>
                    {filteredChats.length}
                  </span>
                </button>
                <button
                  onClick={() => setActiveTab("SAVED")}
                  className={cn(
                    "flex flex-1 items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg text-xs font-semibold transition-all duration-150",
                    activeTab === "SAVED"
                      ? "bg-white dark:bg-gray-600 text-gray-900 dark:text-gray-100 shadow-sm"
                      : "text-muted-foreground dark:text-gray-400 hover:text-foreground dark:hover:text-gray-200"
                  )}
                >
                  <Star className="h-3 w-3" />
                  SAVED
                  <span className={cn("text-[10px] font-medium px-1.5 py-0.5 rounded-full", activeTab === "SAVED" ? "bg-primary/10 text-primary" : "bg-muted dark:bg-gray-700 text-muted-foreground dark:text-gray-400")}>
                  {filteredChats.filter((c) => c.starred).length}
                  </span>
                </button>
              </div>
            </>
          )}

          {/* Search */}
          {showSearch && (
            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
              <Input
                id="tour-search"
                placeholder="Search..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="pl-9 bg-secondary border-0 h-10"
              />
            </div>
          )}
        </div>
      )}

      {/* Chat List (hidden on pages without chat history; the spacer keeps the profile at the bottom) */}
      {showChatList ? (
      <div className="flex-1 overflow-y-auto px-2 scrollbar-thin">
        {isLoading ? (
          <SkeletonChatList count={5} />
        ) : error ? (
          <ApiErrorState
            context="Conversations"
            errorCode={error}
            onRetry={() => {
              setIsLoading(true);
              setSearchQuery("");
              window.dispatchEvent(new Event("chatUpdated"));
            }}
            className="mt-6 mx-2"
          />
        ) : (activeTab === "SAVED" ? filteredChats.filter((c) => c.starred) : filteredChats).length === 0 ? (
          <div className="p-4 text-center text-sm text-muted-foreground">
            {activeTab === "SAVED"
              ? "No saved chats yet. Use ⋮ on a chat and choose Save chat."
              : "No chats found"}
          </div>
        ) : (
          (activeTab === "SAVED" ? filteredChats.filter((c) => c.starred) : filteredChats).map((chat, index) => (
            <div
              key={chat.id ? String(chat.id) : `chat-${index}-${chat.title}`}
              role="button"
              tabIndex={0}
              onClick={() => handleChatClick(String(chat.id))}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  handleChatClick(String(chat.id));
                }
              }}
              className={cn(
                "group relative p-3 rounded-lg cursor-pointer transition-colors duration-150 hover:bg-sidebar-accent dark:hover:bg-gray-800 mb-1 select-none",
                activeChatId === chat.id ? "bg-sidebar-accent dark:bg-gray-700" : ""
              )}
            >
              <div className="min-w-0 pr-1">
                <div className="flex items-start gap-1.5 min-w-0 mb-0.5 pe-7">
                  {chat.starred && (
                    <Star className="h-3.5 w-3.5 mt-0.5 text-feature-orange fill-feature-orange flex-shrink-0" />
                  )}
                  {chat.isImported && (
                    <span className="mt-0.5" title="Imported chat">
                      <PackageOpen className="h-3 w-3 text-blue-400 flex-shrink-0" />
                    </span>
                  )}
                  <h3
                    className="font-medium text-sm text-foreground dark:text-gray-100 line-clamp-2 break-words leading-snug min-w-0"
                    title={chat.title}
                  >
                    {chat.title}
                  </h3>
                </div>
                <div className="flex items-center justify-between gap-2 min-w-0 pe-7">
                  <p className="text-xs text-muted-foreground dark:text-gray-400 truncate flex-1 min-w-0">
                    {chat.preview}
                  </p>
                  {chat.timestamp && (
                    <span className="text-[10px] text-muted-foreground dark:text-gray-400 flex-shrink-0 tabular-nums">
                      {chat.timestamp}
                    </span>
                  )}
                </div>
              </div>
              <div className="absolute top-2 right-1.5 z-10">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <button
                        type="button"
                        className={cn(
                          "rounded p-0.5 transition-opacity hover:bg-background/10",
                          "opacity-100 sm:opacity-0 sm:pointer-events-none",
                          "sm:group-hover:opacity-100 sm:group-hover:pointer-events-auto",
                          "data-[state=open]:opacity-100 data-[state=open]:pointer-events-auto",
                          "focus-visible:opacity-100 focus-visible:pointer-events-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"
                        )}
                        onClick={(e) => e.stopPropagation()}
                        onKeyDown={(e) => e.stopPropagation()}
                        aria-label="Chat actions"
                        disabled={exportingChatId === String(chat.id)}
                      >
                        {exportingChatId === String(chat.id) ? (
                          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />
                        ) : (
                          <MoreVertical className="h-4 w-4 text-muted-foreground" />
                        )}
                      </button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent
                      align="end"
                      className="w-52"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
                        Export thread
                      </DropdownMenuLabel>
                      <DropdownMenuSub>
                        <DropdownMenuSubTrigger>
                          <FileDown className="mr-2 h-4 w-4" />
                          Download as…
                        </DropdownMenuSubTrigger>
                        <DropdownMenuSubContent className="w-48">
                          <DropdownMenuItem
                            onSelect={() => {
                              void runExport(chat, "md");
                            }}
                          >
                            <FileText className="mr-2 h-4 w-4" />
                            Markdown (.md)
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            onSelect={() => {
                              void runExport(chat, "txt");
                            }}
                          >
                            <FileText className="mr-2 h-4 w-4 opacity-60" />
                            Plain text (.txt)
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            onSelect={() => {
                              void runExport(chat, "json");
                            }}
                          >
                            <Braces className="mr-2 h-4 w-4" />
                            Export chat
                          </DropdownMenuItem>
                        </DropdownMenuSubContent>
                      </DropdownMenuSub>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        onSelect={() => {
                          void runExport(chat, "copy");
                        }}
                      >
                        <Copy className="mr-2 h-4 w-4" />
                        Copy to clipboard
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
                        Thread
                      </DropdownMenuLabel>
                      <DropdownMenuItem
                        disabled={isTemporaryChatEnabled}
                        onSelect={() => openRenameDialog(chat)}
                      >
                        <Pencil className="mr-2 h-4 w-4" />
                        Rename
                      </DropdownMenuItem>
                      {!chat.starred ? (
                        <DropdownMenuItem
                          onSelect={() => {
                            void handleToggleSaved(chat, true);
                          }}
                        >
                          <Star className="mr-2 h-4 w-4" />
                          Save chat
                        </DropdownMenuItem>
                      ) : (
                        <DropdownMenuItem
                          onSelect={() => {
                            void handleToggleSaved(chat, false);
                          }}
                        >
                          <Star className="mr-2 h-4 w-4 fill-feature-orange text-feature-orange" />
                          Unsave chat
                        </DropdownMenuItem>
                      )}
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        className="text-destructive focus:text-destructive"
                        disabled={isTemporaryChatEnabled}
                        onSelect={() => setDeleteChatTarget(chat)}
                      >
                        <Trash2 className="mr-2 h-4 w-4" />
                        {isImportedId(String(chat.id)) ? "Remove imported chat" : "Delete chat"}
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
              </div>
            </div>
          )))}
      </div>
      ) : (
        <div className="flex-1" />
      )}

      <Dialog
        open={renameChatTarget !== null}
        onOpenChange={(open) => {
          if (!open && !isRenaming) setRenameChatTarget(null);
        }}
      >
        <DialogContent className="sm:max-w-md" onClick={(e) => e.stopPropagation()}>
          <DialogHeader>
            <DialogTitle>Rename chat</DialogTitle>
          </DialogHeader>
          <Input
            value={renameDraft}
            onChange={(e) => setRenameDraft(e.target.value)}
            placeholder="Chat title"
            maxLength={256}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void handleConfirmRename();
              }
            }}
            autoFocus
          />
          <DialogFooter className="gap-2 sm:gap-0">
            <Button
              type="button"
              variant="outline"
              disabled={isRenaming}
              onClick={() => setRenameChatTarget(null)}
            >
              Cancel
            </Button>
            <Button type="button" disabled={isRenaming} onClick={() => void handleConfirmRename()}>
              {isRenaming ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Saving…
                </>
              ) : (
                "Save"
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog
        open={deleteChatTarget !== null}
        onOpenChange={(open) => {
          if (!open && !isDeleting) setDeleteChatTarget(null);
        }}
      >
        <AlertDialogContent onClick={(e) => e.stopPropagation()}>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this chat?</AlertDialogTitle>
            <AlertDialogDescription>
              {deleteChatTarget
                ? `"${deleteChatTarget.title}" will be removed from your sidebar. This cannot be undone.`
                : "This chat will be permanently removed."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={isDeleting}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              disabled={isDeleting}
              onClick={(e) => {
                e.preventDefault();
                void handleConfirmDelete();
              }}
            >
              {isDeleting ? "Deleting…" : "Delete"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* User Profile */}
      {showUserProfile && loginId && (
        <div className="p-4 border-t border-border flex-shrink-0">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-8 h-8 rounded-full bg-gradient-to-br from-feature-orange to-feature-orange flex items-center justify-center text-white text-sm font-semibold flex-shrink-0">
                {loginId.charAt(0).toUpperCase()}
              </div>
              <span className="text-sm font-medium text-foreground truncate">
                {loginId
                  .split(/[_.\-]+/)
                  .map((p: string) => p.charAt(0).toUpperCase() + p.slice(1))
                  .join(" ")}
              </span>
            </div>
            <button
              onClick={handleLogout}
              className="p-1.5 rounded-md hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors flex-shrink-0"
              aria-label="Sign out"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {resizable && onSidebarWidthChange && onSidebarResizeEnd && (
        <SidebarResizeHandle
          disabled={!isOpen || isTemporaryChatEnabled}
          onWidthChange={onSidebarWidthChange}
          onResizeEnd={onSidebarResizeEnd}
        />
      )}
    </aside>
  );
}
