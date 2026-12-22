"use client";

import { useCallback, useEffect, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  AlertCircle,
  Loader2,
  MessageSquare,
  PlugZap,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { getJWTToken } from "@/lib/api/api-client";

// ── types ───────────────────────────────────────────────────────────────────────
interface BuiltinTool {
  name: string;
  title: string;
  description: string;
  sample_prompt: string;
  last_fetched_at: string | null;
  cached_entries: number;
}

interface BuiltinResponse {
  success: boolean;
  server: "ok" | "error";
  tools: BuiltinTool[];
  error?: string;
}

interface Connector {
  id: string;
  name: string;
  slug: string;
  url: string;
  enabled: boolean;
  status: "ok" | "error" | null;
  error: string | null;
  has_token: boolean;
  last_checked: string | null;
  tools: { name: string; description: string }[];
}

interface MCPConnectorModalProps {
  isOpen: boolean;
  onClose: () => void;
  /** Put a prompt into the chat box. */
  onAskInChat?: (prompt: string) => void;
}

/** Same auth as the chat: Bearer JWT when available, plus X-Session-Id. */
async function authHeaders(): Promise<Record<string, string>> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Session-Id": getSessionId(),
  };
  try {
    const token = await getJWTToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  } catch {
    /* fall back to session header only */
  }
  return headers;
}

function formatTime(iso: string | null, prefix: string, empty: string): string {
  if (!iso) return empty;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : `${prefix} ${d.toLocaleString()}`;
}

function ErrorBox({ text }: { text: string }) {
  return (
    <div className="flex gap-2 p-3 rounded-md bg-red-100 dark:bg-red-900/20 text-red-700 dark:text-red-300 text-sm">
      <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" aria-hidden />
      <span>{text}</span>
    </div>
  );
}

/**
 * MCP connectors available to the chat: the built-in NSE India connector, plus MCP servers the
 * user adds (name + URL + optional token). Added connectors are private to the user; mention one
 * in chat as "@name" to use it.
 */
