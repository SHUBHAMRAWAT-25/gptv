/**
 * Allowed chat attachments — aligned with APEX `FileStore.add_file` (universal_tools.py):
 * - Structured: pdf, excel (xlsx/xls/xlsm), word (docx), pptx (text from slides), csv, email (eml/msg), html
 * - Code / text: common source and config extensions (stored via add_code)
 * - Images: raster + svg (decoded as text for non-binary svg; images used in image/OCR flows)
 *
 * Keep in sync when backend adds new parsers.
 */

/** Lowercase extensions without leading dot, for validation */
export const CHAT_ALLOWED_EXTENSIONS = new Set([
  // Backend structured
  "pdf",
  "docx",
  "doc",
  "pptx",
  "xlsx",
  "xls",
  "xlsm",
  "csv",
  "eml",
  "msg",
  "html",
  "htm",
  // Images (also used by image-summary / OCR)
  "png",
  "jpg",
  "jpeg",
  "gif",
  "webp",
  "bmp",
  "tif",
  "tiff",
  "svg",
  // Plain / markdown
  "txt",
  "md",
  "markdown",
  "log",
  "vtt",
  "srt",
  // Data / config
  "json",
  "xml",
  "yaml",
  "yml",
  "sql",
  "properties",
  "cfg",
  "ini",
  "env",
  // Code (matches backend lang_map + common)
  "py",
  "java",
  "ts",
  "tsx",
  "js",
  "jsx",
  "mjs",
  "cjs",
  "css",
  "scss",
  "sass",
  "less",
  "go",
  "rs",
  "rb",
  "php",
  "c",
  "cpp",
  "h",
  "hpp",
  "cs",
  "swift",
  "kt",
  "kts",
  "scala",
  "sh",
  "bash",
  "bat",
  "ps1",
  "dockerfile",
  "jsp",
  "jspf",
]);

/** Browser `accept` — show OS dialog filter (comma-separated, include leading dot) */
export const CHAT_FILE_ACCEPT = Array.from(CHAT_ALLOWED_EXTENSIONS)
  .filter((ext, i, a) => a.indexOf(ext) === i) // unique
  .map((ext) => `.${ext}`)
  .sort()
  .join(",");

/** Human-readable short list for toasts */
export const CHAT_ALLOWED_TYPES_LABEL =
  "PDF, Word, Excel, PowerPoint, CSV, HTML, email (.eml/.msg), images, code (e.g. .py, .ts, .json), and text";

export function isChatAttachmentAllowed(filename: string): boolean {
  const ext = filename.split(".").pop()?.toLowerCase();
  if (!ext) return false;
  return CHAT_ALLOWED_EXTENSIONS.has(ext);
}

/** Extensions the APEX backend treats as vision inputs (see routes_chat._collect_attached_images). */
export const VISION_IMAGE_EXTENSIONS = new Set([
  "png",
  "jpg",
  "jpeg",
  "webp",
  "gif",
]);

export function isVisionImageFilename(filename: string): boolean {
  const ext = filename.split(".").pop()?.toLowerCase();
  if (!ext) return false;
  return VISION_IMAGE_EXTENSIONS.has(ext);
}
