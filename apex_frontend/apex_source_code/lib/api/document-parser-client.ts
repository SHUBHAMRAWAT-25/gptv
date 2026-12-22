/**
 * Document Parser client: talks only to /api/document-parser/* (Next.js -> APEX backend -> OCR service).
 * Every call carries the user's JWT, so page images and downloads are fetched as blobs, not plain links.
 */
import { getJWTToken } from "@/lib/api/api-client";
import { getLoginIdSync } from "@/lib/api/api-client-helpers";

const BASE = "/api/document-parser";

export const DOC_TYPES = [
  "pdf", "png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp", "heic", "heif", "avif", "jp2",
  "docx", "pptx", "xlsx", "csv",
] as const;
export const OUTPUT_FORMATS = ["md", "html", "txt", "json"] as const;
export type OutputFormat = (typeof OUTPUT_FORMATS)[number];
/** Inputs the service can draw as a page image (with highlighted lines). */
export const IMAGE_KINDS = new Set(["pdf", "png", "jpg", "tiff", "bmp", "gif", "webp", "heic", "avif", "jp2"]);
export const ACCEPT =
  ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.gif,.webp,.heic,.heif,.avif,.jp2,.docx,.pptx,.xlsx,.csv";

export interface Citation {
  page: number;
  line_start: number;
  line_end: number;
  quote: string;
  bbox: number[][] | null;
}
export interface Answer {
  question: string;
  found: boolean;
  answer: string;
  verified: boolean;
  citations: Citation[];
  note: string | null;
}
export interface PageSummary {
  page: number;
  label: string;
  status: string;
  source: string;
  lines: number;
  note: string | null;
}
export interface JobStatus {
  job_id: string;
  status: "queued" | "running" | "completed" | "completed_with_warnings" | "failed";
  stage: string;
  progress: string;
  error?: string | null;
  error_kind?: string | null;
}
export interface JobResult {
  job_id: string;
  status: string;
  file_name: string;
  doc_type: string;
  page_count: number;
  output_format: OutputFormat;
  prompt: string;
  mode: "ocr_only" | "ocr_and_answer";
  answers: Answer[];
  document: { format: OutputFormat; content: string };
  pages: PageSummary[];
  warnings: string[];
  stats: Record<string, unknown>;
}
export interface DocLine {
  n: number;
  text: string;
  bbox: number[] | null;
}
export interface DocPage {
  number: number;
  label: string;
  status: string;
  note: string | null;
  lines: DocLine[];
}
export interface ParsedDoc {
  file_name: string;
  page_count: number;
  pages: DocPage[];
}
export interface Limits {
  configured: boolean;
  max_upload_mb: number;
  max_pages: number;
}

async function authHeaders(): Promise<Record<string, string>> {
  const headers: Record<string, string> = {};
  try {
    const token = await getJWTToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  } catch {
    /* no token: the route answers 401 */
  }
  try {
    const login = getLoginIdSync();
    if (login) headers["X-Login-Id"] = login;
  } catch {
    /* optional */
  }
  return headers;
}

/** The message inside an error body: {"detail": "..."} or {"detail": {"error": "..."}}. */
export function errorText(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object") return fallback;
  const b = body as Record<string, unknown>;
  const d = b.detail !== undefined ? b.detail : b.message ?? b.error;
  if (typeof d === "string" && d) return d;
  if (d && typeof d === "object" && !Array.isArray(d) && typeof (d as Record<string, unknown>).error === "string") {
    return (d as Record<string, string>).error;
  }
  if (Array.isArray(d)) return d.map((x) => (x && (x as { msg?: string }).msg) || JSON.stringify(x)).join("\n");
  return fallback;
}

export async function getJSON<T>(path: string): Promise<{ ok: boolean; status: number; body: T | null }> {
  const r = await fetch(`${BASE}/${path}`, { headers: await authHeaders(), cache: "no-store" });
  let body: T | null = null;
  try {
    body = (await r.json()) as T;
  } catch {
    /* not JSON */
  }
  return { ok: r.ok, status: r.status, body };
}

export async function getText(path: string): Promise<string> {
  const r = await fetch(`${BASE}/${path}`, { headers: await authHeaders(), cache: "no-store" });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.text();
}

export async function getBlob(path: string): Promise<Blob> {
  const r = await fetch(`${BASE}/${path}`, { headers: await authHeaders(), cache: "no-store" });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.blob();
}

/**
 * Submit a document (multipart FormData, or a JSON string with Base64). XMLHttpRequest so a large
 * upload reports progress. Resolves with the HTTP status and parsed body.
 */
export async function submit(
  payload: FormData | string,
  onUpload: (loaded: number, total: number) => void,
): Promise<{ status: number; body: unknown; raw: string }> {
  const headers = await authHeaders();
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${BASE}/process`);
    Object.entries(headers).forEach(([k, v]) => xhr.setRequestHeader(k, v));
    if (typeof payload === "string") xhr.setRequestHeader("Content-Type", "application/json");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onUpload(e.loaded, e.total);
    };
    xhr.onerror = () => reject(new Error("The server could not be reached."));
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      resolve({ status: xhr.status, body, raw: xhr.responseText || "" });
    };
    xhr.send(payload);
  });
}

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}

// ---------------------------------------------------------------------- Base64 helpers

const B64_PREFIX: [string, string, string][] = [
  ["JVBERi0", "pdf", "PDF"], ["iVBORw0KGgo", "png", "PNG image"], ["/9j/", "jpg", "JPEG image"],
  ["R0lGOD", "gif", "GIF image"], ["SUkqA", "tiff", "TIFF image"], ["TU0AK", "tiff", "TIFF image"],
  ["Qk", "bmp", "BMP image"], ["UklGR", "webp", "WEBP image"],
  ["UEsDB", "", "DOCX / PPTX / XLSX (ZIP)"], ["0M8R4KGx", "", "old Office file (.doc/.ppt/.xls, not supported)"],
];

export function b64Inspect(text: string) {
  const c = text.trim().replace(/^data:[^,]*,/i, "").replace(/\s+/g, "");
  if (!c) return null;
  const valid = /^[A-Za-z0-9+/_-]*={0,2}$/.test(c) && c.length % 4 !== 1;
  const hit = B64_PREFIX.find(([p]) => c.startsWith(p));
  return {
    chars: c.length,
    bytes: Math.floor((c.length * 3) / 4) - ((c.match(/=+$/) || [""])[0].length),
    valid,
    type: hit ? hit[1] : "",
    label: hit ? hit[2] : "unknown type",
  };
}

/** "Report_base64.txt" -> "Report.pdf"; nothing loaded -> "document.<type>" or "" (service names it). */
export function b64FileName(text: string, loadedName: string): string {
  const r = b64Inspect(text);
  const ext = r && r.type ? `.${r.type}` : "";
  if (!loadedName) return ext ? `document${ext}` : "";
  const stem = loadedName.replace(/\.(txt|b64|base64)$/i, "").replace(/[_\-. ]?base64$/i, "") || "document";
  return /\.[a-z0-9]{2,5}$/i.test(stem) ? stem : stem + ext;
}
