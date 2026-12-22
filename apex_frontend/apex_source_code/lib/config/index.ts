// Configuration management for Apex UI
// This module provides a centralized way to access configuration values
// from environment variables

// ============================================================================
// Configuration Interfaces
// ============================================================================

export interface ApiConfig {
  baseUrl: string;
  healthCheck: {
    timeout: number;
    checkInterval: number;
    initialTimeout: number;
  };
}

export interface SessionConfig {
  storageKey: string;
  timeoutMinutes: number;
  maxMessages: number;
}

export interface ChatConfig {
  maxCharacters: number;
  maxAttachments: number;
  maxFileSize: number;
  uploadTimeout: number;
  streamPollInterval: number;
  maxPollDuration: number;
  defaultConversationName: string;
  previewLength: number;
}

export interface AssistantModeConfig {
  enabled: boolean;
  hint?: string;
  allowedFileTypes?: string[];
  prependInstruction?: string;
  description: string;
  wizardEnabled?: boolean;
}

export interface AssistantModesConfig {
  emailAssistant: AssistantModeConfig;
  imageSummary: AssistantModeConfig;
  pdfSummary: AssistantModeConfig;
  codeDebugger: AssistantModeConfig;
  meetingNotes: AssistantModeConfig;
  presentation: AssistantModeConfig;
  deepResearch: AssistantModeConfig;
}

export interface SidebarConfig {
  width: number;
  animationDuration: number;
}

export interface HeaderConfig {
  height: number;
  animationDuration: number;
}

export interface ChatAreaConfig {
  scrollButtonOffset: number;
  collapseThreshold: number;
  expandThreshold: number;
}

export interface WelcomeScreenConfig {
  headerVisiblePadding: number;
  headerHiddenPadding: number;
}

export interface UiConfig {
  sidebar: SidebarConfig;
  header: HeaderConfig;
  chatArea: ChatAreaConfig;
  welcomeScreen: WelcomeScreenConfig;
  colors: {
    primary: string;
    secondary: string;
    background: string;
    foreground: string;
  };
  zIndex: {
    bubbleContainer: number;
    header: number;
    sidebar: number;
  };
  bubbleScrollAmount: number;
  bubbleButtonSize: number;
}

export interface ThemeConfig {
  default: "light" | "dark";
  enableSystem: boolean;
  storageKey: string;
}

export interface TourStep {
  id: string;
  title: string;
  description: string;
}

export interface TourConfig {
  enabled: boolean;
  storageKey: string;
  steps: TourStep[];
}

export interface LoggingConfig {
  verbose: boolean;
  level: "debug" | "info" | "warn" | "error";
  maxEntries: number;
}

export interface FeatureFlags {
  chatHistory: boolean;
  fileUpload: boolean;
  followUpQuestions: boolean;
  summaryGeneration: boolean;
  messageEditing: boolean;
  chatRegeneration: boolean;
  exportEnabled: boolean;
  pdfGeneration: boolean;
  pdfPreview: boolean;
  pdfDownload: boolean;
  pdfExport: boolean;
  pdfWatermarking: boolean;
  pdfSigning: boolean;
  pdfAccessControl: boolean;
  pdfAuditLogging: boolean;
  pdfCaching: boolean;
}

export interface PdfConfig {
  maxContentSize: number;
  maxFileSize: number;
  generationTimeout: number;
  maxPages: number;
  sanitizationLevel: "none" | "basic" | "strict";
  allowHtmlInPdfs: boolean;
  requireBackendGeneration: boolean;
  logGenerationActivities: boolean;
  pdfServiceEndpoint: string;
  cacheTtl: number;
  allowPdfExportFromChat: boolean;
  pdfExportFormats: string[];
  watermarkText: string;
  watermarkEnabled: boolean;
  signingEnabled: boolean;
  rateLimits: {
    maxRequests: number;
    windowMs: number;
  };
  accessControlEnabled: boolean;
  accessControlRules: {
    allowAnonymous: boolean;
    requireAuth: boolean;
    allowedDomains: string[];
  };
  auditLoggingEnabled: boolean;
}

export interface SecurityConfig {
  jwtExpiration: number;
  jwtClockTolerance: number;
  jwtBypass: boolean;
  cspEnabled: boolean;
  xFrameOptions: string;
  xContentTypeOptions: string;
  referrerPolicy: string;
}

export interface AccessibilityConfig {
  keyboardNavigation: boolean;
  screenReader: boolean;
  modalFocus: boolean;
}

