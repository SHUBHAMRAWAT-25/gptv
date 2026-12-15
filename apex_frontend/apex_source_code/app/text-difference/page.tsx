"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { TextDifferenceViewer } from "@/components/TextDifferenceViewer";
import { cn } from "@/lib/utils";
import { X } from "lucide-react";

export default function TextDifferencePage() {
  const router = useRouter();
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [isScrolledDown, setIsScrolledDown] = useState(false);

  // Close sidebar by default on mobile screens
  useEffect(() => {
    if (window.innerWidth < 768) {
      setIsSidebarOpen(false);
    }
  }, []);

  const handleClose = () => {
    router.push("/");
  };

  return (
    <div className="min-h-screen bg-background">
      {/* Mobile backdrop — tap to close sidebar */}
      {isSidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/40 sm:hidden"
          onClick={() => setIsSidebarOpen(false)}
        />
      )}
      <Sidebar
        isOpen={isSidebarOpen}
        onNewChat={() => router.push("/")}
        onChatSelect={() => {}}
        activeChatId={null}
        showchats={true}
        section="Chat"
      />
      <Header
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)}
        isScrolledDown={isScrolledDown}
      />
      <main
        className={cn(
          "transition-all duration-300 min-w-0",
          isScrolledDown ? "pt-0" : "pt-[var(--header-offset)]",
          isSidebarOpen ? "sm:ml-[var(--sidebar-width)]" : "ml-0"
        )}
      >
        <div className="w-full content-container py-4 min-w-0">
          <div className="flex flex-wrap justify-between items-center gap-2 mb-4 min-w-0">
            <h1 className="text-xl sm:text-2xl font-bold text-[#16124a] dark:text-gray-100 break-words min-w-0">Text Difference</h1>
            <button
              onClick={handleClose}
              className="px-4 py-2 bg-gray-200 dark:bg-gray-700 rounded-lg hover:bg-gray-300 dark:hover:bg-gray-600 transition-colors"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="rounded-2xl border border-gray-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-lg dark:shadow-none overflow-hidden">
            <TextDifferenceViewer />
          </div>
        </div>
      </main>
    </div>
  );
}
