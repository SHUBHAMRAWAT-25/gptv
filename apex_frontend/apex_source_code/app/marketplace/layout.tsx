"use client";

import { FeatureRouteGuard } from "@/components/FeatureRouteGuard";

export default function MarketplaceSectionLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <FeatureRouteGuard featureId="Marketplace">{children}</FeatureRouteGuard>;
}
