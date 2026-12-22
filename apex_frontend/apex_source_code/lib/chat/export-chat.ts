"use client";

// ─────────────────────────────────────────────────────────────────────────────
// Chat export — all heavy generation is server-side (/api/export).
// Client just fetches the blob and triggers a download.
// ─────────────────────────────────────────────────────────────────────────────

export type ExportFormat = "pdf" | "docx" | "markdown" | "html" | "xlsx" | "pptx";

export interface ExportMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ExportOptions {
  format: ExportFormat;
  messages: ExportMessage[];
  chatTitle?: string;
  timestamp?: Date;
}

// ── Filename helper (used for Markdown / HTML client-side blobs) ──────────────

export function generateExportFilename(
  chatTitle: string | undefined,
  format: ExportFormat,
  timestamp?: Date
): string {
  const ts = (timestamp ?? new Date())
    .toISOString()
    .slice(0, 19)
    .replace("T", "_")
    .replace(/:/g, "-");
  const safe = (chatTitle ?? "NSE_GPT_Chat")
    .replace(/[^\w\s-]/g, "")
    .trim()
    .replace(/\s+/g, "_")
    .slice(0, 50) || "NSE_GPT_Chat";
  const ext = format === "docx" ? "docx" : format === "markdown" ? "md" : format === "html" ? "html" : format;
  return `${safe}_${ts}.${ext}`;
}

// ── Trigger browser download from a Blob ──────────────────────────────────────

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

// ── Server-side export (PDF + DOCX) ──────────────────────────────────────────

async function exportViaServer(
  format: "pdf" | "docx",
  options: ExportOptions,
  filename: string
): Promise<void> {
  const res = await fetch("/api/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      format,
      messages: options.messages,
      chatTitle: options.chatTitle,
    }),
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: "Unknown error" }));
    throw new Error(err.error ?? `Export failed (${res.status})`);
  }

  const blob = await res.blob();
  downloadBlob(blob, filename);
}

// ── HTML builder (kept client-side — pure string, no libs needed) ─────────────

function buildConversationHTML(messages: ExportMessage[], chatTitle?: string): string {
  const esc = (s: string) =>
    s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  const mdToHTML = (md: string): string => {
    let h = esc(md);
    h = h.replace(/^#{6} (.+)$/gm, "<h6>$1</h6>")
         .replace(/^#{5} (.+)$/gm, "<h5>$1</h5>")
         .replace(/^#{4} (.+)$/gm, "<h4>$1</h4>")
         .replace(/^#{3} (.+)$/gm, "<h3>$1</h3>")
         .replace(/^#{2} (.+)$/gm, "<h2>$1</h2>")
         .replace(/^# (.+)$/gm, "<h1>$1</h1>")
         .replace(/```[\w]*\n([\s\S]*?)```/gm, "<pre><code>$1</code></pre>")
         .replace(/`([^`]+)`/g, "<code>$1</code>")
         .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
         .replace(/\*(.+?)\*/g, "<em>$1</em>")
         .replace(/\[(.+?)\]\((.+?)\)/g, '<a href="$2">$1</a>')
         .replace(/^&gt; (.+)$/gm, "<blockquote>$1</blockquote>")
         .replace(/^---+$/gm, "<hr/>")
         .replace(/(^[-*+] .+(\n|$))+/gm, m => `<ul>${m.trim().split("\n").map(l => `<li>${l.replace(/^[-*+] /, "")}</li>`).join("")}</ul>`)
         .replace(/(^\d+\. .+(\n|$))+/gm, m => `<ol>${m.trim().split("\n").map(l => `<li>${l.replace(/^\d+\. /, "")}</li>`).join("")}</ol>`)
         .replace(/\n{2,}/g, "</p><p>");
    return `<p>${h}</p>`;
  };

  const body = messages.map(m => `
    <div class="msg ${m.role}">
      <div class="label">${m.role === "user" ? "You" : "NSE GPT"}</div>
      <div class="body">${mdToHTML(m.content)}</div>
    </div>`).join("");

  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
    <title>${esc(chatTitle ?? "Chat Export")}</title>
    <style>
      *{box-sizing:border-box;margin:0;padding:0}
      body{font-family:'Segoe UI',Arial,sans-serif;font-size:13px;color:#1a1a2e;background:#fff;padding:32px}
      h1{font-size:22px;color:#312B8B;margin:14px 0 8px}h2{font-size:18px;color:#312B8B;margin:12px 0 6px}
      h3{font-size:15px;color:#4F46B8;margin:10px 0 5px}h4,h5,h6{font-size:13px;color:#4F46B8;margin:8px 0 4px}
      p{margin:6px 0;line-height:1.65}ul,ol{margin:6px 0 6px 22px}li{margin:3px 0;line-height:1.55}
      pre{background:#F3F4F6;border-radius:6px;padding:10px 12px;margin:8px 0;overflow:auto}
      code{font-family:'Courier New',monospace;font-size:12px;background:#F3F4F6;padding:1px 4px;border-radius:3px}
      pre code{background:transparent;padding:0}
      blockquote{border-left:3px solid #D1D5DB;padding-left:12px;color:#6B7280;font-style:italic;margin:8px 0}
      table{border-collapse:collapse;width:100%;margin:8px 0}
      th{background:#EDE9FE;font-weight:bold}th,td{border:1px solid #E5E7EB;padding:6px 10px;font-size:12px}
      hr{border:none;border-top:1px solid #E5E7EB;margin:10px 0}a{color:#4F46E5}
      .title{font-size:20px;font-weight:700;color:#312B8B;margin-bottom:20px;padding-bottom:10px;border-bottom:2px solid #EDE9FE}
      .msg{margin-bottom:18px}.label{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;margin-bottom:5px}
      .msg.user .label{color:#312B8B}.msg.assistant .label{color:#B45A1E}
      .body{background:#FAFAFA;border:1px solid #E5E7EB;border-radius:8px;padding:10px 14px}
      .msg.user .body{background:#F5F3FF;border-color:#DDD6FE}
    </style></head><body>
    ${chatTitle ? `<div class="title">${esc(chatTitle)}</div>` : ""}
    ${body}</body></html>`;
}

// ── Main export dispatcher ────────────────────────────────────────────────────

export async function exportChat(options: ExportOptions): Promise<void> {
  const filename = generateExportFilename(options.chatTitle, options.format, options.timestamp);

  switch (options.format) {
    case "pdf":
    case "docx":
      // Generated server-side — no browser bundle issues, no canvas size limits
      return exportViaServer(options.format, options, filename);

    case "markdown": {
      const md = options.messages
        .map(m => `## ${m.role === "user" ? "You" : "NSE GPT"}\n\n${m.content}`)
        .join("\n\n---\n\n");
      downloadBlob(new Blob([md], { type: "text/markdown" }), filename);
      break;
    }

    case "html": {
      const html = buildConversationHTML(options.messages, options.chatTitle);
      downloadBlob(new Blob([html], { type: "text/html" }), filename);
      break;
    }

    default:
      throw new Error(`Unsupported format: ${options.format}`);
  }
}