export interface AppConfig {
  api: ApiConfig;
  session: SessionConfig;
  chat: ChatConfig;
  assistantModes: AssistantModesConfig;
  ui: UiConfig;
  theme: ThemeConfig;
  tour: TourConfig;
  logging: LoggingConfig;
  features: FeatureFlags;
  security: SecurityConfig;
  accessibility: AccessibilityConfig;
  pdf: PdfConfig;
}

// ============================================================================
// Default Configuration
// ============================================================================

const defaultConfig: AppConfig = {
  api: {
    baseUrl: "http://127.0.0.1:5001",
    healthCheck: {
      timeout: 15000,
      checkInterval: 30000,
      initialTimeout: 10000,
    },
  },
  session: {
    storageKey: "session_id",
    timeoutMinutes: 60,
    maxMessages: 20,
  },
  chat: {
    maxCharacters: 81920,
    maxAttachments: 5,
    maxFileSize: 524288000,  // 500 MB
    uploadTimeout: 60000,
    streamPollInterval: 2000,
    maxPollDuration: 900000,
    defaultConversationName: "New Chat",
    previewLength: 100,
  },
  assistantModes: {
    emailAssistant: {
      enabled: true,
      hint: "CONTROL_KEY-dialog_002|tone-Formal|style-Concise|attributes-Clarity,Organization,Professionalism|purpose-Informational/Update|audience-Colleague/Peer|format-Text-only",
      allowedFileTypes: [".eml", ".msg"],
      description: "Assistant to help you write emails",
    },
    imageSummary: {
      enabled: true,
      hint: "image summary",
      allowedFileTypes: [".png", ".jpeg", ".jpg", ".webp", ".gif"],
      description: "Extract information from images",
    },
    pdfSummary: {
      enabled: true,
      hint: "pdf summary",
      allowedFileTypes: [".pdf"],
      description: "Summarize PDF documents",
    },
    codeDebugger: {
      enabled: true,
      hint: "code debugger",
      prependInstruction: "Act like you are a senior developer and debug this code",
      description: "Debug and fix code issues",
    },
    meetingNotes: {
      enabled: true,
      hint: "CONTROL_KEY-mom|request_type-bubble",
      allowedFileTypes: [".txt", ".docx", ".pdf", ".doc", ".vtt", ".srt"],
      description: "Summarize and organize meeting notes",
    },
    presentation: {
      enabled: true,
      hint: "presentation",
      description: "Create a PowerPoint from your topic or uploads",
      wizardEnabled: true,
    },
    deepResearch: {
      enabled: true,
      hint: "deep research",
      description: "Multi-phase research with tools",
    },
  },
  ui: {
    sidebar: {
      width: 280,
      animationDuration: 300,
    },
    header: {
      height: 52,
      animationDuration: 300,
    },
    chatArea: {
      scrollButtonOffset: 48,
      collapseThreshold: 120,
      expandThreshold: 16,
    },
    welcomeScreen: {
      headerVisiblePadding: 180,
      headerHiddenPadding: 0,
    },
    colors: {
      primary: "#3A2E7D",
      secondary: "#F5F5F5",
      background: "#FFFFFF",
      foreground: "#1A1A1A",
    },
    zIndex: {
      bubbleContainer: 1031,
      header: 30,
      sidebar: 40,
    },
    bubbleScrollAmount: 200,
    bubbleButtonSize: 40,
  },
  theme: {
    default: "light",
    enableSystem: true,
    storageKey: "theme",
  },
  tour: {
    enabled: true,
    storageKey: "apex_tour_completed",
    steps: [
      { id: "tour-nse-gpt-card", title: "NSE GPT", description: "Main AI assistant for intelligent conversations" },
      { id: "tour-image-summary-card", title: "Document Parser", description: "Extract text from documents and images, with cited answers" },
      { id: "tour-helpdesk-chatbot-card", title: "Helpdesk Chatbot", description: "NSE circulars and policy Q&A via APEX helpdesk service" },
      { id: "tour-marketplace-card", title: "Marketplace", description: "Discover and download approved AI agent YAML workflows" },
    ],
  },
  logging: {
    verbose: false,
    level: "info",
    maxEntries: 1000,
  },
  features: {
    chatHistory: true,
    fileUpload: true,
    followUpQuestions: true,
    summaryGeneration: true,
    messageEditing: true,
    chatRegeneration: true,
    exportEnabled: true,
    pdfGeneration: true,
    pdfPreview: true,
    pdfDownload: true,
    pdfExport: true,
    pdfWatermarking: true,
    pdfSigning: true,
    pdfAccessControl: true,
    pdfAuditLogging: true,
    pdfCaching: true,
  },
  security: {
    jwtExpiration: 3600,
    jwtClockTolerance: 90,
    jwtBypass: false,
    cspEnabled: true,
    xFrameOptions: "DENY",
    xContentTypeOptions: "nosniff",
    referrerPolicy: "strict-origin-when-cross-origin",
  },
  accessibility: {
    keyboardNavigation: true,
    screenReader: true,
    modalFocus: true,
  },
  pdf: {
    maxContentSize: 10485760, // 10 MB
    maxFileSize: 52428800, // 50 MB
    generationTimeout: 30000, // 30 seconds
    maxPages: 100,
    sanitizationLevel: "basic",
    allowHtmlInPdfs: true,
    requireBackendGeneration: false,
    logGenerationActivities: true,
    pdfServiceEndpoint: "/api/pdf",
    cacheTtl: 3600000, // 1 hour
    allowPdfExportFromChat: true,
    pdfExportFormats: ["pdf", "html", "text"],
    watermarkText: "Confidential - Generated by Apex",
    watermarkEnabled: true,
    signingEnabled: false,
    rateLimits: {
      maxRequests: 100,
      windowMs: 60000, // 1 minute
    },
    accessControlEnabled: true,
    accessControlRules: {
      allowAnonymous: false,
      requireAuth: true,
      allowedDomains: ["*.nseindia.com", "*.apex.com"],
    },
    auditLoggingEnabled: true,
  },
};

