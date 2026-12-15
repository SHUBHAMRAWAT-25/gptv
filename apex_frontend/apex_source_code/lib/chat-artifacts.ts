export type ChatArtifactType = "excel" | "pdf" | "ppt" | "word" | "txt" | "html";

export interface ChatArtifact {
  type: ChatArtifactType;
  filename: string;
  downloadId: string;
}

const KNOWN: ChatArtifactType[] = ["excel", "pdf", "ppt", "word", "txt", "html"];

export function inferArtifactType(type: string | undefined, filename: string): ChatArtifactType {
  const t = (type || "").toLowerCase() as ChatArtifactType;
  if (KNOWN.includes(t)) return t;
  const ext = (filename.split(".").pop() || "").toLowerCase();
  if (ext === "xlsx" || ext === "xls" || ext === "xlsm") return "excel";
  if (ext === "pdf") return "pdf";
  if (ext === "pptx" || ext === "ppt") return "ppt";
  if (ext === "docx" || ext === "doc") return "word";
  if (ext === "txt" || ext === "md") return "txt";
  if (ext === "html" || ext === "htm") return "html";
  return "pdf";
}

export function artifactFormatLabel(type: ChatArtifactType): string {
  switch (type) {
    case "excel":
      return "Excel";
    case "ppt":
      return "PowerPoint";
    case "word":
      return "Word";
    case "txt":
      return "Text";
    case "html":
      return "HTML";
    default:
      return "PDF";
  }
}

export interface ArtifactPreviewPayload {
  filename: string;
  mime?: string;
  type?: string;
  kind?: "pdf" | "table" | "text" | "slides" | "binary" | "error" | string;
  text?: string;
  error?: string;
  bytes?: number;
  sheets?: { name: string; headers: string[]; rows: string[][] }[];
  slides?: { title: string; bullets: string[] }[];
}
