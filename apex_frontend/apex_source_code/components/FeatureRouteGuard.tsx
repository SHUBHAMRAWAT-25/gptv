"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { getFeatureAccess, isFeatureAllowedById } from "@/lib/auth/idam-feature-access";

type FeatureRouteGuardProps = {
  featureId: string;
  children: React.ReactNode;
};

export function FeatureRouteGuard({ featureId, children }: FeatureRouteGuardProps) {
  const [ready, setReady] = useState(false);
  const [allowed, setAllowed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const ctx = await getFeatureAccess();
      if (cancelled) return;
      setAllowed(isFeatureAllowedById(featureId, ctx));
      setReady(true);
    })();
    return () => {
      cancelled = true;
    };
  }, [featureId]);

  if (!ready) {
    return (
      <div className="min-h-[40vh] flex items-center justify-center text-muted-foreground text-sm">
        Checking access…
      </div>
    );
  }

  if (!allowed) {
    return (
      <div className="min-h-[50vh] flex flex-col items-center justify-center gap-4 px-6 text-center">
        <p className="text-lg font-medium text-foreground">You do not have access to this application.</p>
        <p className="text-sm text-muted-foreground max-w-md">
          If you believe this is a mistake, contact your administrator. NSE GPT and Document Parser remain available from the home experience.
        </p>
        <Link href="/" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
          Back to home
        </Link>
      </div>
    );
  }

  return <>{children}</>;
}
