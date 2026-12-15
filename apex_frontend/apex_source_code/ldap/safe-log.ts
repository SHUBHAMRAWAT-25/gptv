/**
 * Sanitize values before writing to stdout/stderr to prevent log forging
 * (injected newlines / control chars that fake audit entries).
 */

const LOG_FIELD_MAX = 2000;

/** C0/C1 control chars except tab (handled separately). */
const CONTROL_CHAR_RE = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F]/g;

export function sanitizeLogString(
  raw: string,
  maxLen: number = LOG_FIELD_MAX
): string {
  const escaped = raw
    .replace(/\r\n|\r|\n/g, "\\n")
    .replace(/\t/g, "\\t")
    .replace(CONTROL_CHAR_RE, "");
  return escaped.length > maxLen ? `${escaped.slice(0, maxLen)}…` : escaped;
}

export function sanitizeLogValue(
  value: unknown,
  maxLen: number = LOG_FIELD_MAX
): string {
  if (value === null || value === undefined) return String(value);
  if (value instanceof Error) {
    const base = `${value.name}: ${value.message}`;
    const tail = value.stack?.split("\n").slice(1).join("\\n");
    return sanitizeLogString(tail ? `${base}\\n${tail}` : base, maxLen);
  }
  if (typeof value === "string") return sanitizeLogString(value, maxLen);
  if (
    typeof value === "number" ||
    typeof value === "boolean" ||
    typeof value === "bigint"
  ) {
    return String(value);
  }
  try {
    return sanitizeLogString(JSON.stringify(value), maxLen);
  } catch {
    return sanitizeLogString(String(value), maxLen);
  }
}

function emit(
  level: "log" | "info" | "warn" | "error",
  args: unknown[]
): void {
  console[level](...args.map((arg) => sanitizeLogValue(arg)));
}

/** Application logger — always sanitizes arguments (including upstream response bodies). */
export const log = {
  log: (...args: unknown[]) => emit("log", args),
  info: (...args: unknown[]) => emit("info", args),
  warn: (...args: unknown[]) => emit("warn", args),
  error: (...args: unknown[]) => emit("error", args),
};
