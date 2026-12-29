import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { resolveHelpdeskBaseUrl } from "@/lib/api/backend-url";

const API_BASE_URL = resolveApexBackendBaseUrl();
const HELPDESK_BASE_URL = resolveHelpdeskBaseUrl();
const AUTH_PORT = process.env.AUTH_PORT

export const API_PATHS = {
    healthCheck: `${API_BASE_URL}/health`,
    uploadFile: `${API_BASE_URL}/infra/uploadfile`,
    chat: `${API_BASE_URL}/chat`,
    helpdeskChat: `${HELPDESK_BASE_URL}/api/chat`,
    audit: `${API_BASE_URL}/audit`,
    feedback: `${API_BASE_URL}/feedback`,
    spell: `${API_BASE_URL}/spell`,
    listConversations: `${API_BASE_URL}/list-conversations/{Conversation}`,
    loadConversation: `${API_BASE_URL}/conversations`,
    saveConversation: `${API_BASE_URL}/save-conversation/{Conversation}`,
    deleteConversation: `${API_BASE_URL}/delete-conversation/{Conversation}`,
    clearConversationHistory: `${API_BASE_URL}/clear-conversation-history/{Conversation}`,
    getLogin: `${API_BASE_URL}:${AUTH_PORT}/auth/login`,
};

// ---------------------------------------------------------------------------
// Identity fallbacks — used when loginId/sessionId are missing from a request.
// These match the values the backend expects for anonymous / unauthenticated calls.
// ---------------------------------------------------------------------------
export const DEFAULT_LOGIN_ID = "default_user";
export const NULL_SESSION_UUID = "00000000-0000-0000-0000-000000000000";

// ---------------------------------------------------------------------------
// JWT
// ---------------------------------------------------------------------------
export const JWT_TTL_SECONDS = 300;
export const JWT_FALLBACK_TIMEOUT_MS = 8_000; // max wait for a fresh JWT before giving up

// ---------------------------------------------------------------------------
// UI timers
// ---------------------------------------------------------------------------
export const COPY_RESET_DELAY_MS = 2_000;       // "Copied!" indicator auto-reset
export const BLOB_URL_REVOKE_DELAY_MS = 5_000;  // delay before revoking object URL after download

// ---------------------------------------------------------------------------
// Enhance-prompt polling
// ---------------------------------------------------------------------------
export const ENHANCE_PROMPT_MAX_ATTEMPTS = 30;
export const ENHANCE_PROMPT_FIRST_POLL_MS = 1_000;
export const ENHANCE_PROMPT_POLL_INTERVAL_MS = 2_000;

