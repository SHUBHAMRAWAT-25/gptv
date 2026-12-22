"use client";

import { useEffect, useState } from "react";
import { Sidebar } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { DocumentParser } from "@/features/document-parser/DocumentParser";
import { cn } from "@/lib/utils";
import { logClientAudit } from "@/lib/api/audit-client";

export default function DocumentParserPage() {
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [resetSignal, setResetSignal] = useState(0);

  useEffect(() => {
    void logClientAudit("page_document_parser");
    // small screens start with the sidebar closed (after mount, so server and client render the same)
    const t = setTimeout(() => {
      if (window.innerWidth < 768) setIsSidebarOpen(false);
    }, 0);
    return () => clearTimeout(t);
  }, []);

  return (
    <div className="min-h-[100dvh] overflow-x-hidden bg-background">
      {isSidebarOpen && (
        <div className="fixed inset-0 z-30 bg-black/40 sm:hidden" onClick={() => setIsSidebarOpen(false)} />
      )}
      <Sidebar
        isOpen={isSidebarOpen}
        section="Document Parser"
        showchats={false}
        showTabs={false}
        showSearch={false}
        showImportButton={false}
        showChatList={false}
        onNewChat={() => setResetSignal((n) => n + 1)} // remounts the parser: clears the form and stops any job
      />
      <Header isSidebarOpen={isSidebarOpen} onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)} />
      <main
        className={cn(
          "transition-all duration-300 pt-[var(--header-offset)] min-w-0",
          isSidebarOpen ? "sm:ml-[var(--sidebar-width)]" : "ml-0",
        )}
      >
        <div className="w-full px-4 sm:px-6 min-w-0">
          <DocumentParser key={resetSignal} onReset={() => setResetSignal((n) => n + 1)} />
        </div>
      </main>
    </div>
  );
}
