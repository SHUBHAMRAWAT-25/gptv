/**
 * Custom middleware to handle file uploads with increased size limits.
 * Import this from middleware.ts when that file is added.
 */

import { NextRequest, NextResponse } from "next/server";

const MAX_UPLOAD_SIZE = 500 * 1024 * 1024; // 500MB

export function handleFileUpload(request: NextRequest): NextResponse {
  const url = request.nextUrl.pathname;
  const isUploadRequest =
    url.includes("/api/upload") || url.includes("/infra/uploadfile");

  if (request.method === "POST" && isUploadRequest) {
    const contentLength = request.headers.get("content-length");
    if (contentLength && parseInt(contentLength, 10) > MAX_UPLOAD_SIZE) {
      return NextResponse.json(
        {
          success: false,
          error_code: "FILE_TOO_LARGE",
          message:
            "File size exceeds maximum allowed size of 500MB. Please upload a smaller file.",
        },
        { status: 413 }
      );
    }

    const response = NextResponse.next();
    response.headers.set("Content-Type", "application/json");
    response.headers.set("Accept", "application/json");
    return response;
  }

  return NextResponse.next();
}

export default handleFileUpload;
