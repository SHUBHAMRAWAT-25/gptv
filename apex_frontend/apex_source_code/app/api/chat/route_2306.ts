import { NextRequest, NextResponse } from 'next/server';
import { API_PATHS, DEFAULT_LOGIN_ID, NULL_SESSION_UUID } from '@/lib/constants/constants';
import { randomUUID } from 'crypto';
import { requireJWT, getJWTFromRequest } from '@/lib/jwt-middleware';
import { sanitizeForLogging } from '@/lib/api-client';
import { resolveApexBackendBaseUrl, resolveHelpdeskBaseUrl } from '@/lib/backend-url';
import { chatRateLimiter, withTrafficControl, createHighTrafficResponse } from '@/lib/traffic-control';
import { createUserFriendlyErrorResponse, sanitizeErrorForUser } from '@/lib/error-handler';

export const dynamic = 'force-dynamic';
export const maxDuration = 600;

function sanitizeErrorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message
      .replace(/[<>\"'&"]/g, '')
      .substring(0, 500);
  }
  return "Internal Server Error"
}
export async function POST(request: NextRequest) {
  // Apply traffic control
  return withTrafficControl(request, async () => {
    // Log incoming request at the start
    console.log("[API REQUEST] /api/chat", {
      method: 'POST',
      url: request.url,
      headers: {
        'authorization': request.headers.get('authorization') ? 'Bearer ***' : null,
        'content-type': request.headers.get('content-type'),
      },
    });

    try {
    // Validate JWT token
    const jwtError = await requireJWT(request);
    if (jwtError) {
      console.log("[API RESPONSE] /api/chat", {
        status: jwtError.status,
        error: "JWT validation failed",
      });
      return jwtError;
    }

    // Get JWT token for forwarding to backend
    const jwtToken = await getJWTFromRequest(request);

    const body = await request.json();
    const {
      messageText,
      conversationId,
      context,
      hint,
      loginId,
      sessionId,
      files,
      usecase,
      tool_id,
      department_qa,
      document_qa,
      qa_schemas,
      mode,
      detailed,
    } = body;

    // Build the message object
    const message: any = {
      message_id: randomUUID(),
      text: messageText,
      role: "user",
      time_stamp: Date.now(),
    };

    // Include content_type and content_key only if files are attached
    if (files && Array.isArray(files) && files.length > 0) {
      // For now, we'll use the first file's information
      // If multiple files are supported, this may need to be adjusted
      const file = files[0];
      message.content_type = file.content_type || "document";
      message.content_key = {
        login_id: loginId || DEFAULT_LOGIN_ID,
        session_id: sessionId || NULL_SESSION_UUID,
        usecase: usecase || "conversation",
        filename: file.filename || file.name || "",
      };

    } else {
      console.log("No file attachment - content_type and content_key will be omitted");
    }

    // Build the request payload
    const instruction = {
      login_id: loginId || DEFAULT_LOGIN_ID,
      session_id: sessionId || NULL_SESSION_UUID,
      message: message,
      context: context || null,
      hint: hint || null,
    };

    // {
    //   user : string,
    //   tool_id: stringify,
    //   message: string,
    //   chat_id: String,
    //   files: ['fileId1', 'fileId2'],
    //   action: 'string',
    //   metadat: {}
    // }

    // Log the final instruction object that will be sent to backend
    // Sanitize message text to prevent log injection
    const sanitizedInstruction = {
      ...instruction,
      message: {
        ...instruction.message,
        text: sanitizeForLogging(instruction.message.text)
      }
    };

    const flatHeaders: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    if (jwtToken) {
      flatHeaders['Authorization'] = `Bearer ${jwtToken}`;
    }

    const modifiedAction = hint;

    // Determine which backend URL to use based on tool_id
    const isHelpdesk = tool_id === 'helpdesk_qa';
    // Route to helpdesk backend for helpdesk queries, otherwise use main Apex backend
    const helpdeskBaseUrl = resolveHelpdeskBaseUrl();
    const backendUrl = isHelpdesk ? `${helpdeskBaseUrl}/api/chat` : API_PATHS.chat;
    const streamBase = isHelpdesk ? helpdeskBaseUrl : resolveApexBackendBaseUrl();

    console.log("[API REQUEST] /api/chat -> Apex backend", {
      method: 'POST',
      url: backendUrl,
      headers: { ...flatHeaders, Authorization: jwtToken ? "Bearer ***" : undefined },
      body: sanitizedInstruction,
    });

    // Apex FileStore is keyed by session_id; must match POST /api/upload form field sessionId

    // const backendPayload = JSON.stringify({
    //   user: loginId,
    //   tool_id: tool_id,
    //   message: message.text,
    //   message_id: message.message_id,
    //   session_id: sessionId ?? conversationId,
    //   chat_id: conversationId,
    //   files: context,
    //   action: modifiedAction,
    //   department_qa: department_qa,
    //   document_qa: document_qa,
    //   qa_schemas: qa_schemas,
    //   metadata: {},
    //   mode: mode || 'chat',
    //   detailed: detailed === true,
    // });
    // Build filters from department_qa and document_qa for helpdesk API
    // The helpdesk API expects either filters with doc_names or department_qa/document_qa
    // We'll build the filters object from department_qa if provided
    let filters: { doc_names?: string[] } | undefined = undefined;
    
    if (department_qa && department_qa.length > 0 && !department_qa.includes('all')) {
      // Map department labels to circular IDs
      const departmentMap: Record<string, string[]> = {
        'Member Service Department': ['CMTR67774', 'FAOP67775', 'CD67722', 'COM67724', 'MSD67754', 'MSD67755', 'MSD67674', 'MSD67677', 'MSD67753', 'MSD67795', 'MSD67731', 'MSD67756'],
        'Surveillance': ['SURV67801'],
        'Member Compliance': ['COMP67776'],
        'Investor Service': ['ISC67779', 'ISC67777'],
        'Inspection': ['INSP67804'],
        'NSE Clearing': ['CMPT67751', 'CMPT67750', 'CD67752', 'COM67788', 'DS67767', 'MFSS67766', 'CMPT67763', 'CMPL67806'],
        'Mutual Fund': ['NSE_MF_Invest_User_Manual_20260319171800', 'NSE_INVEST_API_FAQ_310725', 'MFSS71454', 'NSE_INVEST_WEB_MOST_FREQUENT_FAQ_10022026_20260213175749', 'NSE_INVEST_WEB_FAQ_10022026_20260213175838'],
      };
      
      const circularIds: string[] = [];
      for (const dept of department_qa) {
        if (departmentMap[dept]) {
          circularIds.push(...departmentMap[dept]);
        }
      }
      
      if (circularIds.length > 0) {
        filters = { doc_names: circularIds };
      }
    }
    
    // Build the correct payload for helpdesk backend
    let backendPayload;
    if (isHelpdesk) {
      // Helpdesk backend expects 'query' field, not 'message'
      backendPayload = JSON.stringify({
        query: message.text,
        session_id: sessionId ?? conversationId,
        filters: filters,
        department_qa: department_qa,
        document_qa: document_qa,
        qa_schemas: qa_schemas,
      });
    } else {
      // Main Apex backend expects different format
      backendPayload = JSON.stringify({
        user: loginId || DEFAULT_LOGIN_ID,
        tool_id: tool_id || "chatbot",
        message: message.text,
        session_id: sessionId ?? conversationId,
        chat_id: conversationId,
        files: context,
        action: modifiedAction,
        department_qa: department_qa,
        document_qa: document_qa,
        qa_schemas: qa_schemas,
        mode: mode || "chat",
        detailed: detailed === true,
      });
    }
    

    console.log("[API REQUEST] /api/chat -> Backend URL", { backendUrl });

    let postRes;
    try {
      postRes = await fetch(backendUrl, {
        method: 'POST',
        headers: flatHeaders,
        body: backendPayload,
        cache: 'no-store',
      });
    } catch (fetchError) {
      console.error('[API ERROR] /api/chat -> Backend fetch failed', fetchError);
      // Return a proper error response instead of showing "high traffic" message
      return NextResponse.json(
        {
          success: false,
          message: 'Service temporarily unavailable. Please try again later.'
        },
        {
          status: 503,
          headers: {
            'X-Backend-Status': 'unavailable',
            'Retry-After': '30'
          }
        }
      );
    }

    console.log("[API RESPONSE] /api/chat -> Backend response", {
      status: postRes.status,
      statusText: postRes.statusText,
      headers: {
        'content-type': postRes.headers.get('content-type'),
      },
    });

    const postCt = postRes.headers.get('content-type') || '';

    // Helpdesk backend returns a complete JSON response, not streaming
    if (isHelpdesk && postCt.includes('application/json') && postRes.ok) {
      const result = await postRes.json();
      console.log('[API RESPONSE] /api/chat -> helpdesk JSON response, converting to SSE');

      // Convert JSON response to SSE format for frontend compatibility
      const padding = "event: keepalive\ndata: {}\n\n: " + " ".repeat(4096) + "\n\n";
      const content = `event: start\ndata: {}\n\nevent: answer\ndata: ${JSON.stringify({ content: result.answer })}\n\nevent: followup\ndata: ${JSON.stringify({ questions: [] })}\n\nevent: done\ndata: {}\n\n`;

      return new Response(padding + content, {
        headers: {
          'Content-Type': 'text/event-stream',
          'Cache-Control': 'no-cache, no-transform',
          'Connection': 'keep-alive',
          'X-Accel-Buffering': 'no',
        },
      });
    }

    /** Async chat: POST returns JSON { request_id } and tokens arrive on GET /chat/stream/{id}. */
    if (postCt.includes('application/json')) {
      const payload = (await postRes.json()) as {
        request_id?: string;
        status?: string;
        message?: string;
      };
      if (!postRes.ok) {
        return NextResponse.json(payload, { status: postRes.status });
      }
      const rid = payload.request_id;
      if (typeof rid === 'string' && rid.length > 0) {
        const streamUrl = `${streamBase}/chat/stream/${encodeURIComponent(rid)}`;
        const streamHeaders: Record<string, string> = {};
        if (jwtToken) {
          streamHeaders.Authorization = `Bearer ${jwtToken}`;
        }
        const sseRes = await fetch(streamUrl, {
          method: 'GET',
          headers: streamHeaders,
          cache: 'no-store',
        });
        if (!sseRes.ok || !sseRes.body) {
          const errText = await sseRes.text().catch(() => '');
          console.error('[API RESPONSE] /api/chat stream subscribe failed', sseRes.status, errText.slice(0, 500));
          return NextResponse.json(
            {
              success: false,
              message: `Chat stream failed: ${sseRes.status} ${errText.slice(0, 800)}`,
            },
            { status: 502 }
          );
        }
        console.log('[API RESPONSE] /api/chat -> bridging SSE', { request_id: rid });

        // Add 4KB padding to force Akamai to flush its buffers immediately.
        // We prepend a dummy 'keepalive' event first so the frontend's auto-format detector
        // correctly classifies the stream as SSE instead of falling back to raw plain text.
        const padding = "event: keepalive\ndata: {}\n\n: " + " ".repeat(4096) + "\n\n";

        const transformStream = new TransformStream({
          start(controller) {
            controller.enqueue(new TextEncoder().encode(padding));
          },
          transform(chunk, controller) {
            controller.enqueue(chunk);
          }
        });

        return new Response(sseRes.body.pipeThrough(transformStream), {
          headers: {
            'Content-Type': 'text/event-stream',
            'Cache-Control': 'no-cache, no-transform',
            'Connection': 'keep-alive',
            'X-Accel-Buffering': 'no',
          },
        });
      }
      return NextResponse.json(
        {
          success: false,
          message: payload.message || 'Backend returned JSON without request_id.',
        },
        { status: 502 }
      );
    }

    if (!postRes.ok || !postRes.body) {
      const errText = await postRes.text().catch(() => '');
      const errData = errText ? JSON.parse(errText) : null;
      console.error('[API RESPONSE] /api/chat backend error', postRes.status, errText.slice(0, 800));

      // Check if the error contains the high traffic message (case insensitive)
      const errTextLower = errText.toLowerCase();
      if (errTextLower.includes('high traffic') || errTextLower.includes('service busy')) {
        // Return a proper error response instead of passing through the high traffic message
        return createUserFriendlyErrorResponse(
          sanitizeErrorForUser(errText),
          503,
          `Chat API error: ${postRes.status} ${errText.slice(0, 500)}`,
          errData?.request_id
        );
      }

      // Return user-friendly message with technical details in headers
      return createUserFriendlyErrorResponse(
        sanitizeErrorForUser(errText),
        postRes.status >= 400 ? postRes.status : 502,
        `Chat API error: ${postRes.status} ${errText.slice(0, 500)}`,
        errData?.request_id
      );
    }

    console.log('[API RESPONSE] /api/chat -> legacy direct SSE from POST');

    // Add 4KB padding to force Akamai to flush its buffers immediately.
    // We prepend a dummy 'keepalive' event first so the frontend's auto-format detector
    // correctly classifies the stream as SSE instead of falling back to raw plain text.
    const padding = "event: keepalive\ndata: {}\n\n: " + " ".repeat(4096) + "\n\n";
    const transformStream = new TransformStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(padding));
      },
      transform(chunk, controller) {
        controller.enqueue(chunk);
      }
    });

    return new Response(postRes.body.pipeThrough(transformStream), {
      headers: {
        'Content-Type': postRes.headers.get('Content-Type') || 'text/event-stream',
        'Cache-Control': 'no-cache, no-transform',
        'Connection': 'keep-alive',
        'X-Accel-Buffering': 'no',
      },
    });
  } catch (error) {
    console.error('[API ERROR] /api/chat', error);
    const sanitizemessage = sanitizeErrorMessage(error);
    console.log('[API RESPONSE] /api/chat', {
      status: 500,
      error: sanitizemessage,
    });
    return NextResponse.json(
      { success: false, message: sanitizemessage },
      { status: 500 }
    );
  }
});
}
