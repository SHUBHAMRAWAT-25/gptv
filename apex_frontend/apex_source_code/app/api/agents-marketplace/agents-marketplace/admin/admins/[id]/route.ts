import { NextRequest, NextResponse } from "next/server";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { backendAuthHeaders, forwardJsonOrError } from "@/lib/api/proxy";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function DELETE(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { id } = await params;
    const adminId = Number(id);

    if (!Number.isFinite(adminId) || adminId <= 0) {
      return NextResponse.json(
        { message: "Invalid admin id" },
        { status: 400 }
      );
    }

    const body = await req.json().catch(() => ({}));
    const loginId = body?.loginId;
    const sessionId = body?.sessionId;

    if (!loginId || !sessionId) {
      return NextResponse.json(
        { message: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    const headers = await backendAuthHeaders(req, "application/json");

    return await forwardJsonOrError(
      `${BACKEND_URL}/marketplace/admin/admins/${adminId}`,
      {
        method: "DELETE",
        headers,
        body: JSON.stringify({
          login_id: loginId,
          session_id: sessionId,
        }),
      }, { message: "Failed to delete admin" });
  } catch (error) {
    console.error("[MARKETPLACE_ADMIN_ADMINS_DELETE]", error);
    return NextResponse.json(
      { message: "Internal server error" },
      { status: 500 }
    );
  }
}
