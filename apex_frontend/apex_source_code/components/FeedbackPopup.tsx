"use client";

import { useState, useEffect } from "react";
import { X } from "lucide-react";
import { useTheme } from "next-themes";
import Image from "next/image";

interface FeedbackPopupProps {
  onClose: () => void;
}

export function FeedbackPopup({ onClose }: FeedbackPopupProps) {
  const { theme } = useTheme();
  const [mounted, setMounted] = useState<boolean>(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const handleOverlayClick = (e: React.MouseEvent) => {
    // Prevent closing when clicking on the modal itself
    if (e.target === e.currentTarget) {
      onClose();
    }
  };

  return (
    <div
      className="fixed inset-0 z-[1020] flex items-center justify-center bg-black/65 p-5 animate-in fade-in duration-300"
      onClick={handleOverlayClick}
    >
      <div
        className="bg-background rounded-3xl p-8 text-center w-full max-w-[400px] shadow-2xl animate-in zoom-in-95 duration-400 relative"
        style={{
          boxShadow: '0 40px 100px rgba(8,14,36,0.3)',
        }}
      >
        {/* Close button in top-right corner */}
        <button
          onClick={onClose}
          className="absolute top-4 right-4 text-muted-foreground hover:text-foreground transition-colors"
          aria-label="Close feedback popup"
        >
          <X size={20} />
        </button>

        {mounted ? (
          <div className="w-19 h-19 rounded-full bg-green-50 dark:bg-green-900/20 border-2 border-green-300 dark:border-green-700 flex items-center justify-center mx-auto mb-6 p-2">
            <Image
              src={theme === "dark" ? "/images/Apex Logos/Logo dark Mode V1.svg" : "/images/Apex Logos/Logo Light Mode.svg"}
              alt="APEX Logo"
              width={60}
              height={60}
              className="object-contain"
            />
          </div>
        ) : (
          <div className="w-19 h-19 rounded-full bg-green-50 dark:bg-green-900/20 border-2 border-green-300 dark:border-green-700 flex items-center justify-center text-4xl mx-auto mb-6">
            ✅
          </div>
        )}

        <h3 className="text-2xl font-extrabold text-foreground mb-2.5">
          Thank You for Trying APEX!
        </h3>
        <p className="text-sm text-muted-foreground leading-relaxed mb-7">
          Start chatting with the APEX AI agent. We value your feedback on every response to continuously improve our service.
        </p>
        
        <button
          onClick={onClose}
          className="w-full bg-primary text-primary-foreground border-none rounded-xl py-3.5 text-base font-bold cursor-pointer hover:opacity-90 transition-opacity shadow-lg"
          style={{
            boxShadow: '0 6px 20px rgba(99,102,241,0.4)'
          }}
        >
          Start Using APEX →
        </button>
      </div>
    </div>
  );
}