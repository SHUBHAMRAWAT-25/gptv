"use client";

import { useEffect, useState } from "react";
import { MyUpdateRequestsPage } from "@/features/marketplace/MyUpdateRequestsPage";
import { getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { NSELoader } from "@/components/NSELoader";

export default function MyRequestsPage() {
  const [loginId, setLoginId] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetchLoginId = async () => {
      const id = await getLoginId();
      setLoginId(typeof id === "string" ? id : "");
      setLoading(false);
    };
    fetchLoginId();
  }, []);

  if (loading) {
    return <NSELoader label="Loading your requests..." />;
  }

  return (
    <div className="min-h-screen bg-background">
      <div className="container max-w-4xl mx-auto py-8">
        <MyUpdateRequestsPage loginId={loginId} sessionId={getSessionId()} />
      </div>
    </div>
  );
}