// ============================================================================
// Helper Functions
// ============================================================================

function getEnvNumber(key: string, defaultValue: number): number {
  const value = process.env[key];
  if (value !== undefined) {
    const parsed = Number(value);
    if (!isNaN(parsed)) {
      return parsed;
    }
  }
  return defaultValue;
}

function getEnvBoolean(key: string, defaultValue: boolean): boolean {
  const value = process.env[key];
  if (value !== undefined) {
    return value.toLowerCase() === "true" || value === "1" || value.toLowerCase() === "yes";
  }
  return defaultValue;
}

function getEnvString(key: string, defaultValue: string): string {
  const value = process.env[key];
  if (value !== undefined && value.trim() !== "") {
    return value.trim();
  }
  return defaultValue;
}

function getEnvStringArray(key: string, defaultValue: string[]): string[] {
  const value = process.env[key];
  if (value !== undefined) {
    try {
      return JSON.parse(value);
    } catch {
      return defaultValue;
    }
  }
  return defaultValue;
}

// ============================================================================
// Configuration Accessors
// ============================================================================

let _config: AppConfig | null = null;

export function getConfig(): AppConfig {
  if (!_config) {
    _config = {
      api: {
        baseUrl: getEnvString("NEXT_PUBLIC_API_BASE_URL", defaultConfig.api.baseUrl),
        healthCheck: {
          timeout: getEnvNumber("NEXT_PUBLIC_HEALTH_CHECK_TIMEOUT", defaultConfig.api.healthCheck.timeout),
          checkInterval: getEnvNumber("NEXT_PUBLIC_HEALTH_CHECK_INTERVAL", defaultConfig.api.healthCheck.checkInterval),
          initialTimeout: getEnvNumber("NEXT_PUBLIC_HEALTH_CHECK_INITIAL_TIMEOUT", defaultConfig.api.healthCheck.initialTimeout),
        },
      },
      session: {
        storageKey: getEnvString("NEXT_PUBLIC_SESSION_STORAGE_KEY", defaultConfig.session.storageKey),
        timeoutMinutes: getEnvNumber("NEXT_PUBLIC_SESSION_TIMEOUT_MINUTES", defaultConfig.session.timeoutMinutes),
        maxMessages: getEnvNumber("NEXT_PUBLIC_SESSION_MAX_MESSAGES", defaultConfig.session.maxMessages),
      },
      chat: {
        maxCharacters: getEnvNumber("NEXT_PUBLIC_CHAT_MAX_CHARACTERS", defaultConfig.chat.maxCharacters),
        maxAttachments: getEnvNumber("NEXT_PUBLIC_CHAT_MAX_ATTACHMENTS", defaultConfig.chat.maxAttachments),
        maxFileSize: getEnvNumber("NEXT_PUBLIC_CHAT_MAX_FILE_SIZE", defaultConfig.chat.maxFileSize),
        uploadTimeout: getEnvNumber("NEXT_PUBLIC_CHAT_UPLOAD_TIMEOUT", defaultConfig.chat.uploadTimeout),
        streamPollInterval: getEnvNumber("NEXT_PUBLIC_CHAT_STREAM_POLL_INTERVAL", defaultConfig.chat.streamPollInterval),
        maxPollDuration: getEnvNumber("NEXT_PUBLIC_CHAT_MAX_POLL_DURATION", defaultConfig.chat.maxPollDuration),
        defaultConversationName: getEnvString("NEXT_PUBLIC_CHAT_DEFAULT_CONVERSATION_NAME", defaultConfig.chat.defaultConversationName),
        previewLength: getEnvNumber("NEXT_PUBLIC_CHAT_PREVIEW_LENGTH", defaultConfig.chat.previewLength),
      },
      assistantModes: {
        emailAssistant: {
          enabled: getEnvBoolean("NEXT_PUBLIC_ASSISTANT_EMAIL_ENABLED", defaultConfig.assistantModes.emailAssistant.enabled),
          hint: getEnvString("NEXT_PUBLIC_ASSISTANT_EMAIL_HINT", defaultConfig.assistantModes.emailAssistant.hint),
          allowedFileTypes: getEnvStringArray("NEXT_PUBLIC_ASSISTANT_EMAIL_ALLOWED_TYPES", defaultConfig.assistantModes.emailAssistant.allowedFileTypes),
          description: getEnvString("NEXT_PUBLIC_ASSISTANT_EMAIL_DESCRIPTION", defaultConfig.assistantModes.emailAssistant.description),
        },
        imageSummary: {
          enabled: getEnvBoolean("NEXT_PUBLIC_ASSISTANT_IMAGE_ENABLED", defaultConfig.assistantModes.imageSummary.enabled),
          hint: getEnvString("NEXT_PUBLIC_ASSISTANT_IMAGE_HINT", defaultConfig.assistantModes.imageSummary.hint),
          allowedFileTypes: getEnvStringArray("NEXT_PUBLIC_ASSISTANT_IMAGE_ALLOWED_TYPES", defaultConfig.assistantModes.imageSummary.allowedFileTypes),
          description: getEnvString("NEXT_PUBLIC_ASSISTANT_IMAGE_DESCRIPTION", defaultConfig.assistantModes.imageSummary.description),
        },
        pdfSummary: {
          enabled: getEnvBoolean("NEXT_PUBLIC_ASSISTANT_PDF_ENABLED", defaultConfig.assistantModes.pdfSummary.enabled),
          hint: getEnvString("NEXT_PUBLIC_ASSISTANT_PDF_HINT", defaultConfig.assistantModes.pdfSummary.hint),
          allowedFileTypes: getEnvStringArray("NEXT_PUBLIC_ASSISTANT_PDF_ALLOWED_TYPES", defaultConfig.assistantModes.pdfSummary.allowedFileTypes),
          description: getEnvString("NEXT_PUBLIC_ASSISTANT_PDF_DESCRIPTION", defaultConfig.assistantModes.pdfSummary.description),
        },
        codeDebugger: {
          enabled: getEnvBoolean("NEXT_PUBLIC_ASSISTANT_CODE_ENABLED", defaultConfig.assistantModes.codeDebugger.enabled),
          hint: getEnvString("NEXT_PUBLIC_ASSISTANT_CODE_HINT", defaultConfig.assistantModes.codeDebugger.hint),
          prependInstruction: getEnvString("NEXT_PUBLIC_ASSISTANT_CODE_PREPEND_INSTRUCTION", defaultConfig.assistantModes.codeDebugger.prependInstruction),
          description: getEnvString("NEXT_PUBLIC_ASSISTANT_CODE_DESCRIPTION", defaultConfig.assistantModes.codeDebugger.description),
        },
        meetingNotes: {
          enabled: getEnvBoolean("NEXT_PUBLIC_ASSISTANT_MEETING_ENABLED", defaultConfig.assistantModes.meetingNotes.enabled),
          hint: getEnvString("NEXT_PUBLIC_ASSISTANT_MEETING_HINT", defaultConfig.assistantModes.meetingNotes.hint),
          allowedFileTypes: getEnvStringArray("NEXT_PUBLIC_ASSISTANT_MEETING_ALLOWED_TYPES", defaultConfig.assistantModes.meetingNotes.allowedFileTypes),
          description: getEnvString("NEXT_PUBLIC_ASSISTANT_MEETING_DESCRIPTION", defaultConfig.assistantModes.meetingNotes.description),
        },
        presentation: {
          enabled: getEnvBoolean("NEXT_PUBLIC_ASSISTANT_PRESENTATION_ENABLED", defaultConfig.assistantModes.presentation.enabled),
          hint: getEnvString("NEXT_PUBLIC_ASSISTANT_PRESENTATION_HINT", defaultConfig.assistantModes.presentation.hint),
          description: getEnvString("NEXT_PUBLIC_ASSISTANT_PRESENTATION_DESCRIPTION", defaultConfig.assistantModes.presentation.description),
          wizardEnabled: getEnvBoolean("NEXT_PUBLIC_ASSISTANT_PRESENTATION_WIZARD_ENABLED", defaultConfig.assistantModes.presentation.wizardEnabled ?? true),
        },
        deepResearch: {
          enabled: getEnvBoolean("NEXT_PUBLIC_ASSISTANT_RESEARCH_ENABLED", defaultConfig.assistantModes.deepResearch.enabled),
          hint: getEnvString("NEXT_PUBLIC_ASSISTANT_RESEARCH_HINT", defaultConfig.assistantModes.deepResearch.hint),
          description: getEnvString("NEXT_PUBLIC_ASSISTANT_RESEARCH_DESCRIPTION", defaultConfig.assistantModes.deepResearch.description),
        },
      },
      ui: {
        sidebar: {
          width: getEnvNumber("NEXT_PUBLIC_UI_SIDEBAR_WIDTH", defaultConfig.ui.sidebar.width),
          animationDuration: getEnvNumber("NEXT_PUBLIC_UI_SIDEBAR_ANIMATION_DURATION", defaultConfig.ui.sidebar.animationDuration),
        },
        header: {
          height: getEnvNumber("NEXT_PUBLIC_UI_HEADER_HEIGHT", defaultConfig.ui.header.height),
          animationDuration: getEnvNumber("NEXT_PUBLIC_UI_HEADER_ANIMATION_DURATION", defaultConfig.ui.header.animationDuration),
        },
        chatArea: {
          scrollButtonOffset: getEnvNumber("NEXT_PUBLIC_UI_CHAT_SCROLL_OFFSET", defaultConfig.ui.chatArea.scrollButtonOffset),
          collapseThreshold: getEnvNumber("NEXT_PUBLIC_UI_CHAT_COLLAPSE_THRESHOLD", defaultConfig.ui.chatArea.collapseThreshold),
          expandThreshold: getEnvNumber("NEXT_PUBLIC_UI_CHAT_EXPAND_THRESHOLD", defaultConfig.ui.chatArea.expandThreshold),
        },
        welcomeScreen: {
          headerVisiblePadding: getEnvNumber("NEXT_PUBLIC_UI_WELCOME_HEADER_VISIBLE_PADDING", defaultConfig.ui.welcomeScreen.headerVisiblePadding),
          headerHiddenPadding: getEnvNumber("NEXT_PUBLIC_UI_WELCOME_HEADER_HIDDEN_PADDING", defaultConfig.ui.welcomeScreen.headerHiddenPadding),
        },
        colors: {
          primary: getEnvString("NEXT_PUBLIC_COLOR_PRIMARY", defaultConfig.ui.colors.primary),
          secondary: getEnvString("NEXT_PUBLIC_COLOR_SECONDARY", defaultConfig.ui.colors.secondary),
          background: getEnvString("NEXT_PUBLIC_COLOR_BACKGROUND", defaultConfig.ui.colors.background),
          foreground: getEnvString("NEXT_PUBLIC_COLOR_FOREGROUND", defaultConfig.ui.colors.foreground),
        },
        zIndex: {
          bubbleContainer: getEnvNumber("NEXT_PUBLIC_Z_INDEX_BUBBLE_CONTAINER", defaultConfig.ui.zIndex.bubbleContainer),
          header: getEnvNumber("NEXT_PUBLIC_Z_INDEX_HEADER", defaultConfig.ui.zIndex.header),
          sidebar: getEnvNumber("NEXT_PUBLIC_Z_INDEX_SIDEBAR", defaultConfig.ui.zIndex.sidebar),
        },
        bubbleScrollAmount: getEnvNumber("NEXT_PUBLIC_BUBBLE_SCROLL_AMOUNT", defaultConfig.ui.bubbleScrollAmount),
        bubbleButtonSize: getEnvNumber("NEXT_PUBLIC_BUBBLE_BUTTON_SIZE", defaultConfig.ui.bubbleButtonSize),
      },
      theme: {
        default: getEnvString("NEXT_PUBLIC_THEME_DEFAULT", defaultConfig.theme.default) as "light" | "dark",
        enableSystem: getEnvBoolean("NEXT_PUBLIC_THEME_ENABLE_SYSTEM", defaultConfig.theme.enableSystem),
        storageKey: getEnvString("NEXT_PUBLIC_THEME_STORAGE_KEY", defaultConfig.theme.storageKey),
      },
      tour: {
        enabled: getEnvBoolean("NEXT_PUBLIC_TOUR_ENABLED", defaultConfig.tour.enabled),
        storageKey: getEnvString("NEXT_PUBLIC_TOUR_STORAGE_KEY", defaultConfig.tour.storageKey),
        steps: defaultConfig.tour.steps,
      },
      logging: {
        verbose: getEnvBoolean("NEXT_PUBLIC_LOGGING_VERBOSE", defaultConfig.logging.verbose),
        level: getEnvString("NEXT_PUBLIC_LOGGING_LEVEL", defaultConfig.logging.level) as "debug" | "info" | "warn" | "error",
        maxEntries: getEnvNumber("NEXT_PUBLIC_LOGGING_MAX_ENTRIES", defaultConfig.logging.maxEntries),
      },
      features: {
        chatHistory: getEnvBoolean("NEXT_PUBLIC_FEATURE_CHAT_HISTORY", defaultConfig.features.chatHistory),
        fileUpload: getEnvBoolean("NEXT_PUBLIC_FEATURE_FILE_UPLOAD", defaultConfig.features.fileUpload),
        followUpQuestions: getEnvBoolean("NEXT_PUBLIC_FEATURE_FOLLOW_UP", defaultConfig.features.followUpQuestions),
        summaryGeneration: getEnvBoolean("NEXT_PUBLIC_FEATURE_SUMMARY", defaultConfig.features.summaryGeneration),
        messageEditing: getEnvBoolean("NEXT_PUBLIC_FEATURE_MESSAGE_EDITING", defaultConfig.features.messageEditing),
        chatRegeneration: getEnvBoolean("NEXT_PUBLIC_FEATURE_CHAT_REGENERATION", defaultConfig.features.chatRegeneration),
        exportEnabled: getEnvBoolean("NEXT_PUBLIC_FEATURE_EXPORT", defaultConfig.features.exportEnabled),
        pdfGeneration: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_GENERATION", defaultConfig.features.pdfGeneration),
        pdfPreview: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_PREVIEW", defaultConfig.features.pdfPreview),
        pdfDownload: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_DOWNLOAD", defaultConfig.features.pdfDownload),
        pdfExport: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_EXPORT", defaultConfig.features.pdfExport),
        pdfWatermarking: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_WATERMARKING", defaultConfig.features.pdfWatermarking),
        pdfSigning: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_SIGNING", defaultConfig.features.pdfSigning),
        pdfAccessControl: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_ACCESS_CONTROL", defaultConfig.features.pdfAccessControl),
        pdfAuditLogging: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_AUDIT_LOGGING", defaultConfig.features.pdfAuditLogging),
        pdfCaching: getEnvBoolean("NEXT_PUBLIC_FEATURE_PDF_CACHING", defaultConfig.features.pdfCaching),
      },
      security: {
        jwtExpiration: getEnvNumber("NEXT_PUBLIC_JWT_EXPIRATION", defaultConfig.security.jwtExpiration),
        jwtClockTolerance: getEnvNumber("NEXT_PUBLIC_JWT_CLOCK_TOLERANCE", defaultConfig.security.jwtClockTolerance),
        jwtBypass: getEnvBoolean("NEXT_PUBLIC_JWT_BYPASS", defaultConfig.security.jwtBypass),
        cspEnabled: getEnvBoolean("NEXT_PUBLIC_SECURITY_CSP_ENABLED", defaultConfig.security.cspEnabled),
        xFrameOptions: getEnvString("NEXT_PUBLIC_SECURITY_X_FRAME_OPTIONS", defaultConfig.security.xFrameOptions),
        xContentTypeOptions: getEnvString("NEXT_PUBLIC_SECURITY_X_CONTENT_TYPE_OPTIONS", defaultConfig.security.xContentTypeOptions),
        referrerPolicy: getEnvString("NEXT_PUBLIC_SECURITY_REFERRER_POLICY", defaultConfig.security.referrerPolicy),
      },
      accessibility: {
        keyboardNavigation: getEnvBoolean("NEXT_PUBLIC_ACCESSIBILITY_KEYBOARD", defaultConfig.accessibility.keyboardNavigation),
        screenReader: getEnvBoolean("NEXT_PUBLIC_ACCESSIBILITY_SCREEN_READER", defaultConfig.accessibility.screenReader),
        modalFocus: getEnvBoolean("NEXT_PUBLIC_ACCESSIBILITY_MODAL_FOCUS", defaultConfig.accessibility.modalFocus),
      },
      pdf: {
        maxContentSize: getEnvNumber("NEXT_PUBLIC_PDF_MAX_CONTENT_SIZE", defaultConfig.pdf.maxContentSize),
        maxFileSize: getEnvNumber("NEXT_PUBLIC_PDF_MAX_FILE_SIZE", defaultConfig.pdf.maxFileSize),
        generationTimeout: getEnvNumber("NEXT_PUBLIC_PDF_GENERATION_TIMEOUT", defaultConfig.pdf.generationTimeout),
        maxPages: getEnvNumber("NEXT_PUBLIC_PDF_MAX_PAGES", defaultConfig.pdf.maxPages),
        sanitizationLevel: getEnvString("NEXT_PUBLIC_PDF_SANITIZATION_LEVEL", defaultConfig.pdf.sanitizationLevel) as "none" | "basic" | "strict",
        allowHtmlInPdfs: getEnvBoolean("NEXT_PUBLIC_PDF_ALLOW_HTML", defaultConfig.pdf.allowHtmlInPdfs),
        requireBackendGeneration: getEnvBoolean("NEXT_PUBLIC_PDF_REQUIRE_BACKEND", defaultConfig.pdf.requireBackendGeneration),
        logGenerationActivities: getEnvBoolean("NEXT_PUBLIC_PDF_LOG_ACTIVITIES", defaultConfig.pdf.logGenerationActivities),
        pdfServiceEndpoint: getEnvString("NEXT_PUBLIC_PDF_SERVICE_ENDPOINT", defaultConfig.pdf.pdfServiceEndpoint),
        cacheTtl: getEnvNumber("NEXT_PUBLIC_PDF_CACHE_TTL", defaultConfig.pdf.cacheTtl),
        allowPdfExportFromChat: getEnvBoolean("NEXT_PUBLIC_PDF_ALLOW_EXPORT", defaultConfig.pdf.allowPdfExportFromChat),
        pdfExportFormats: getEnvStringArray("NEXT_PUBLIC_PDF_EXPORT_FORMATS", defaultConfig.pdf.pdfExportFormats),
        watermarkText: getEnvString("NEXT_PUBLIC_PDF_WATERMARK_TEXT", defaultConfig.pdf.watermarkText),
        watermarkEnabled: getEnvBoolean("NEXT_PUBLIC_PDF_WATERMARK_ENABLED", defaultConfig.pdf.watermarkEnabled),
        signingEnabled: getEnvBoolean("NEXT_PUBLIC_PDF_SIGNING_ENABLED", defaultConfig.pdf.signingEnabled),
        rateLimits: {
          maxRequests: getEnvNumber("NEXT_PUBLIC_PDF_RATE_LIMIT_MAX", defaultConfig.pdf.rateLimits.maxRequests),
          windowMs: getEnvNumber("NEXT_PUBLIC_PDF_RATE_LIMIT_WINDOW", defaultConfig.pdf.rateLimits.windowMs),
        },
        accessControlEnabled: getEnvBoolean("NEXT_PUBLIC_PDF_ACCESS_CONTROL_ENABLED", defaultConfig.pdf.accessControlEnabled),
        accessControlRules: {
          allowAnonymous: getEnvBoolean("NEXT_PUBLIC_PDF_ACCESS_ALLOW_ANONYMOUS", defaultConfig.pdf.accessControlRules.allowAnonymous),
          requireAuth: getEnvBoolean("NEXT_PUBLIC_PDF_ACCESS_REQUIRE_AUTH", defaultConfig.pdf.accessControlRules.requireAuth),
          allowedDomains: getEnvStringArray("NEXT_PUBLIC_PDF_ACCESS_ALLOWED_DOMAINS", defaultConfig.pdf.accessControlRules.allowedDomains),
        },
        auditLoggingEnabled: getEnvBoolean("NEXT_PUBLIC_PDF_AUDIT_LOGGING_ENABLED", defaultConfig.pdf.auditLoggingEnabled),
      },
    };
  }
  return _config;
}

