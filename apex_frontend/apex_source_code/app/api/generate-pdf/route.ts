/**
 * PDF Generation API Endpoint
 *
 * This endpoint generates a PDF from markdown content by calling the FastAPI backend.
 * The backend uses ReportLab for proper markdown-to-PDF conversion with formatting.
 */

import { NextResponse } from 'next/server';
import { NextRequest } from 'next/server';
import { getJWTFromRequest } from '@/lib/auth/jwt-middleware';
import { jwtApiBypassEnabled } from '@/lib/config/app-security-config';

// TypeScript type definitions for global objects
declare const JSON: {
  stringify(value: any): string;
  parse(text: string, reviver?: (key: string, value: any) => any): any;
};

type Record<K extends keyof any, T> = {
  [key in K]: T;
};

const BACKEND_API_URL = process.env.BACKEND_API_URL || 'http://localhost:5001';

export async function POST(request: NextRequest) {
  try {
    const { content, filename: customFilename, title: customTitle } = await request.json();

    if (!content) {
      return NextResponse.json(
        { error: 'Content is required' },
        { status: 400 }
      );
    }

    // Get JWT token from the incoming request for forwarding to backend
    const jwtToken = await getJWTFromRequest(request);

    // Build headers with JWT token
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken}`;
    }

    console.log('[PDF API] Calling backend:', `${BACKEND_API_URL}/generate-pdf`);
    console.log('[PDF API] JWT present:', !!jwtToken);

    // Call the FastAPI backend's /generate-pdf endpoint
    const backendResponse = await fetch(`${BACKEND_API_URL}/generate-pdf`, {
      method: 'POST',
      headers: headers,
      body: JSON.stringify({
        content: content,
        title: customTitle,
        filename: customFilename,
      }),
    });

    console.log('[PDF API] Backend response status:', backendResponse.status);

    // Check if response is JSON (error) or PDF
    const contentType = backendResponse.headers.get('content-type');
    console.log('[PDF API] Backend response content-type:', contentType);

    if (!backendResponse.ok) {
      let errorDetails = await backendResponse.text();
      console.error('[PDF API] Backend error:', errorDetails);

      // If backend returns JSON, parse it for better error message
      if (contentType && contentType.includes('application/json')) {
        try {
          const errorData = JSON.parse(errorDetails);
          errorDetails = errorData.error || errorData.message || errorDetails;
        } catch {
          // Keep original error text
        }
      } else if (contentType && contentType.includes('text/html')) {
        // If backend returns HTML (e.g., 404 page), extract meaningful error info
        // Check for common error patterns in HTML
        const errorMatch = errorDetails.match(/<title>([^<]+)<\/title>/i);
        if (errorMatch) {
          errorDetails = `Backend returned HTML error: ${errorMatch[1]}`;
        } else {
          errorDetails = 'Backend returned HTML error page - PDF service may be unavailable';
        }
      }

      return NextResponse.json(
        { error: 'Failed to generate PDF', details: errorDetails },
        { status: backendResponse.status }
      );
    }

    // Verify we got PDF content
    if (contentType && !contentType.includes('application/pdf')) {
      console.error('[PDF API] Expected PDF but got:', contentType);
      const errorDetails = await backendResponse.text();
      return NextResponse.json(
        { error: 'Backend returned non-PDF response', details: 'Expected application/pdf but got ' + (contentType || 'unknown') },
        { status: 500 }
      );
    }

    // Get the PDF bytes from the backend response
    const pdfBytes = await backendResponse.arrayBuffer();

    // Extract filename from backend's Content-Disposition header
    const contentDisposition = backendResponse.headers.get('Content-Disposition');
    let filename = customFilename || 'response.pdf';
    if (contentDisposition) {
      // Parse filename from Content-Disposition header: attachment; filename="filename.pdf"
      const filenameMatch = contentDisposition.match(/filename="([^"]+)"/);
      if (filenameMatch && filenameMatch[1]) {
        filename = filenameMatch[1];
      }
    }

    // Return the PDF bytes directly to the frontend
    return new NextResponse(Buffer.from(pdfBytes), {
      status: 200,
      headers: {
        'Content-Type': 'application/pdf',
        'Content-Disposition': `inline; filename="${filename}"`,
      },
    });

  } catch (error: unknown) {
    console.error('[PDF API] Error generating PDF:', error);
    const errorMessage = error instanceof Error ? (error as any).message : 'Unknown error occurred';
    return NextResponse.json(
      { error: 'Failed to generate PDF', details: errorMessage },
      { status: 500 }
    );
  }
}