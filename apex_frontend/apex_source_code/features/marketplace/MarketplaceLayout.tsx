"use client";

import { useEffect, useState, useRef } from "react";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { Button } from "@/components/ui/button";
import { Upload, Download, ChevronDown } from "lucide-react";
import { ShieldIcon } from "@/components/IconComponents";
import { cn } from "@/lib/utils";
import { getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { MarketplaceUploadModal } from "@/features/marketplace/MarketplaceUploadModal";
import { MarketplaceSkillUploadModal } from "@/features/marketplace/MarketplaceSkillUploadModal";

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: string;
}

interface MarketplaceLayoutProps {
  children: React.ReactNode;
  isScrolledDown?: boolean;
}

export function MarketplaceLayout({ children, isScrolledDown = false }: MarketplaceLayoutProps) {
  const router = useRouter();
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [mainRef, setMainRef] = useState<HTMLElement | null>(null);
  const [loginId, setLoginId] = useState<string>("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [showSkillUploadModal, setShowSkillUploadModal] = useState(false);
  const [showUploadDropdown, setShowUploadDropdown] = useState(false);
  const uploadDropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    const fetchUserRole = async () => {
      const userId = await getLoginId();
      const userIdStr = typeof userId === "string" ? userId : "";
      setLoginId(userIdStr);

      if (!userIdStr) {
        setIsAdmin(false);
        return;
      }

      try {
        const sid = encodeURIComponent(getSessionId());
        const res = await fetch(
          `/api/agents-marketplace/user/role?login_id=${encodeURIComponent(userIdStr)}&session_id=${sid}`
        );
        if (res.ok) {
          const data = await res.json();
          // Admin Panel is visible to both admins and superadmins
          setIsAdmin(data.is_admin === true);
        }
      } catch (e) {
        console.error("Failed to fetch user role:", e);
      }
    };

    fetchUserRole();
  }, []);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (uploadDropdownRef.current && !uploadDropdownRef.current.contains(event.target as HTMLElement)) {
        setShowUploadDropdown(false);
      }
    };

    if (showUploadDropdown) {
      document.addEventListener("mousedown", handleClickOutside);
    } else {
      document.removeEventListener("mousedown", handleClickOutside);
    }

    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, [showUploadDropdown]);

  return (
    <div className="min-h-screen bg-background">
      <Sidebar isOpen={isSidebarOpen} showchats={true} />
      <Header
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)}
        isScrolledDown={isScrolledDown}
      />
      <main
        ref={(node) => setMainRef(node)}
        className={cn(
          "transition-all duration-300",
          isScrolledDown ? "pt-0" : "pt-[120px] sm:pt-[140px] lg:pt-[160px]",
          isSidebarOpen ? "sm:ml-[280px]" : "ml-0"
        )}
      >
        {/* Persistent Marketplace Header */}
        <div className="bg-card border-b border-border sticky top-0 z-20 backdrop-blur-sm">
          <div className="p-6">
            <div className="flex items-center justify-between">
              <div>
                <h1 className="text-3xl font-bold text-foreground">Marketplace</h1>
                <p className="text-muted-foreground text-sm">
                  Discover and use approved AI agent workflows
                </p>
              </div>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => {
                    const sampleYaml = `name: Sample Agent
 description: A sample agent to demonstrate the YAML structure
 customModes:
   - slug: testing
     name: Unit_Testing
     roleDefinition: >-
       Automated JUnit 5 & Mockito test orchestrator for Java. Strictly enforces Java-only testing with 4-step pipeline: Inventory → Gap Analysis → Atomic Generation → Self-Healing. Generates atomic tests with 3+ scenarios per method (Happy Path, Boundary, Failure). Requires user confirmation before execution.
     whenToUse: Use for writing, refactoring, or automating unit testing for Java files. Ideal for generating robust JUnit 5 tests, implementing Mockito mocks, achieving 100% method coverage, and automatically self-healing failing test suites.
     description: Automated JUnit 5 & Mockito test orchestrator for Java codebases.
     customInstructions: >-
       1. Strict Language Enforcement: Immediately inspect target files. If files do not end in .java, abort with: "Error: JUnit_Testing mode is strictly configured for Java codebases only. Please switch modes for other languages."

       2. The 4-Step Execution Pipeline: Inventory (map methods), Gap Analysis (compare against tests), Atomic Generation (process one method at a time), Verification (self-healing via mvn test-compile).

       3. Context Sharding: Load only Class Name, Fields, Constructor (Core), Target method (Target), and external dependency signatures (Mock).

       4. Advanced JUnit & Mockito: Identify mocks first, use @BeforeEach/@AfterEach, use @ParameterizedTest for multiple inputs.

       5. Mandatory Edge Cases: Generate at least 3 tests per method (Happy Path, Boundary, Failure).

       6. Mandatory Execution Plan Disclosure: Output Target Summary, Coverage Gap, Mocking Strategy, and Pipeline explanation. Pause for user confirmation before proceeding.
     groups:
       - read
       - edit
       - command
     source: project;`;

                    const blob = new Blob([sampleYaml], { type: 'application/x-yaml' });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = 'sample_agent.yaml';
                    document.body.appendChild(a);
                    a.click();
                    document.body.removeChild(a);
                    URL.revokeObjectURL(url);
                  }}
                  className="flex items-center gap-2"
                >
                  <Download className="h-4 w-4" />
                  Download Sample YML
                </Button>

                {/* Upload Dropdown */}
                <div className="relative" ref={uploadDropdownRef}>
                  <Button
                    variant="outline"
                    onClick={() => setShowUploadDropdown(!showUploadDropdown)}
                    className="flex items-center gap-2"
                  >
                    <Upload className="h-4 w-4" />
                    Upload
                    <ChevronDown className="h-4 w-4 ml-1" />
                  </Button>

                  {showUploadDropdown && (
                    <div className="absolute right-0 mt-2 w-48 bg-popover border border-border rounded-md shadow-lg z-50">
                      <button
                        type="button"
                        onClick={() => {
                          setShowUploadModal(true);
                          setShowUploadDropdown(false);
                        }}
                        className="w-full px-4 py-2 text-sm text-foreground hover:bg-accent flex items-center gap-2"
                      >
                        <Upload className="h-3.5 w-3.5" />
                        Upload Agent
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setShowSkillUploadModal(true);
                          setShowUploadDropdown(false);
                        }}
                        className="w-full px-4 py-2 text-sm text-foreground hover:bg-accent flex items-center gap-2"
                      >
                        <Upload className="h-3.5 w-3.5" />
                        Upload Skill
                      </button>
                    </div>
                  )}
                </div>

                {isAdmin && (
                  <Button
                    variant="outline"
                    onClick={() => router.push("/marketplace/admin")}
                    className="flex items-center gap-2 bg-purple-50 dark:bg-purple-900/20 border-purple-200 dark:border-purple-800 hover:bg-purple-100 dark:hover:bg-purple-900/30"
                  >
                    <ShieldIcon className="h-4 w-4" />
                    Admin Panel
                  </Button>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Upload Modal */}
        <MarketplaceUploadModal
          isOpen={showUploadModal}
          onClose={() => setShowUploadModal(false)}
          onSuccess={() => {
            // Optionally: refresh agents list or show notification
            setShowUploadModal(false);
          }}
        />

        {/* Skill Upload Modal */}
        <MarketplaceSkillUploadModal
          isOpen={showSkillUploadModal}
          onClose={() => setShowSkillUploadModal(false)}
          onSuccess={() => {
            // Optionally: refresh agents list or show notification
            setShowSkillUploadModal(false);
          }}
        />

        {/* Page Content */}
        <div className="p-6">
          {children}
        </div>
      </main>
    </div>
  );
}
