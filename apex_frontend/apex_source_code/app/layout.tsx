import type { Metadata } from "next";
import "./globals.css";
import "./temporary-chat.css";
import { Providers } from "./providers";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { TemporaryChatProvider } from "@/context/TemporaryChatContext";

export const metadata: Metadata = {
  title: "NSE GPT",
  description: "The power of AI at your service - Tame the knowledge!",
  icons: {
    icon: "/icon.svg",
  },
};

export const viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 5,
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body>
        <ErrorBoundary>
          <Providers>
            <TemporaryChatProvider>
              {children}
            </TemporaryChatProvider>
          </Providers>
        </ErrorBoundary>
      </body>
    </html>
  );
}