// ============================================================================
// Convenience Functions
// ============================================================================

export function getApiConfig(): ApiConfig {
  return getConfig().api;
}

export function getSessionConfig(): SessionConfig {
  return getConfig().session;
}

export function getChatConfig(): ChatConfig {
  return getConfig().chat;
}

export function getAssistantModeConfig(mode: string): AssistantModeConfig | undefined {
  return (getConfig().assistantModes as any)[mode];
}

export function getUiConfig(): UiConfig {
  return getConfig().ui;
}

export function getThemeConfig(): ThemeConfig {
  return getConfig().theme;
}

export function getTourConfig(): TourConfig {
  return getConfig().tour;
}

export function getLoggingConfig(): LoggingConfig {
  return getConfig().logging;
}

export function getFeatureFlags(): FeatureFlags {
  return getConfig().features;
}

export function getSecurityConfig(): SecurityConfig {
  return getConfig().security;
}

export function getAccessibilityConfig(): AccessibilityConfig {
  return getConfig().accessibility;
}

export function isFeatureEnabled(feature: keyof FeatureFlags): boolean {
  return getConfig().features[feature];
}

export function isAssistantModeEnabled(mode: string): boolean {
  const config = (getConfig().assistantModes as any)[mode];
  return config?.enabled ?? false;
}

