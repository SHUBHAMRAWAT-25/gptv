import { NextRequest, NextResponse } from "next/server";
import {
  Document, Packer, Paragraph, TextRun, HeadingLevel,
  Table, TableRow, TableCell, BorderStyle, ShadingType, WidthType,
} from "docx";
import { createUserFriendlyErrorResponse, sanitizeErrorForUser, logErrorForDebugging } from "@/lib/api/error-handler";

// ── Shared types ──────────────────────────────────────────────────────────────

interface ExportMessage { role: "user" | "assistant"; content: string; }

interface ExportBody {
  format: "html" | "docx";
  messages: ExportMessage[];
  chatTitle?: string;
}

// ── Markdown helpers (server-side copies, no "use client") ───────────────────

interface Section {
  type: "heading" | "paragraph" | "code" | "bulletList" | "orderedList" | "table" | "hr" | "blockquote";
  level?: number;
  text?: string;
  language?: string;
  code?: string;
  items?: string[];
  rows?: string[][];
}

function parseMarkdown(md: string): Section[] {
  const sections: Section[] = [];
  const lines = md.split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const hm = /^(#{1,6})\s+(.+)$/.exec(line);
    if (hm) { sections.push({ type: "heading", level: hm[1].length, text: hm[2].trim() }); i++; continue; }
    if (line.startsWith("```")) {
      const lang = line.slice(3).trim();
      const code: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) { code.push(lines[i]); i++; }
      sections.push({ type: "code", language: lang || "text", code: code.join("\n") });
      i++; continue;
    }
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(line.trim())) { sections.push({ type: "hr" }); i++; continue; }
    if (line.startsWith("> ")) {
      const ql: string[] = [];
      while (i < lines.length && lines[i].startsWith("> ")) { ql.push(lines[i].slice(2)); i++; }
      sections.push({ type: "blockquote", text: ql.join("\n") }); continue;
    }
    if (line.startsWith("|") && i + 1 < lines.length && /^\|[-| :]+\|/.test(lines[i + 1])) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        if (!/^\|[-| :]+\|/.test(lines[i]))
          rows.push(lines[i].split("|").slice(1, -1).map(c => c.trim()));
        i++;
      }
      sections.push({ type: "table", rows }); continue;
    }
    if (/^[-*+] /.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+] /.test(lines[i])) { items.push(lines[i].replace(/^[-*+] /, "").trim()); i++; }
      sections.push({ type: "bulletList", items }); continue;
    }
    if (/^\d+\. /.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\. /.test(lines[i])) { items.push(lines[i].replace(/^\d+\. /, "").trim()); i++; }
      sections.push({ type: "orderedList", items }); continue;
    }
    if (line.trim() === "") { i++; continue; }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() !== "" &&
      !lines[i].startsWith("#") && !lines[i].startsWith("```") &&
      !/^[-*+] /.test(lines[i]) && !/^\d+\. /.test(lines[i]) &&
      !lines[i].startsWith("|") && !lines[i].startsWith("> ")) {
      para.push(lines[i]); i++;
    }
    if (para.length) sections.push({ type: "paragraph", text: para.join(" ") });
  }
  return sections;
}

function stripInline(t: string): string {
  return t
    .replace(/\*\*(.+?)\*\*/g, "$1").replace(/\*(.+?)\*/g, "$1")
    .replace(/__(.+?)__/g, "$1").replace(/_(.+?)_/g, "$1")
    .replace(/`(.+?)`/g, "$1").replace(/\[(.+?)\]\(.+?\)/g, "$1")
    .replace(/~~(.+?)~~/g, "$1");
}

function stripEmoji(t: string): string {
  // Remove emoji and anything above U+00FF; Word/Pages fonts cover Latin-1 only
  return t.replace(/[^\x00-\xFF]/g, "").trim();
}

// ── HTML generator (server-side, same as client-side) ────────────────────────