export function MCPConnectorModal({ isOpen, onClose, onAskInChat }: MCPConnectorModalProps) {
  const [loginId, setLoginId] = useState<string>("");
  const [builtin, setBuiltin] = useState<BuiltinResponse | null>(null);
  const [connectors, setConnectors] = useState<Connector[]>([]);
  const [loading, setLoading] = useState(false);
  const [listError, setListError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  // Master switch: when false, the chat uses no MCP connector at all (built-in NSE included).
  const [mcpEnabled, setMcpEnabled] = useState<boolean>(true);
  const [savingSwitch, setSavingSwitch] = useState(false);

  // add form
  const [showForm, setShowForm] = useState(false);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [token, setToken] = useState("");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [added, setAdded] = useState<Connector | null>(null);

  const resetForm = () => {
    setName("");
    setUrl("");
    setToken("");
    setAddError(null);
  };

  const load = useCallback(async () => {
    setLoading(true);
    setListError(null);
    const id = (await getLoginId()) || "";
    setLoginId(id);
    const [b, c] = await Promise.allSettled([
      fetch("/api/mcp/tools", { cache: "no-store", headers: await authHeaders() }).then((r) => r.json()),
      id
        ? fetch(`/api/mcp/connectors?loginId=${encodeURIComponent(id)}`, {
            cache: "no-store",
            headers: await authHeaders(),
          }).then((r) => r.json())
        : Promise.resolve({ success: false, error: "Could not identify the user." }),
    ]);
    setBuiltin(
      b.status === "fulfilled"
        ? (b.value as BuiltinResponse)
        : { success: false, server: "error", tools: [], error: "Could not reach the server." },
    );
    if (c.status === "fulfilled" && c.value?.success) {
      setConnectors(c.value.connectors as Connector[]);
      setMcpEnabled(c.value.mcp_enabled !== false);
    } else {
      setListError((c.status === "fulfilled" && c.value?.error) || "Could not load your connectors.");
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    if (isOpen) {
      void load();
    } else {
      setShowForm(false);
      setAdded(null);
      resetForm();
    }
  }, [isOpen, load]);

  const handleAdd = async () => {
    setAddError(null);
    setAdded(null);
    if (!name.trim() || !url.trim()) {
      setAddError("Enter a name and the MCP server URL.");
      return;
    }
    setAdding(true);
    try {
      const res = await fetch("/api/mcp/connectors", {
        method: "POST",
        headers: await authHeaders(),
        body: JSON.stringify({ loginId, name: name.trim(), url: url.trim(), token: token.trim() || undefined }),
      });
      const data = await res.json();
      if (!data?.success) {
        setAddError(data?.error || "The connector could not be added.");
        return;
      }
      setAdded(data.connector as Connector);
      setConnectors((prev) => [...prev, data.connector as Connector]);
      resetForm();
      setShowForm(false);
    } catch {
      setAddError("The server could not be reached.");
    } finally {
      setAdding(false);
    }
  };

  const mutate = async (c: Connector, action: "toggle" | "refresh" | "remove") => {
    setBusyId(c.id);
    try {
      if (action === "remove") {
        const res = await fetch(
          `/api/mcp/connectors/${encodeURIComponent(c.id)}?loginId=${encodeURIComponent(loginId)}`,
          { method: "DELETE", headers: await authHeaders() },
        );
        if ((await res.json())?.success) {
          setConnectors((prev) => prev.filter((x) => x.id !== c.id));
          if (added?.id === c.id) setAdded(null);
        }
        return;
      }
      const res =
        action === "toggle"
          ? await fetch(`/api/mcp/connectors/${encodeURIComponent(c.id)}`, {
              method: "PATCH",
              headers: await authHeaders(),
              body: JSON.stringify({ loginId, enabled: !c.enabled }),
            })
          : await fetch(`/api/mcp/connectors/${encodeURIComponent(c.id)}/refresh`, {
              method: "POST",
              headers: await authHeaders(),
              body: JSON.stringify({ loginId }),
            });
      const data = await res.json();
      if (data?.connector) {
        setConnectors((prev) => prev.map((x) => (x.id === c.id ? (data.connector as Connector) : x)));
      }
    } finally {
      setBusyId(null);
    }
  };

  const toggleMcp = async (next: boolean) => {
    setSavingSwitch(true);
    const previous = mcpEnabled;
    setMcpEnabled(next); // optimistic
    try {
      const res = await fetch("/api/mcp/settings", {
        method: "PUT",
        headers: await authHeaders(),
        body: JSON.stringify({ loginId, enabled: next }),
      });
      const data = await res.json();
      if (!data?.success) {
        setMcpEnabled(previous);
        setListError(data?.error || "Could not change the setting.");
      } else {
        setMcpEnabled(data.mcp_enabled !== false);
      }
    } catch {
      setMcpEnabled(previous);
      setListError("The server could not be reached.");
    } finally {
      setSavingSwitch(false);
    }
  };

  const builtinOk = builtin?.server === "ok";

  return (
    <Dialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-[600px] max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <PlugZap className="h-5 w-5" aria-hidden />
            MCP Connectors
          </DialogTitle>
          <DialogDescription>
            Tools from these MCP servers are available in your chat. Mention a connector you added as{" "}
            <span className="font-mono">@name</span> to use it.
          </DialogDescription>
        </DialogHeader>

        {/* ── Master switch ───────────────────────────────────────────────── */}
        <div className="flex items-start justify-between gap-4 rounded-md border p-3">
          <div className="min-w-0">
            <Label htmlFor="mcp-master" className="font-semibold">Use MCP connectors in chat</Label>
            <p className="text-xs text-muted-foreground mt-0.5">
              {mcpEnabled
                ? "On — questions that mention a connector (or about NSE board/management) use its tools."
                : "Off — chat works normally and never calls a connector, including the built-in NSE one."}
            </p>
          </div>
          <Switch
            id="mcp-master"
            checked={mcpEnabled}
            onCheckedChange={(v) => void toggleMcp(v)}
            disabled={savingSwitch || !loginId}
            aria-label="Use MCP connectors in chat"
          />
        </div>

        {/* ── Your connectors ─────────────────────────────────────────────── */}
        <section className={`grid gap-3 ${mcpEnabled ? "" : "opacity-60"}`}>
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">Your connectors</h3>
            <div className="flex gap-1">
              <Button type="button" variant="ghost" size="sm" onClick={() => void load()} disabled={loading}>
                <RefreshCw className={`h-4 w-4 mr-1 ${loading ? "animate-spin" : ""}`} aria-hidden />
                Refresh
              </Button>
              {!showForm && (
                <Button type="button" size="sm" onClick={() => { setShowForm(true); setAdded(null); }}>
                  <Plus className="h-4 w-4 mr-1" aria-hidden />
                  Add connector
                </Button>
              )}
            </div>
          </div>

          {showForm && (
            <div className="grid gap-3 rounded-md border p-3">
              <div className="grid gap-1.5">
                <Label htmlFor="mcp-name">Name</Label>
                <Input
                  id="mcp-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Market Data"
                  maxLength={40}
                  disabled={adding}
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="mcp-url">MCP server URL</Label>
                <Input
                  id="mcp-url"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="http://10.10.1.25:8000/mcp"
                  disabled={adding}
                />
                <span className="text-xs text-muted-foreground">
                  Streamable HTTP (…/mcp) or SSE (…/sse) endpoint of an internal MCP server, for example
                  {" "}<span className="font-mono">http://&lt;ip&gt;:&lt;port&gt;/mcp</span>. Servers outside the
                  internal network need https://.
                </span>
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="mcp-token">Access token (optional)</Label>
                <Input
                  id="mcp-token"
                  type="password"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder="Sent as: Authorization: Bearer <token>"
                  autoComplete="off"
                  disabled={adding}
                />
              </div>
              {addError && <ErrorBox text={addError} />}
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => { setShowForm(false); resetForm(); }}
                  disabled={adding}
                >
                  Cancel
                </Button>
                <Button type="button" onClick={() => void handleAdd()} disabled={adding}>
                  {adding ? (
                    <>
                      <Loader2 className="h-4 w-4 mr-1 animate-spin" aria-hidden />
                      Connecting…
                    </>
                  ) : (
                    "Connect"
                  )}
                </Button>
              </div>
            </div>
          )}

          {added && (
            <div className="p-3 rounded-md bg-green-100 dark:bg-green-900/20 text-green-800 dark:text-green-300 text-sm">
              Connected to <b>{added.name}</b> — {added.tools.length} tool{added.tools.length === 1 ? "" : "s"} available.
              Ask in chat with <span className="font-mono">@{added.slug}</span>.
            </div>
          )}

          {listError && <ErrorBox text={listError} />}

          {!loading && !listError && connectors.length === 0 && !showForm && (
            <p className="text-sm text-muted-foreground">No connectors yet. Add an MCP server to use its tools in chat.</p>
          )}

          <ul className="grid gap-3">
            {connectors.map((c) => (
              <li key={c.id} className="rounded-md border p-3 grid gap-2">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 font-medium">
                      <span
                        className={`inline-block h-2.5 w-2.5 rounded-full ${c.status === "ok" ? "bg-green-500" : "bg-red-500"}`}
                        aria-label={c.status === "ok" ? "online" : "error"}
                      />
                      {c.name}
                      <span className="text-xs font-mono text-muted-foreground">@{c.slug}</span>
                    </div>
                    <div className="text-xs text-muted-foreground truncate" title={c.url}>{c.url}</div>
                    <div className="text-xs text-muted-foreground">
                      {formatTime(c.last_checked, "Checked", "Not checked")}
                      {c.has_token ? " · token saved" : ""}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <Switch
                      checked={c.enabled}
                      onCheckedChange={() => void mutate(c, "toggle")}
                      disabled={busyId === c.id}
                      aria-label={c.enabled ? "Disable in chat" : "Enable in chat"}
                    />
                  </div>
                </div>
                {c.error && <ErrorBox text={c.error} />}
                {c.tools.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {c.tools.map((t) => (
                      <span
                        key={t.name}
                        title={t.description}
                        className="text-xs font-mono rounded bg-muted px-1.5 py-0.5"
                      >
                        {t.name}
                      </span>
                    ))}
                  </div>
                )}
                <div className="flex justify-end gap-1">
                  {onAskInChat && c.enabled && mcpEnabled && (
                    <Button type="button" size="sm" onClick={() => onAskInChat(`@${c.slug} `)}>
                      <MessageSquare className="h-4 w-4 mr-1" aria-hidden />
                      Ask in chat
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void mutate(c, "refresh")}
                    disabled={busyId === c.id}
                    title="Reconnect and reload tools"
                  >
                    <RefreshCw className={`h-4 w-4 ${busyId === c.id ? "animate-spin" : ""}`} aria-hidden />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void mutate(c, "remove")}
                    disabled={busyId === c.id}
                    title="Remove connector"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden />
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </section>

        {/* ── Built-in: NSE India ─────────────────────────────────────────── */}
        <section className={`grid gap-3 border-t pt-4 ${mcpEnabled ? "" : "opacity-60"}`}>
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">Built-in: NSE India</h3>
            <span className="flex items-center gap-2 text-xs">
              <span
                className={`inline-block h-2.5 w-2.5 rounded-full ${loading ? "bg-gray-400" : builtinOk ? "bg-green-500" : "bg-red-500"}`}
                aria-hidden
              />
              {loading ? "Checking…" : builtinOk ? "Online" : "Unavailable"}
            </span>
          </div>
          {!loading && builtin && !builtinOk && <ErrorBox text={builtin.error || "The MCP server could not be started."} />}
          <ul className="grid gap-2">
            {(builtin?.tools || []).map((t) => (
              <li key={t.name} className="rounded-md border p-3 flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="font-medium">{t.title}</div>
                  <div className="text-xs text-muted-foreground">
                    {formatTime(t.last_fetched_at, "Last fetched", "Not fetched yet")}
                    {t.cached_entries > 0 ? ` · ${t.cached_entries} entries` : ""}
                  </div>
                </div>
                {t.sample_prompt && onAskInChat && mcpEnabled && (
                  <Button type="button" size="sm" variant="outline" className="shrink-0" onClick={() => onAskInChat(t.sample_prompt)}>
                    <MessageSquare className="h-4 w-4 mr-1" aria-hidden />
                    Ask in chat
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </section>

        <div className="flex justify-end">
          <Button type="button" variant="outline" onClick={onClose}>
            Close
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