export function getAllowedFileTypes(mode: string): string[] {
  const config = (getConfig().assistantModes as any)[mode];
  return config?.allowedFileTypes ?? [];
}

export function getAssistantModeHint(mode: string): string | undefined {
  const config = (getConfig().assistantModes as any)[mode];
  return config?.hint;
}

export function getAssistantModePrependInstruction(mode: string): string | undefined {
  const config = (getConfig().assistantModes as any)[mode];
  return config?.prependInstruction;
}

export function getPdfConfig(): PdfConfig {
  return getConfig().pdf;
}

export function isPdfGenerationEnabled(): boolean {
  return getConfig().features.pdfGeneration;
}

export function isPdfPreviewEnabled(): boolean {
  return getConfig().features.pdfPreview;
}

export function isPdfDownloadEnabled(): boolean {
  return getConfig().features.pdfDownload;
}

export function isPdfExportEnabled(): boolean {
  return getConfig().features.pdfExport;
}

export function isPdfWatermarkingEnabled(): boolean {
  return getConfig().features.pdfWatermarking;
}

export function isPdfSigningEnabled(): boolean {
  return getConfig().features.pdfSigning;
}

export function isPdfAccessControlEnabled(): boolean {
  return getConfig().features.pdfAccessControl;
}

export function isPdfAuditLoggingEnabled(): boolean {
  return getConfig().features.pdfAuditLogging;
}