function buildConversationHTML(messages: ExportMessage[], chatTitle?: string): string {
  const esc = (s: string) =>
    s.replace(/&/g, "&").replace(/</g, "<").replace(/>/g, ">");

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
         .replace(/^> (.+)$/gm, "<blockquote>$1</blockquote>")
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

// ── DOCX generator ────────────────────────────────────────────────────────────

function buildInlineRuns(text: string): TextRun[] {
  const runs: TextRun[] = [];
  const re = /(\*\*(.+?)\*\*|\*(.+?)\*|`(.+?)`|\[(.+?)\]\((.+?)\))/g;
  let last = 0, m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) runs.push(new TextRun({ text: text.slice(last, m.index) }));
    if (m[0].startsWith("**")) runs.push(new TextRun({ text: m[2], bold: true }));
    else if (m[0].startsWith("*")) runs.push(new TextRun({ text: m[3], italics: true }));
    else if (m[0].startsWith("`")) runs.push(new TextRun({ text: m[4], font: "Courier New", size: 18 }));
    else runs.push(new TextRun({ text: m[5], underline: { type: "single" }, color: "4F46E5" }));
    last = m.index + m[0].length;
  }
  if (last < text.length) runs.push(new TextRun({ text: text.slice(last) }));
  return runs.length > 0 ? runs : [new TextRun({ text })];
}

async function generateDocx(messages: ExportMessage[], chatTitle?: string): Promise<ArrayBuffer> {
  const children: (Paragraph | Table)[] = [];

  if (chatTitle) {
    children.push(new Paragraph({
      text: chatTitle,
      heading: HeadingLevel.TITLE,
      spacing: { after: 240 },
    }));
  }

  for (const msg of messages) {
    // Role label
    children.push(new Paragraph({
      children: [new TextRun({
        text: msg.role === "user" ? "You" : "NSE GPT",
        bold: true,
        color: msg.role === "user" ? "312B8B" : "B45A1E",
        size: 22,
      })],
      spacing: { before: 300, after: 80 },
    }));

    for (const sec of parseMarkdown(msg.content)) {
      switch (sec.type) {
        case "heading": {
          const lmap: Record<number, typeof HeadingLevel[keyof typeof HeadingLevel]> = {
            1: HeadingLevel.HEADING_1, 2: HeadingLevel.HEADING_2,
            3: HeadingLevel.HEADING_3, 4: HeadingLevel.HEADING_4,
            5: HeadingLevel.HEADING_5, 6: HeadingLevel.HEADING_6,
          };
          const headingSizes: Record<number, number> = { 1: 36, 2: 32, 3: 28, 4: 24, 5: 22, 6: 20 };
          const sz = headingSizes[sec.level ?? 1] ?? 28;
          children.push(new Paragraph({
            children: [new TextRun({
              text: stripEmoji(stripInline(sec.text ?? "")),
              bold: true,
              size: sz,
              color: "312B8B",
            })],
            spacing: { before: 200, after: 100 },
          }));
          break;
        }
        case "paragraph":
          children.push(new Paragraph({
            children: buildInlineRuns(sec.text ?? ""),
            spacing: { after: 120 },
          }));
          break;
        case "bulletList":
          (sec.items ?? []).forEach(item => {
            children.push(new Paragraph({
              children: buildInlineRuns(item),
              bullet: { level: 0 },
              spacing: { after: 60 },
            }));
          });
          break;
        case "orderedList":
          (sec.items ?? []).forEach((item, idx) => {
            children.push(new Paragraph({
              children: [new TextRun({ text: `${idx + 1}. ` }), ...buildInlineRuns(item)],
              spacing: { after: 60 },
            }));
          });
          break;
        case "code": {
          (sec.code ?? "").split("\n").forEach(line => {
            children.push(new Paragraph({
              children: [new TextRun({ text: line || " ", font: "Courier New", size: 18 })],
              shading: { type: ShadingType.SOLID, color: "F3F4F6", fill: "F3F4F6" },
              spacing: { after: 0 },
            }));
          });
          children.push(new Paragraph({ text: "", spacing: { after: 120 } }));
          break;
        }
        case "blockquote":
          children.push(new Paragraph({
            children: [new TextRun({ text: stripInline(sec.text ?? ""), italics: true, color: "6B7280" })],
            indent: { left: 480 },
            border: { left: { style: BorderStyle.SINGLE, size: 6, color: "D1D5DB", space: 8 } },
            spacing: { after: 120 },
          }));
          break;
        case "table": {
          const rows = sec.rows ?? [];
          if (rows.length < 2) break;
          const [header, ...body] = rows;
          const numCols = header.length || 1;
          // WidthType.PERCENTAGE (pct) uses 50ths of a percent → 5000 = 100%
          const colPct = Math.floor(5000 / numCols);
          const cellWidth = { size: colPct, type: WidthType.PERCENTAGE };
          children.push(new Table({
            rows: [
              new TableRow({
                children: header.map(cell => new TableCell({
                  children: [new Paragraph({ children: [new TextRun({ text: stripEmoji(cell), bold: true, size: 20 })] })],
                  shading: { type: ShadingType.SOLID, color: "EDE9FE", fill: "EDE9FE" },
                  width: cellWidth,
                  margins: { top: 80, bottom: 80, left: 120, right: 120 },
                })),
              }),
              ...body.map(row => new TableRow({
                children: row.map(cell => new TableCell({
                  children: [new Paragraph({ children: buildInlineRuns(cell) })],
                  width: cellWidth,
                  margins: { top: 60, bottom: 60, left: 120, right: 120 },
                })),
              })),
            ],
            width: { size: 5000, type: WidthType.PERCENTAGE },
          }));
          children.push(new Paragraph({ text: "", spacing: { after: 120 } }));
          break;
        }
        case "hr":
          children.push(new Paragraph({
            text: "",
            border: { bottom: { style: BorderStyle.SINGLE, size: 4, color: "E5E7EB", space: 1 } },
            spacing: { before: 100, after: 100 },
          }));
          break;
      }
    }
  }

  const doc = new Document({ sections: [{ children }] });
  return await Packer.toArrayBuffer(doc);
}

