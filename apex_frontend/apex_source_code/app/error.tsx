"use client";

import { useEffect } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { AlertCircle, RefreshCw } from "lucide-react";
import { toast } from "sonner";

interface ErrorProps {
  error: {
    message: string;
    digest?: string;
  };
  reset: () => void;
}

/**
 * Global error page for server-side errors
 * This page is displayed when a server-side error occurs in a route group
 */
export default function Error({ error, reset }: ErrorProps) {
  useEffect(() => {
    // Log the error to the console for debugging
    console.error("Global error caught:", error);

    // Determine error code for display
    let displayCode = 500;
    if (error.message && error.message.includes("feature")) {
      displayCode = 400;
    } else if (error.message && error.message.includes("401")) {
      displayCode = 401;
    } else if (error.message && error.message.includes("403")) {
      displayCode = 403;
    } else if (error.message && error.message.includes("404")) {
      displayCode = 404;
    } else if (error.message && error.message.includes("429")) {
      displayCode = 429;
    }

    // Show toast notification with user-friendly message and error code
    toast.error("We are currently experiencing heavy traffic. Please wait a moment and try again.", {
      description: `Error ${displayCode}: An unexpected error occurred on the server.`,
      duration: 5000,
    });
  }, [error]);

  const handleReset = () => {
    reset();
  };

  const handleReload = () => {
    window.location.reload();
  };

  // Determine error code for display
  let displayCode = 500;
  if (error.message && error.message.includes("feature")) {
    displayCode = 400;
  } else if (error.message && error.message.includes("401")) {
    displayCode = 401;
  } else if (error.message && error.message.includes("403")) {
    displayCode = 403;
  } else if (error.message && error.message.includes("404")) {
    displayCode = 404;
  } else if (error.message && error.message.includes("429")) {
    displayCode = 429;
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="flex flex-col items-center justify-center space-y-4">
          <div className="rounded-full bg-destructive/10 p-4">
            <AlertCircle className="h-12 w-12 text-destructive" />
          </div>
          <div className="text-center">
            <CardTitle className="text-2xl">Something went wrong</CardTitle>
            <p className="text-muted-foreground mt-2">
              We are currently experiencing heavy traffic. Please wait a moment and try again.
            </p>
          </div>
        </CardHeader>
        <CardContent className="flex flex-col items-center space-y-4">
          {error.digest && (
            <p className="text-xs text-muted-foreground font-mono">
              Error ID: {error.digest}
            </p>
          )}
          <p className="text-xs text-muted-foreground font-mono">
            Error Code: {displayCode}
          </p>
          <div className="flex gap-2 w-full">
            <Button onClick={handleReset} className="flex-1">
              <RefreshCw className="mr-2 h-4 w-4" />
              Try again
            </Button>
            <Button onClick={handleReload} variant="outline" className="flex-1">
              Reload page
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}