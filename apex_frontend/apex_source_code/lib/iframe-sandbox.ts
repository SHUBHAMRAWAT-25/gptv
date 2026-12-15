/**
 * Restrictive iframe sandbox for in-app blob PDF/HTML embeds (same-origin blob: URLs).
 * - allow-same-origin: required for blob: URLs created by the parent app
 * - allow-scripts: required for the browser's built-in PDF viewer
 * Omits navigation, popups, forms, and top-level browsing.
 */
export const BLOB_DOCUMENT_IFRAME_SANDBOX =
  "allow-same-origin allow-scripts allow-forms allow-popups" as const;

export const BLOB_DOCUMENT_IFRAME_REFERRER_POLICY = "no-referrer" as const;