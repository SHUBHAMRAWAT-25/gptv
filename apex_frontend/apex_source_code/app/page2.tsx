"use client";

import { useState, useEffect } from "react";
import { Sidebar } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { WelcomeScreen } from "@/components/WelcomeScreen";
import { TourGuide } from "@/components/TourGuide";
import { cn } from "@/lib/utils";
import { getChatById } from "@/lib/chat-storage";

export default function Home() {
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [isScrolledDown, setIsScrolledDown] = useState(false);
  /** Increments on sidebar / new-chat navigation so in-flight chat streams can ignore stale responses. */
  const [threadNavEpoch, setThreadNavEpoch] = useState(0);

  // Close sidebar by default on mobile screens
  useEffect(() => {
    if (window.innerWidth < 768) {
      setIsSidebarOpen(false);
    }
  }, []);

  const handleNewChat = () => {
    // Dispatch event to reset welcome screen and create new chat
    setIsScrolledDown(false);
    setThreadNavEpoch((e) => e + 1);
    window.dispatchEvent(new Event("newChat"));
    setActiveChatId(null);
  };

  const handleChatSelect = (chatId: string) => {
    if (activeChatId !== chatId) {
      setThreadNavEpoch((e) => e + 1);
      setActiveChatId(chatId);
    }
  };

  const handleChatChange = (chatId: string) => {
    // Only update if this is a new chat (not an existing one being loaded)
    if (!activeChatId || activeChatId !== chatId) {
      setActiveChatId(chatId);
    }
  };

  return (
    <div className="h-[100dvh] overflow-hidden bg-background">
      {/* Mobile backdrop — tap to close sidebar */}
      {isSidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/40 sm:hidden"
          onClick={() => setIsSidebarOpen(false)}
        />
      )}
      <Sidebar
        isOpen={isSidebarOpen}
        onNewChat={handleNewChat}
        onChatSelect={handleChatSelect}
        activeChatId={activeChatId}
        showchats = {true}
        section="Chat"
      />
      <Header
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)}
        isScrolledDown={isScrolledDown}
      />
      <main
        className={cn(
          "flex flex-col transition-all duration-300 min-w-0 overflow-hidden h-[100dvh]",
          isScrolledDown ? "pt-0" : "pt-[var(--header-offset)]",
          isSidebarOpen ? "sm:ml-[var(--sidebar-width)]" : "ml-0"
        )}
      >
        <WelcomeScreen
          chatId={activeChatId || undefined}
          threadNavEpoch={threadNavEpoch}
          onChatChange={handleChatChange}
          onScrollChange={setIsScrolledDown}
          isScrolledDown={isScrolledDown}
          isSidebarOpen={isSidebarOpen}
        />
      </main>
      <TourGuide />
    </div>
  );
}
