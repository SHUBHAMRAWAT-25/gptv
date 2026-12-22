"use client";

/**
 * Document Parser: send a document + prompt to the OCR service (through APEX), follow the job,
 * show the parsed text and the answers with page / line citations.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { FileText, Loader2, RotateCcw, Upload, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import {
  ACCEPT,
  DOC_TYPES,
  OUTPUT_FORMATS,
  type JobResult,
  type JobStatus,
  type Limits,
  type OutputFormat,
  b64FileName,
  b64Inspect,
  errorText,
  fmtBytes,
  getJSON,
  submit,
} from "@/lib/api/document-parser-client";
import { DocumentParserResult } from "@/features/document-parser/DocumentParserResult";

const STAGE_TEXT: Record<string, string> = {
  queued: "Waiting for a free slot",
  parse: "Reading the document (text + OCR)",
  render: "Writing md / html / txt / json",
  answer: "Answering from the document",
  done: "Done",
};
const STEPS = [
  { key: "upload", label: "Upload" },
  { key: "parse", label: "Read document" },
  { key: "render", label: "Write outputs" },
  { key: "answer", label: "Answer" },
];
const EXAMPLES = ["OCR this", "What is the total amount and the date?"];
const SHOW_LIMIT = 5 * 1024 * 1024; // larger loaded Base64 is kept in memory, not shown in the box

type View = "empty" | "progress" | "failed" | "result";

/** onReset: clear everything (the page remounts this component, which also stops any polling). */
export function DocumentParser({ onReset }: { onReset?: () => void } = {}) {
  // ---- request
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<"file" | "base64">("file");
  const [b64Text, setB64Text] = useState("");
  const [b64Big, setB64Big] = useState("");
  const [b64Name, setB64Name] = useState("");
  const [docType, setDocType] = useState("auto");
  const [autoType, setAutoType] = useState("");
  const [fmt, setFmt] = useState<OutputFormat>("md");
  const [prompt, setPrompt] = useState("");
  const [formError, setFormError] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const [limits, setLimits] = useState<Limits | null>(null);

  // ---- job
  const [view, setView] = useState<View>("empty");
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState("upload");
  const [frac, setFrac] = useState(0);
  const [progressMsg, setProgressMsg] = useState("");
  const [progressTitle, setProgressTitle] = useState("Working…");
  const [elapsed, setElapsed] = useState(0);
  const [failMsg, setFailMsg] = useState("");
  const [result, setResult] = useState<JobResult | null>(null);

  const fileInput = useRef<HTMLInputElement>(null);
  const b64Input = useRef<HTMLInputElement>(null);
  const jobRef = useRef<string | null>(null); // current job; changing it stops older polls
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const clock = useRef<ReturnType<typeof setInterval> | null>(null);
  const runId = useRef(0);
  const pollRef = useRef<(jobId: string, failures?: number) => void>(() => undefined);

  const b64Raw = b64Big || b64Text;
  const b64Info = mode === "base64" ? b64Inspect(b64Raw) : null;

  useEffect(() => {
    let cancelled = false;
    getJSON<Limits>("limits")
      .then((r) => {
        if (!cancelled && r.ok && r.body) setLimits(r.body);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const stopWork = useCallback(() => {
    if (clock.current) clearInterval(clock.current);
    if (pollTimer.current) clearTimeout(pollTimer.current);
    clock.current = null;
    pollTimer.current = null;
    setBusy(false);
  }, []);

  // stop timers when leaving the page
  useEffect(() => () => {
    jobRef.current = null;
    if (clock.current) clearInterval(clock.current);
    if (pollTimer.current) clearTimeout(pollTimer.current);
  }, []);

  // Base64 text names a recognisable type: preselect it (unless the user picked another type)
  const applyB64Type = (text: string) => {
    const info = b64Inspect(text);
    if (!info || !info.valid || !info.type) return;
    if (docType === "auto" || docType === autoType) {
      setDocType(info.type);
      setAutoType(info.type);
    }
  };

  const pickFile = (f: File) => {
    setFile(f);
    const ext = (f.name.includes(".") ? f.name.split(".").pop() || "" : "").toLowerCase();
    const t = (DOC_TYPES as readonly string[]).includes(ext) ? ext : "auto";
    setDocType(t);
    setAutoType(t); // set from the file name, not by the user: Base64 detection may replace it
    setFormError("");
  };

  const loadB64File = (f: File) => {
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result || "");
      setB64Name(f.name);
      if (text.length > SHOW_LIMIT) {
        setB64Big(text);
        applyB64Type(text);
        setB64Text(`(${f.name}: ${fmtBytes(text.length)} of Base64 loaded; too large to show here. Press Clear to paste instead.)`);
      } else {
        setB64Big("");
        setB64Text(text);
        applyB64Type(text);
      }
      setFormError("");
    };
    reader.onerror = () => setFormError(`Could not read ${f.name}`);
    reader.readAsText(f);
  };

  const setSteps = (s: string, f: number, msg: string) => {
    setStage(s);
    setFrac(Math.max(0, Math.min(1, f)));
    setProgressMsg(msg);
  };

  const startClock = () => {
    const t0 = Date.now();
    if (clock.current) clearInterval(clock.current);
    setElapsed(0);
    clock.current = setInterval(() => setElapsed(Math.round((Date.now() - t0) / 1000)), 500);
  };

  const fail = (msg: string) => {
    setFailMsg(msg);
    setView("failed");
  };

  const loadResult = useCallback(
    async (jobId: string) => {
      const r = await getJSON<JobResult>(`jobs/${jobId}/result`);
      if (jobId !== jobRef.current) return;
      if (r.status === 202) {
        pollTimer.current = setTimeout(() => pollRef.current(jobId), 1000);
        return;
      }
      stopWork();
      if (!r.ok || !r.body) {
        fail(errorText(r.body, `The result could not be loaded (HTTP ${r.status}).`));
        return;
      }
      setResult(r.body);
      setView("result");
    },
    [stopWork],
  );

  const poll = useCallback(
    async (jobId: string, failures = 0) => {
      if (jobId !== jobRef.current) return;
      let r: { ok: boolean; status: number; body: JobStatus | null };
      try {
        r = await getJSON<JobStatus>(`jobs/${jobId}`);
      } catch {
        r = { ok: false, status: 0, body: null };
      }
      if (jobId !== jobRef.current) return;
      if (!r.ok || !r.body) {
        if (r.status === 404) {
          stopWork();
          fail("The job was not found (it may have expired). Please run it again.");
          return;
        }
        if (r.status === 401) {
          stopWork();
          fail("Your session has expired. Please sign in again.");
          return;
        }
        // service briefly unreachable: keep trying for about two minutes
        if (failures >= 60) {
          stopWork();
          fail(errorText(r.body, "The document parser service is not responding. Please try again later."));
          return;
        }
        pollTimer.current = setTimeout(() => pollRef.current(jobId, failures + 1), 2000);
        return;
      }
      const j = r.body;
      const s = j.stage || j.status;
      const prog = j.progress || "";
      let f = 0.18;
      let detail = "";
      const m = /^(\d+)\s*\/\s*(\d+)/.exec(prog);
      if (s === "parse" && m) {
        f = 0.18 + 0.67 * (+m[1] / Math.max(1, +m[2]));
        detail = ` · ${m[1]} of ${m[2]}`;
      } else if (s === "render") f = 0.88;
      else if (s === "answer") f = 0.94;
      else if (prog) detail = ` · ${prog}`;
      setSteps(s, f, (STAGE_TEXT[s] || s) + detail);

      if (j.status === "queued" || j.status === "running") {
        pollTimer.current = setTimeout(() => pollRef.current(jobId), 1000);
        return;
      }
      if (j.status === "failed") {
        stopWork();
        // input = the file's fault (retrying the same file will not help); internal = service / model problem
        const why = (j.error || "The job failed.").trim().replace(/([^.!?])$/, "$1.");
        fail(why + (j.error_kind === "input" ? "" : " Please run it again."));
        return;
      }
      setSteps("done", 1, "Done");
      await loadResult(jobId);
    },
    [loadResult, stopWork],
  );

  useEffect(() => {
    pollRef.current = (jobId: string, failures = 0) => {
      void poll(jobId, failures);
    };
  }, [poll]);

  const run = async () => {
    if (busy) return;
    const asBase64 = mode === "base64";
    if (asBase64 && !b64Raw.trim()) {
      setFormError("Paste Base64 text or load a .txt file.");
      return;
    }
    if (!asBase64 && !file) {
      setFormError("Please attach a file.");
      return;
    }
    const p = prompt.trim();
    if (!p) {
      setFormError("Please enter a prompt (for example: OCR this).");
      return;
    }
    setFormError("");
    const myRun = ++runId.current;
    jobRef.current = null;
    if (pollTimer.current) clearTimeout(pollTimer.current);
    setBusy(true);
    setResult(null);
    setView("progress");
    setProgressTitle("Uploading…");
    startClock();

    let payload: FormData | string;
    if (asBase64) {
      const name = b64FileName(b64Raw, b64Name);
      const body: Record<string, string> = { data: b64Raw.trim(), doc_type: docType, output_format: fmt, prompt: p };
      if (name) body.file_name = name;
      payload = JSON.stringify(body);
      setSteps("upload", 0, `Base64 text · ${fmtBytes(body.data.length)}`);
    } else {
      const f = file as File;
      setSteps("upload", 0, `${f.name} · ${fmtBytes(f.size)}`);
      payload = new FormData();
      payload.append("file", f, f.name);
      payload.append("doc_type", docType);
      payload.append("output_format", fmt);
      payload.append("prompt", p);
    }

    try {
      const res = await submit(payload, (loaded, total) => {
        if (myRun !== runId.current) return;
        setSteps("upload", (0.15 * loaded) / total,
          `Uploading${asBase64 ? " (Base64 JSON)" : ""} ${fmtBytes(loaded)} of ${fmtBytes(total)}`);
      });
      if (myRun !== runId.current) return;
      const body = res.body as { job_id?: string } | null;
      if (res.status >= 400 || !body || !body.job_id) {
        stopWork();
        setView("empty");
        setFormError(errorText(res.body, res.status === 401
          ? "Your session has expired. Please sign in again."
          : `The document could not be submitted (HTTP ${res.status}).`));
        return;
      }
      jobRef.current = body.job_id;
      setProgressTitle("Working…");
      poll(body.job_id);
    } catch (e) {
      if (myRun !== runId.current) return;
      stopWork();
      fail(e instanceof Error ? e.message : "The server could not be reached.");
    }
  };

  const stepIndex = STEPS.findIndex((x) => x.key === (stage === "queued" ? "parse" : stage));
  const limitText = `Limit ${limits?.max_upload_mb ?? 100} MB · ${limits?.max_pages ?? 900} pages · PDF, images (PNG, JPG, TIFF, BMP, GIF, WEBP, HEIC, AVIF, JP2), DOCX, PPTX, XLSX, CSV`;

  return (
    <div className="grid gap-5 py-6 lg:grid-cols-[minmax(320px,420px)_minmax(0,1fr)] min-w-0">
      {/* ============ request ============ */}
      <section className="bg-card border border-border rounded-2xl shadow-sm p-5 h-fit min-w-0">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-foreground">Upload Document</h2>
          {onReset && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-8 gap-1.5 px-2 text-muted-foreground hover:text-foreground"
              onClick={onReset}
              title="Clear the file, settings and results"
            >
              <RotateCcw className="h-3.5 w-3.5" /> Reset
            </Button>
          )}
        </div>
        <p className="text-xs text-muted-foreground mt-1">{limitText}</p>

        {mode === "file" ? (
          <div
            role="button"
            tabIndex={0}
            onClick={() => fileInput.current?.click()}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                fileInput.current?.click();
              }
            }}
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              const f = e.dataTransfer.files?.[0];
              if (f) pickFile(f);
            }}
            className={cn(
              "mt-4 flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-4 py-8 text-center cursor-pointer transition-colors",
              dragOver ? "border-primary bg-primary/5" : "border-border hover:border-primary/60",
            )}
          >
            {file ? (
              <>
                <FileText className="h-8 w-8 text-primary" />
                <span className="font-medium text-foreground break-all">{file.name}</span>
                <span className="text-xs text-muted-foreground">{fmtBytes(file.size)} · click to change</span>
              </>
            ) : (
              <>
                <Upload className="h-8 w-8 text-primary" />
                <span className="font-medium text-foreground">Drag a document here or click to browse</span>
                <span className="text-xs text-muted-foreground">One file per request</span>
              </>
            )}
            <input
              ref={fileInput}
              type="file"
              accept={ACCEPT}
              className="hidden"
              onClick={(e) => {
                (e.target as HTMLInputElement).value = "";
              }}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) pickFile(f);
              }}
            />
          </div>
        ) : (
          <div className="mt-4">
            <label className="text-sm font-medium text-foreground" htmlFor="dp-b64">Base64 text</label>
            <Textarea
              id="dp-b64"
              rows={5}
              spellCheck={false}
              readOnly={!!b64Big}
              value={b64Text}
              onChange={(e) => {
                setB64Big("");
                setB64Name("");
                setB64Text(e.target.value);
                applyB64Type(e.target.value);
                setFormError("");
              }}
              placeholder="Paste the Base64 of a document here, e.g. JVBERi0xLjQKJdPr6eEK… (a data:…;base64, URL also works)"
              className="mt-1 font-mono text-xs"
            />
            <div className="mt-2 flex gap-2">
              <Button type="button" variant="outline" size="sm" onClick={() => b64Input.current?.click()}>
                Load .txt file
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setB64Big("");
                  setB64Name("");
                  setB64Text("");
                }}
              >
                Clear
              </Button>
              <input
                ref={b64Input}
                type="file"
                accept=".txt,.b64,.base64,text/plain"
                className="hidden"
                onClick={(e) => {
                  (e.target as HTMLInputElement).value = "";
                }}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) loadB64File(f);
                }}
              />
            </div>
            <p
              className={cn(
                "mt-2 text-xs",
                !b64Info ? "text-muted-foreground" : b64Info.valid ? "text-emerald-600 dark:text-emerald-400" : "text-destructive",
              )}
            >
              {!b64Info
                ? "Paste Base64 text or load a .txt file. It is sent as given, in the JSON field data."
                : !b64Info.valid
                  ? `${b64Info.chars.toLocaleString()} characters, but this is not valid Base64 (other characters, or cut off).`
                  : `${b64Info.label} · about ${fmtBytes(b64Info.bytes)} once decoded · ${b64Info.chars.toLocaleString()} characters${b64Name ? ` · from ${b64Name}` : ""}`}
            </p>
          </div>
        )}

        <div className="mt-4 grid grid-cols-2 gap-3">
          <div className="min-w-0">
            <label className="text-sm font-medium text-foreground" htmlFor="dp-type">Document type</label>
            <select
              id="dp-type"
              value={docType}
              onChange={(e) => {
                setDocType(e.target.value);
                setAutoType("");
              }}
              className="mt-1 h-10 w-full rounded-md border border-input bg-background px-3 text-sm text-foreground"
            >
              <option value="auto">auto (detect from content)</option>
              {DOC_TYPES.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
          </div>
          <div className="min-w-0">
            <span className="text-sm font-medium text-foreground">Output format</span>
            <div role="radiogroup" aria-label="Output format" className="mt-1 grid grid-cols-4 rounded-md border border-input overflow-hidden h-10">
              {OUTPUT_FORMATS.map((f) => (
                <button
                  key={f}
                  type="button"
                  role="radio"
                  aria-checked={fmt === f}
                  onClick={() => setFmt(f)}
                  className={cn(
                    "text-xs font-medium uppercase transition-colors",
                    fmt === f ? "bg-primary text-primary-foreground" : "bg-background text-muted-foreground hover:bg-accent",
                  )}
                >
                  {f}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="mt-4">
          <span className="text-sm font-medium text-foreground">Send the file as</span>
          <div role="radiogroup" aria-label="Send the file as" className="mt-1 grid grid-cols-2 rounded-md border border-input overflow-hidden h-10">
            {([["file", "File upload"], ["base64", "Base64 (JSON)"]] as const).map(([v, label]) => (
              <button
                key={v}
                type="button"
                role="radio"
                aria-checked={mode === v}
                onClick={() => {
                  setMode(v);
                  setFormError("");
                }}
                className={cn(
                  "text-sm font-medium transition-colors",
                  mode === v ? "bg-primary text-primary-foreground" : "bg-background text-muted-foreground hover:bg-accent",
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4">
          <label className="text-sm font-medium text-foreground" htmlFor="dp-prompt">Prompt</label>
          <Textarea
            id="dp-prompt"
            rows={3}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) run();
            }}
            placeholder="e.g. OCR this · OCR this and list the key dates"
            className="mt-1"
          />
          <div className="mt-2 flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                onClick={() => setPrompt(ex)}
                className="rounded-full border border-border px-3 py-1 text-xs text-muted-foreground hover:border-primary hover:text-foreground"
              >
                {ex}
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-muted-foreground">
            The whole document is always read. If the prompt also asks something, it is answered from the document only.
          </p>
        </div>

        {formError && (
          <div className="mt-4 flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive" role="alert">
            <span className="flex-1 whitespace-pre-wrap break-words">{formError}</span>
            <button type="button" aria-label="Dismiss" onClick={() => setFormError("")}>
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        <Button type="button" className="mt-4 w-full h-11" disabled={busy} onClick={run}>
          {busy ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" /> Working…
            </>
          ) : (
            "Run"
          )}
        </Button>
      </section>

      {/* ============ result ============ */}
      <section className="bg-card border border-border rounded-2xl shadow-sm p-5 min-w-0" aria-live="polite">
        {view === "empty" && (
          <div className="flex min-h-[320px] flex-col items-center justify-center text-center gap-2">
            <FileText className="h-10 w-10 text-muted-foreground/60" />
            <h2 className="text-lg font-semibold text-foreground">No document yet</h2>
            <p className="text-sm text-muted-foreground max-w-sm">
              Attach a file, write a prompt and press <b>Run</b>. The text, answers and downloads appear here.
            </p>
          </div>
        )}

        {view === "progress" && (
          <div className="py-6">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold text-foreground">{progressTitle}</h2>
              <span className="text-sm text-muted-foreground tabular-nums">{elapsed} s</span>
            </div>
            <ol className="mt-4 grid grid-cols-4 gap-2 text-xs">
              {STEPS.map((s, i) => {
                const done = stage === "done" || stepIndex > i;
                const now = stepIndex === i && stage !== "done";
                return (
                  <li
                    key={s.key}
                    className={cn(
                      "rounded-md border px-2 py-1.5 text-center",
                      done && "border-primary/40 bg-primary/10 text-primary",
                      now && "border-primary bg-primary text-primary-foreground",
                      !done && !now && "border-border text-muted-foreground",
                    )}
                  >
                    {s.label}
                  </li>
                );
              })}
            </ol>
            <div className="mt-4 h-2 w-full rounded-full bg-muted overflow-hidden">
              <span className="block h-full bg-primary transition-all duration-500" style={{ width: `${Math.round(frac * 100)}%` }} />
            </div>
            <p className="mt-3 text-sm text-muted-foreground">{progressMsg}</p>
          </div>
        )}

        {view === "failed" && (
          <div className="rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive" role="alert">
            <b className="block mb-1">The document could not be processed</b>
            <span className="whitespace-pre-wrap break-words">{failMsg}</span>
          </div>
        )}

        {view === "result" && result && <DocumentParserResult key={result.job_id} result={result} />}
      </section>
    </div>
  );
}