// ── Filename helper ───────────────────────────────────────────────────────────

function makeFilename(title: string | undefined, format: "html" | "docx"): string {
  const ts = new Date().toISOString().slice(0, 19).replace("T", "_").replace(/:/g, "-");
  const safe = (title ?? "NSE_GPT_Chat").replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "_").slice(0, 50) || "NSE_GPT_Chat";
  const ext = format === "html" ? "html" : "docx";
  return `${safe}_${ts}.${ext}`;
}

// ── Route handler ─────────────────────────────────────────────────────────────

export async function POST(req: NextRequest) {
  try {
    const body = (await req.json()) as ExportBody;
    const { format, messages, chatTitle } = body;

    if (!messages?.length) return NextResponse.json({ error: "No messages" }, { status: 400 });

    const filename = makeFilename(chatTitle, format);

    if (format === "html") {
      const html = buildConversationHTML(messages, chatTitle);
      return new NextResponse(html, {
        status: 200,
        headers: {
          "Content-Type": "text/html; charset=utf-8",
          "Content-Disposition": `attachment; filename="${filename}"`,
          "Cache-Control": "no-store",
        },
      });
    }

    if (format === "docx") {
      const ab = await generateDocx(messages, chatTitle);
      return new NextResponse(ab, {
        status: 200,
        headers: {
          "Content-Type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          "Content-Disposition": `attachment; filename="${filename}"`,
          "Cache-Control": "no-store",
        },
      });
    }

    return NextResponse.json({ error: "Unsupported format" }, { status: 400 });
  } catch (err) {
    const errorText = err instanceof Error ? err.message : "Export failed";

    // Log the full error for developers
    logErrorForDebugging(err, "POST /api/export");

    // Return user-friendly message, but include technical details in headers
    return createUserFriendlyErrorResponse(
      sanitizeErrorForUser(errorText),
      500,
      `Export failed: ${errorText}`
    );
  }
}
