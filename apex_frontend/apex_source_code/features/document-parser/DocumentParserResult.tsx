"use client";

/** Result of one Document Parser job: summary, warnings, answers with citations, the document in tabs. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Copy, Download, HelpCircle, Loader2, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useToast } from "@/hooks/use-toast";
import { cn } from "@/lib/utils";
import {
  IMAGE_KINDS,
  OUTPUT_FORMATS,
  type Answer,
  type Citation,
  type DocLine,
  type JobResult,
  type ParsedDoc,
  getBlob,
  getJSON,
  getText,
} from "@/lib/api/document-parser-client";

const RAW_LIMIT = 400_000;
const PREVIEW_MAX = 6_000_000;

function lineRange(c: Citation) {
  return c.line_end !== c.line_start ? `${c.line_start}–${c.line_end}` : `${c.line_start}`;
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function LineRow({ line, hl, needle }: { line: DocLine; hl: boolean; needle?: string }) {
  let content: React.ReactNode = line.text;
  if (needle) {
    const parts: React.ReactNode[] = [];
    const lower = line.text.toLowerCase();
    let i = 0;
    let k: number;
    while ((k = lower.indexOf(needle, i)) >= 0) {
      parts.push(line.text.slice(i, k));
      parts.push(
        <mark key={k} className="bg-yellow-200 dark:bg-yellow-700/60 rounded px-0.5">
          {line.text.slice(k, k + needle.length)}
        </mark>,
      );
      i = k + needle.length;
    }
    parts.push(line.text.slice(i));
    content = parts;
  }
  return (
    <div
      data-n={line.n}
      data-hl={hl ? "1" : undefined}
      className={cn("flex gap-3 px-2 py-0.5 text-sm", hl && "bg-yellow-100 dark:bg-yellow-900/40 rounded")}
    >
      <span className="w-12 shrink-0 text-right text-xs text-muted-foreground tabular-nums pt-0.5">L{line.n}</span>
      <span className="min-w-0 whitespace-pre-wrap break-words text-foreground">{content}</span>
    </div>
  );
}

function scrollToHighlight(box: HTMLDivElement | null, offset = 30) {
  if (!box) return;
  const hl = box.querySelector<HTMLElement>("[data-hl='1']");
  box.scrollTop = hl ? hl.offsetTop - box.offsetTop - offset : 0;
}

export function DocumentParserResult({ result }: { result: JobResult }) {
  const { toast } = useToast();
  const jobId = result.job_id;
  const [doc, setDoc] = useState<ParsedDoc | null>(null);
  const [docState, setDocState] = useState<"loading" | "ok" | "error">("loading");
  const [tab, setTab] = useState("preview");
  const [linesPage, setLinesPage] = useState<number | null>(null);
  const [linesHl, setLinesHl] = useState<[number, number] | null>(null);
  const [needle, setNeedle] = useState("");
  const [search, setSearch] = useState("");
  const [zoomSrc, setZoomSrc] = useState<string | null>(null);
  const linesBox = useRef<HTMLDivElement>(null);

  // structured document (lines for citations, search and the Lines tab)
  useEffect(() => {
    let cancelled = false;
    getJSON<ParsedDoc>(`jobs/${jobId}/document/json?download=false`)
      .then((r) => {
        if (cancelled) return;
        if (r.ok && r.body && Array.isArray(r.body.pages)) {
          setDoc(r.body);
          setDocState("ok");
          setLinesPage(r.body.pages.length ? r.body.pages[0].number : null);
        } else setDocState("error");
      })
      .catch(() => !cancelled && setDocState("error"));
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  const byNum = useMemo(() => new Map((doc?.pages || []).map((p) => [p.number, p])), [doc]);

  // search (debounced)
  useEffect(() => {
    const t = setTimeout(() => setNeedle(search.trim().toLowerCase()), 200);
    return () => clearTimeout(t);
  }, [search]);
  const hits = useMemo(() => {
    if (!doc || needle.length < 2) return null;
    const found: { page: number; line: DocLine }[] = [];
    let total = 0;
    for (const p of doc.pages) {
      for (const l of p.lines) {
        if (l.text.toLowerCase().includes(needle)) {
          total += 1;
          if (found.length < 200) found.push({ page: p.number, line: l });
        }
      }
    }
    return { total, found };
  }, [doc, needle]);

  useEffect(() => {
    scrollToHighlight(linesBox.current, 60);
  }, [linesPage, linesHl, tab]);

  const openLines = useCallback((page: number, a?: number, b?: number) => {
    setTab("lines");
    setLinesPage(page);
    setLinesHl(a !== undefined ? [a, b ?? a] : null);
  }, []);

  const download = async (f: string) => {
    try {
      const blob = await getBlob(`jobs/${jobId}/document/${f}`);
      const stem = result.file_name.replace(/\.[^.]+$/, "") || "document";
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${stem}.${f}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e) {
      toast({ title: "Download failed", description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    }
  };

  const s = result.stats || {};
  const warnings = result.warnings || [];
  const content = result.document?.content || "";
  const page = linesPage !== null ? byNum.get(linesPage) : undefined;

  return (
    <div className="min-w-0">
      {/* summary */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border pb-3">
        <span className="font-semibold text-foreground break-all">{result.file_name}</span>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <span>Type <b className="text-foreground">{result.doc_type.toUpperCase()}</b></span>
          <span>Pages <b className="text-foreground">{result.page_count}</b></span>
          {s.pages_ocr !== undefined && <span>Read by OCR <b className="text-foreground">{String(s.pages_ocr)}</b></span>}
          {s.total_seconds !== undefined && <span>Time <b className="text-foreground">{String(s.total_seconds)} s</b></span>}
          <span>Mode <b className="text-foreground">{result.mode === "ocr_only" ? "OCR only" : "OCR + answers"}</b></span>
        </div>
      </div>

      {warnings.length > 0 && (
        <details className="mt-3 rounded-md border border-amber-300/60 bg-amber-50 dark:bg-amber-950/30 px-3 py-2 text-sm" open={warnings.length <= 3}>
          <summary className="cursor-pointer font-medium text-amber-800 dark:text-amber-300">
            {warnings.length} warning{warnings.length === 1 ? "" : "s"}
          </summary>
          <ul className="mt-2 list-disc pl-5 text-amber-900 dark:text-amber-200 space-y-0.5">
            {warnings.slice(0, 200).map((w, i) => (
              <li key={i} className="break-words">{w}</li>
            ))}
          </ul>
        </details>
      )}

      {/* answers */}
      {result.answers?.length > 0 && (
        <div className="mt-4">
          <h3 className="text-base font-semibold text-foreground mb-2">Answers</h3>
          <div className="space-y-3">
            {result.answers.map((a, i) => (
              <AnswerCard
                key={`${jobId}-${i}`}
                answer={a}
                jobId={jobId}
                docType={result.doc_type}
                byNum={byNum}
                docState={docState}
                autoOpen={i === result.answers.findIndex((x) => x.found && x.citations?.length)}
                onOpenLines={openLines}
                onZoom={setZoomSrc}
              />
            ))}
          </div>
        </div>
      )}

      {/* document */}
      <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-foreground">Parsed document</h3>
        <div className="flex flex-wrap gap-1.5">
          {OUTPUT_FORMATS.map((f) => (
            <Button
              key={f}
              type="button"
              size="sm"
              variant={f === result.output_format ? "default" : "outline"}
              onClick={() => download(f)}
              title={`Download as ${f.toUpperCase()}`}
            >
              <Download className="h-3.5 w-3.5" /> .{f}
            </Button>
          ))}
        </div>
      </div>

      <Tabs value={tab} onValueChange={setTab} className="mt-3">
        <TabsList className="flex-wrap h-auto">
          <TabsTrigger value="preview">Preview</TabsTrigger>
          <TabsTrigger value="raw">Output (.{result.document?.format || result.output_format})</TabsTrigger>
          <TabsTrigger value="lines">Lines &amp; search</TabsTrigger>
          <TabsTrigger value="pages">Pages</TabsTrigger>
        </TabsList>

        <TabsContent value="preview" forceMount hidden={tab !== "preview"}>
          <HtmlPreview jobId={jobId} />
        </TabsContent>

        <TabsContent value="raw">
          <div className="flex items-center gap-3 mb-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={async () => toast({ title: (await copyText(content)) ? "Copied" : "Copy failed" })}
            >
              <Copy className="h-3.5 w-3.5" /> Copy
            </Button>
            <span className="text-xs text-muted-foreground">
              {content.length > RAW_LIMIT
                ? `Showing the first ${RAW_LIMIT.toLocaleString()} of ${content.length.toLocaleString()} characters; download for all of it.`
                : `${content.length.toLocaleString()} characters`}
            </span>
          </div>
          <pre className="max-h-[60vh] overflow-auto rounded-md border border-border bg-muted/40 p-3 text-xs whitespace-pre-wrap break-words text-foreground">
            {content.length > RAW_LIMIT ? content.slice(0, RAW_LIMIT) : content}
          </pre>
        </TabsContent>

        <TabsContent value="lines">
          {docState === "loading" && <p className="text-sm text-muted-foreground py-4">Loading lines…</p>}
          {docState === "error" && <p className="text-sm text-muted-foreground py-4">Lines not available</p>}
          {doc && (
            <>
              <div className="flex flex-wrap gap-2 mb-2">
                <select
                  aria-label="Page"
                  value={linesPage ?? ""}
                  onChange={(e) => {
                    setLinesPage(Number(e.target.value));
                    setLinesHl(null);
                  }}
                  className="h-9 rounded-md border border-input bg-background px-2 text-sm text-foreground"
                >
                  {doc.pages.map((p) => (
                    <option key={p.number} value={p.number}>
                      {`${p.label || `Page ${p.number}`} · ${p.lines.length} lines`}
                    </option>
                  ))}
                </select>
                <input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search the whole document…"
                  aria-label="Search"
                  className="h-9 flex-1 min-w-[180px] rounded-md border border-input bg-background px-3 text-sm text-foreground"
                />
              </div>
              {hits && (
                <ul className="mb-2 max-h-48 overflow-auto rounded-md border border-border text-sm">
                  <li className="px-3 py-1.5 text-xs text-muted-foreground border-b border-border">
                    {hits.total
                      ? `${hits.total} match${hits.total === 1 ? "" : "es"}${hits.total > 200 ? " (first 200 shown)" : ""}`
                      : "No matches"}
                  </li>
                  {hits.found.map(({ page: pn, line }) => (
                    <li
                      key={`${pn}-${line.n}`}
                      onClick={() => openLines(pn, line.n, line.n)}
                      className="px-3 py-1 cursor-pointer hover:bg-accent truncate"
                    >
                      <span className="text-xs text-primary mr-2">p{pn} L{line.n}</span>
                      {line.text.slice(0, 160)}
                    </li>
                  ))}
                </ul>
              )}
              <div ref={linesBox} className="max-h-[60vh] overflow-auto rounded-md border border-border py-1">
                {!page ? (
                  <p className="text-sm text-muted-foreground px-3 py-2">No lines on this page</p>
                ) : !page.lines.length ? (
                  <p className="text-sm text-muted-foreground px-3 py-2">{page.note || "No text on this page"}</p>
                ) : (
                  page.lines.map((l) => (
                    <LineRow
                      key={l.n}
                      line={l}
                      hl={!!linesHl && l.n >= linesHl[0] && l.n <= linesHl[1]}
                      needle={needle.length >= 2 ? needle : undefined}
                    />
                  ))
                )}
              </div>
            </>
          )}
        </TabsContent>

        <TabsContent value="pages">
          <div className="overflow-auto rounded-md border border-border">
            <table className="w-full text-sm">
              <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-3 py-2">Page</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Read by</th>
                  <th className="px-3 py-2">Lines</th>
                  <th className="px-3 py-2">Note</th>
                </tr>
              </thead>
              <tbody>
                {(result.pages || []).map((p) => (
                  <tr key={p.page} className="border-t border-border">
                    <td className="px-3 py-1.5 text-foreground">{p.label || `Page ${p.page}`}</td>
                    <td className="px-3 py-1.5">
                      <span
                        className={cn(
                          "rounded px-1.5 py-0.5 text-xs",
                          p.status === "ok" && "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300",
                          p.status === "ocr" && "bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300",
                          p.status === "failed" && "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300",
                          (p.status === "empty" || p.status === "skipped") && "bg-muted text-muted-foreground",
                        )}
                      >
                        {p.status}
                      </span>
                    </td>
                    <td className="px-3 py-1.5 text-muted-foreground">{p.source}</td>
                    <td className="px-3 py-1.5 text-muted-foreground tabular-nums">{p.lines}</td>
                    <td className="px-3 py-1.5 text-muted-foreground break-words">{p.note || ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </TabsContent>
      </Tabs>

      {zoomSrc && <Zoom src={zoomSrc} onClose={() => setZoomSrc(null)} />}
    </div>
  );
}

// ---------------------------------------------------------------------- answer card + citation viewer

function AnswerCard({
  answer: a,
  jobId,
  docType,
  byNum,
  docState,
  autoOpen,
  onOpenLines,
  onZoom,
}: {
  answer: Answer;
  jobId: string;
  docType: string;
  byNum: Map<number, { lines: DocLine[] }>;
  docState: "loading" | "ok" | "error";
  autoOpen: boolean;
  onOpenLines: (page: number, a?: number, b?: number) => void;
  onZoom: (src: string) => void;
}) {
  const kind = !a.found ? "missing" : a.verified ? "found" : "partial";
  const [open, setOpen] = useState<number | null>(autoOpen ? 0 : null);
  const c = open !== null ? a.citations[open] : null;

  return (
    <article
      className={cn(
        "rounded-lg border p-3",
        kind === "found" && "border-emerald-300/70",
        kind === "partial" && "border-amber-300/70",
        kind === "missing" && "border-border",
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <span className="text-sm text-muted-foreground break-words">{a.question}</span>
        <span
          className={cn(
            "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium shrink-0",
            kind === "found" && "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300",
            kind === "partial" && "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
            kind === "missing" && "bg-muted text-muted-foreground",
          )}
        >
          {kind === "found" ? <CheckCircle2 className="h-3 w-3" /> : kind === "partial" ? <AlertTriangle className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
          {kind === "found" ? "Verified in document" : kind === "partial" ? "Check citation" : "Not found"}
        </span>
      </div>
      <div className="mt-1.5 text-sm font-medium text-foreground whitespace-pre-wrap break-words">{a.answer}</div>
      {a.note && (
        <div className="mt-1.5 flex gap-1.5 text-xs text-muted-foreground">
          <HelpCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
          <span className="break-words">{a.note}</span>
        </div>
      )}
      {a.citations?.length > 0 && (
        <>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {a.citations.map((ct, i) => (
              <button
                key={i}
                type="button"
                title={ct.quote || ""}
                aria-expanded={open === i}
                onClick={() => setOpen(open === i ? null : i)}
                className={cn(
                  "rounded-full border px-2.5 py-0.5 text-xs transition-colors",
                  open === i ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground hover:border-primary",
                )}
              >
                Page {ct.page} · line {lineRange(ct)}
              </button>
            ))}
          </div>
          {c && (
            <CitationViewer
              key={`${c.page}-${c.line_start}-${c.line_end}`}
              citation={c}
              jobId={jobId}
              hasImage={IMAGE_KINDS.has(docType)}
              lines={byNum.get(c.page)?.lines}
              docState={docState}
              onOpenLines={onOpenLines}
              onZoom={onZoom}
            />
          )}
        </>
      )}
    </article>
  );
}

function CitationViewer({
  citation: c,
  jobId,
  hasImage,
  lines,
  docState,
  onOpenLines,
  onZoom,
}: {
  citation: Citation;
  jobId: string;
  hasImage: boolean;
  lines?: DocLine[];
  docState: "loading" | "ok" | "error";
  onOpenLines: (page: number, a?: number, b?: number) => void;
  onZoom: (src: string) => void;
}) {
  const [img, setImg] = useState<string | null>(null);
  const [imgState, setImgState] = useState<"loading" | "ok" | "error">("loading");
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!hasImage) return;
    let url: string | null = null;
    let cancelled = false;
    getBlob(`jobs/${jobId}/pages/${c.page}/image?lines=${c.line_start}-${c.line_end}`)
      .then((b) => {
        if (cancelled) return;
        url = URL.createObjectURL(b);
        setImg(url);
        setImgState("ok");
      })
      .catch(() => !cancelled && setImgState("error"));
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [hasImage, jobId, c.page, c.line_start, c.line_end]);

  const rows = (lines || []).filter((l) => l.n >= c.line_start - 3 && l.n <= c.line_end + 3);
  useEffect(() => {
    scrollToHighlight(box.current);
  }, [rows.length]);

  return (
    <div className={cn("mt-3 grid gap-3", hasImage && "md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]")}>
      {hasImage && (
        <div className="rounded-md border border-border bg-muted/30 p-2 min-w-0">
          {imgState === "loading" && (
            <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading page…
            </div>
          )}
          {imgState === "error" && <div className="py-10 text-center text-sm text-muted-foreground">Page image not available</div>}
          {imgState === "ok" && img && (
            <>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={img}
                alt={`Page ${c.page} with the cited lines highlighted`}
                className="w-full h-auto cursor-zoom-in rounded"
                onClick={() => onZoom(img)}
              />
              <p className="mt-1 text-xs text-muted-foreground">
                {c.bbox && c.bbox.length
                  ? `Page ${c.page} · highlighted where the answer was found`
                  : `Page ${c.page} · read by OCR, so the exact position is not known; see the lines`}
              </p>
            </>
          )}
        </div>
      )}
      <div className="min-w-0">
        {c.quote && <p className="text-sm italic text-foreground break-words">“{c.quote}”</p>}
        <div ref={box} className="mt-2 max-h-56 overflow-auto rounded-md border border-border py-1">
          {docState === "loading" && <p className="px-3 py-1 text-sm text-muted-foreground">Loading lines…</p>}
          {docState !== "loading" && !rows.length && <p className="px-3 py-1 text-sm text-muted-foreground">Lines not available</p>}
          {rows.map((l) => (
            <LineRow key={l.n} line={l} hl={l.n >= c.line_start && l.n <= c.line_end} />
          ))}
        </div>
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="mt-2"
          onClick={() => onOpenLines(c.page, c.line_start, c.line_end)}
        >
          Open in Lines tab
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------- HTML preview (sanitised, shadow DOM)

function HtmlPreview({ jobId }: { jobId: string }) {
  const host = useRef<HTMLDivElement>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [note, setNote] = useState("");
  const [showLn, setShowLn] = useState(false);
  const [state, setState] = useState<"loading" | "ok" | "error">("loading");

  useEffect(() => {
    let cancelled = false;
    getText(`jobs/${jobId}/document/html?download=false`)
      .then((text) => {
        if (cancelled || !host.current) return;
        setNote(text.length > PREVIEW_MAX ? "Large document: the preview shows the start only; download for all of it." : "");
        // Parsed with DOMParser (runs nothing); scripts and inline handlers removed; styles scoped in a shadow root.
        const parsed = new DOMParser().parseFromString(text.length > PREVIEW_MAX ? text.slice(0, PREVIEW_MAX) : text, "text/html");
        parsed.querySelectorAll("script, iframe, object, embed, link, meta, base, form, #toggle").forEach((n) => n.remove());
        parsed.querySelectorAll("*").forEach((n) => {
          for (const at of Array.from(n.attributes)) {
            if (/^on/i.test(at.name) || /^\s*javascript:/i.test(at.value)) n.removeAttribute(at.name);
          }
        });
        const css = Array.from(parsed.querySelectorAll("style"))
          .map((st) => st.textContent || "")
          .join("\n")
          .replace(/\bbody\b/g, ".doc-body");
        parsed.querySelectorAll("style").forEach((n) => n.remove());
        const root = host.current.shadowRoot || host.current.attachShadow({ mode: "open" });
        const style = document.createElement("style");
        style.textContent = `${css}\n:host{display:block}.doc-body{margin:0 auto!important;max-width:100%!important}`;
        const wrap = document.createElement("div");
        wrap.className = "doc-body";
        wrap.append(...Array.from(parsed.body.childNodes));
        root.replaceChildren(style, wrap);
        wrapRef.current = wrap;
        setState("ok");
      })
      .catch(() => !cancelled && setState("error"));
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  useEffect(() => {
    wrapRef.current?.classList.toggle("show-ln", showLn);
  }, [showLn, state]);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 mb-2">
        <label className="flex items-center gap-2 text-sm text-foreground">
          <input type="checkbox" checked={showLn} onChange={(e) => setShowLn(e.target.checked)} /> Show line numbers
        </label>
        {note && <span className="text-xs text-muted-foreground">{note}</span>}
      </div>
      {state === "loading" && (
        <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading preview…
        </div>
      )}
      {state === "error" && <div className="py-10 text-center text-sm text-muted-foreground">Preview not available</div>}
      <div
        ref={host}
        className={cn("max-h-[70vh] overflow-auto rounded-md border border-border bg-white", state !== "ok" && "hidden")}
        aria-label="Document preview"
      />
    </div>
  );
}

function Zoom({ src, onClose }: { src: string; onClose: () => void }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 cursor-zoom-out" onClick={onClose}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt="Page" className="max-h-full max-w-full object-contain" />
    </div>
  );
}
