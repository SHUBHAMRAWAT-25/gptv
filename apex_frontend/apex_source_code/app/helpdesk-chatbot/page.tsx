"use client";
import { useState } from "react";
import { Sidebar } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { HelpdeskChatBot } from "@/features/chat/HelpDeskChatBot";
import { FeatureRouteGuard } from "@/components/FeatureRouteGuard";
import { cn } from "@/lib/utils";
import { useSidebarLayout } from "@/hooks/useSidebarLayout";

export default function HelpdeskChatbotPage() {
 const {
   isOpen: isSidebarOpen,
   toggle: toggleSidebar,
   onResizeDrag,
   onResizeEnd,
 } = useSidebarLayout();
 const [activeChatId, setActiveChatId] = useState<string | null>(null);
 const [isScrolledDown, setIsScrolledDown] = useState(false);
 const handleNewChat = () => {
   setIsScrolledDown(false);
   window.dispatchEvent(new Event("newChat"));
   setActiveChatId(null);
 };
 const handleChatSelect = (chatId: string) => {
  console.log({chatId,activeChatId})
   if (activeChatId !== chatId) {
     setActiveChatId(chatId);
   }
 };
 const handleChatChange = (chatId: string) => {
   if (!activeChatId || activeChatId !== chatId) {
     setActiveChatId(chatId);
   }
 };
 return (
 <FeatureRouteGuard featureId="Helpdesk Chatbot">
 <div className="min-h-screen bg-background">
 <Sidebar
        isOpen={isSidebarOpen}
        resizable
        onSidebarWidthChange={onResizeDrag}
        onSidebarResizeEnd={onResizeEnd}
        onNewChat={handleNewChat}
        onChatSelect={handleChatSelect}
        activeChatId={activeChatId}
        showchats={false}
        showSearch={false}
        showNewChatButton={true}
        showImportButton={false}
        showTabs={false}
        showUserProfile={true}
        section="Helpdesk Chat"
      />
 <Header
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={toggleSidebar}
        isScrolledDown={isScrolledDown}
      />
 <main
        className={cn(
          "transition-all duration-300",
          isScrolledDown ? "pt-0" : "pt-[120px] sm:pt-[140px] lg:pt-[160px]",
          isSidebarOpen ? "sm:ml-[var(--sidebar-width)]" : "ml-0"
        )}
 >
 <HelpdeskChatBot
          chatId={activeChatId || undefined}
          onChatChange={handleChatChange}
          onScrollChange={setIsScrolledDown}
          isSidebarOpen={isSidebarOpen}
        />
 </main>
 </div>
 </FeatureRouteGuard>
  );
}