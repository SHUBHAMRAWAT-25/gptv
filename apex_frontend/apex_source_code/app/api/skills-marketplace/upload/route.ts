import { NextRequest, NextResponse } from "next/server";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { backendAuthHeaders, forwardJson } from "@/lib/api/proxy";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function POST(req: NextRequest) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    // Get query parameters
    const searchParams = req.nextUrl.searchParams;
    const loginId = searchParams.get("loginId");
    const sessionId = searchParams.get("sessionId");

    // Get form data
    const formData = await req.formData();
    const file = formData.get("markdown_file") as File;
    const name = formData.get("name") as string;
    const description = formData.get("description") as string;
    const category = formData.get("category") as string;
    const tags = formData.get("tags") as string;

    // Validation
    if (!file || !loginId || !sessionId || !name || !description || !category) {
      return NextResponse.json(
        {
          detail: [
            !name && { type: "missing", loc: ["form", "name"], msg: "Field required" },
            !description && { type: "missing", loc: ["form", "description"], msg: "Field required" },
            !category && { type: "missing", loc: ["form", "category"], msg: "Field required" },
            !file && { type: "missing", loc: ["form", "markdown_file"], msg: "Field required" },
          ].filter(Boolean)
        },
        { status: 422 }
      );
    }

    const headers = await backendAuthHeaders(req);

    const backendFormData = new FormData();
    backendFormData.append("markdown_file", file);
    backendFormData.append("name", name);
    backendFormData.append("description", description);
    backendFormData.append("category", category);
    backendFormData.append("tags", tags || "");

    return await forwardJson(
      `${BACKEND_URL}/marketplace/skills/upload?login_id=${encodeURIComponent(loginId)}&session_id=${encodeURIComponent(sessionId)}`,
      {
        method: "POST",
        headers,
        body: backendFormData,
      }, "SKILLS_MARKETPLACE_UPLOAD_POST");
  } catch (error) {
    console.error("[SKILLS_MARKETPLACE_UPLOAD_POST]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}