export function isPdfCachingEnabled(): boolean {
  return getConfig().features.pdfCaching;
}

export function requireBackendPdfGeneration(): boolean {
  return getConfig().pdf.requireBackendGeneration;
}

export function getPdfServiceEndpoint(): string {
  return getConfig().pdf.pdfServiceEndpoint;
}

export function getPdfMaxContentSize(): number {
  return getConfig().pdf.maxContentSize;
}

export function getPdfMaxFileSize(): number {
  return getConfig().pdf.maxFileSize;
}

export function getPdfGenerationTimeout(): number {
  return getConfig().pdf.generationTimeout;
}

export function getPdfMaxPages(): number {
  return getConfig().pdf.maxPages;
}

export function getPdfSanitizationLevel(): "none" | "basic" | "strict" {
  return getConfig().pdf.sanitizationLevel;
}

export function allowHtmlInPdfs(): boolean {
  return getConfig().pdf.allowHtmlInPdfs;
}

export function logPdfGenerationActivities(): boolean {
  return getConfig().pdf.logGenerationActivities;
}

export function getPdfCacheTtl(): number {
  return getConfig().pdf.cacheTtl;
}

export function allowPdfExportFromChat(): boolean {
  return getConfig().pdf.allowPdfExportFromChat;
}

export function getPdfExportFormats(): string[] {
  return getConfig().pdf.pdfExportFormats;
}

export function getPdfWatermarkText(): string {
  return getConfig().pdf.watermarkText;
}

export function getPdfRateLimits(): { maxRequests: number; windowMs: number } {
  return getConfig().pdf.rateLimits;
}

export function getPdfAccessControlRules(): {
  allowAnonymous: boolean;
  requireAuth: boolean;
  allowedDomains: string[];
} {
  return getConfig().pdf.accessControlRules;
}