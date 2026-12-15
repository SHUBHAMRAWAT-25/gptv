// xssGuards.js
export const hasXSS = (value: string) => {
  if (!value) {
    return false;
  }
  const v = String(value);

  // Common dangerous patterns
  const patterns = [
    /<\s*script\b[^>]*>[\s\S]*?<\s*\/\s*script\s*>/gi, // <script>...</script>
    /<\s*script\b/gi,                                  // opening <script
    /\bon\w+\s*=\s*["'][\s\S]*?["']/gi,                // onload="..." / onclick='...'
    /\bjavascript\s*:/gi,                              // javascript: in href/src/URL
    /<\s*iframe\b/gi,                                  // <iframe ...
    /<\s*img\b[^>]*\bonerror\b/gi,                     // <img ... onerror=...
  ];

  return patterns.some((re) => re.test(v));
};

// Optional: hard-strip angle brackets (use only if your fields should never allow < or >)
export const stripAngleBrackets = (value = "") => value.replace(/[<>]/g, "");
