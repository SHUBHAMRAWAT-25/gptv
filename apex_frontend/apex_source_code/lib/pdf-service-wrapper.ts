/**
 * PDF Service Wrapper
 *
 * This module provides a unified interface for PDF generation,
 * abstracting whether the PDF is generated on the frontend or backend.
 *
 * This allows for gradual migration and fallback capabilities.
 */

import {
  generatePdfFromBackend,
  downloadPdfFromBackend,
  previewPdfInIframe,
  createPdfDownloadButton,
  createPdfPreviewButton,
  PdfGenerationStatus,
  PdfGenerationResult,
} from './backend-pdf-service';

/**
 * PDF Generation Strategy
 *
 * Determines whether to use frontend or backend PDF generation
 */
export enum PdfGenerationStrategy {
  BACKEND = 'backend',
  FRONTEND = 'frontend',
  AUTO = 'auto',
}

/**
 * PDF Service Configuration
 */
export interface PdfServiceConfig {
  strategy?: PdfGenerationStrategy;
  fallbackToFrontend?: boolean;
  apiBaseUrl?: string;
}

/**
 * Default configuration
 */
const DEFAULT_CONFIG: PdfServiceConfig = {
  strategy: PdfGenerationStrategy.BACKEND,
  fallbackToFrontend: true,
  apiBaseUrl: 'http://localhost:8000',
};

/**
 * PDF Service
 *
 * Main class for handling PDF generation with fallback capabilities
 */
export class PdfService {
  private config: PdfServiceConfig;

  constructor(config: PdfServiceConfig = {}) {
    this.config = { ...DEFAULT_CONFIG, ...config };
  }

  /**
   * Generate PDF using the configured strategy
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @param filename - Optional filename
   * @returns Promise with PDF result
   */
  async generatePdf(
    content: string,
    title?: string,
    filename?: string
  ): Promise<PdfGenerationResult> {
    try {
      // Try backend first if configured
      if (
        this.config.strategy === PdfGenerationStrategy.BACKEND ||
        this.config.strategy === PdfGenerationStrategy.AUTO
      ) {
        try {
          const { blob, filename: generatedFilename } =
            await generatePdfFromBackend(content, title, filename);
          return {
            status: PdfGenerationStatus.SUCCESS,
            blob,
            filename: generatedFilename,
          };
        } catch (backendError) {
          console.error('Backend PDF generation failed:', backendError);

          // Fallback to frontend if configured
          if (this.config.fallbackToFrontend) {
            console.log('Falling back to frontend PDF generation');
            return this.generatePdfFrontend(content, title, filename);
          }

          throw backendError;
        }
      }

      // Use frontend generation
      return this.generatePdfFrontend(content, title, filename);
    } catch (error) {
      console.error('PDF generation failed:', error);
      return {
        status: PdfGenerationStatus.ERROR,
        error: error as Error,
      };
    }
  }

  /**
   * Generate PDF using frontend approach
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @param filename - Optional filename
   * @returns Promise with PDF result
   */
  private async generatePdfFrontend(
    content: string,
    title?: string,
    filename?: string
  ): Promise<PdfGenerationResult> {
    try {
      // Import frontend PDF generator
      const { createFastPdfFromText, downloadPdf } = await import(
        './fast-pdf-generator'
      );

      const blob = await createFastPdfFromText(content, filename);
      return {
        status: PdfGenerationStatus.SUCCESS,
        blob,
        filename: filename || 'document.pdf',
      };
    } catch (error) {
      console.error('Frontend PDF generation failed:', error);
      throw error;
    }
  }

  /**
   * Download PDF using the configured strategy
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @param filename - Optional filename
   */
  async downloadPdf(
    content: string,
    title?: string,
    filename?: string
  ): Promise<void> {
    console.log('📄 PDF Service: downloadPdf called');
    console.log('   Strategy:', this.config.strategy);
    console.log('   Content length:', content.length);

    try {
      if (
        this.config.strategy === PdfGenerationStrategy.BACKEND ||
        this.config.strategy === PdfGenerationStrategy.AUTO
      ) {
        console.log('   Attempting backend PDF download...');
        try {
          await downloadPdfFromBackend(content, title, filename);
          console.log('✅ Backend PDF download completed');
          return;
        } catch (backendError) {
          console.error('Backend PDF download failed:', backendError);

          if (this.config.fallbackToFrontend) {
            console.log('   Falling back to frontend PDF download');
            await this.downloadPdfFrontend(content, title, filename);
            return;
          }

          throw backendError;
        }
      }

      console.log('   Using frontend PDF download');
      await this.downloadPdfFrontend(content, title, filename);
    } catch (error) {
      console.error('❌ PDF download failed:', error);
      throw error;
    }
  }

  /**
   * Download PDF using frontend approach
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @param filename - Optional filename
   */
  private async downloadPdfFrontend(
    content: string,
    title?: string,
    filename?: string
  ): Promise<void> {
    try {
      const { createFastPdfFromText, downloadPdf } = await import(
        './fast-pdf-generator'
      );

      const blob = await createFastPdfFromText(content, filename);
      downloadPdf(blob, filename);
    } catch (error) {
      console.error('Frontend PDF download failed:', error);
      throw error;
    }
  }

  /**
   * Preview PDF in iframe
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @returns Promise with PDF URL
   */
  async previewPdf(
    content: string,
    title?: string
  ): Promise<{ url: string; status: PdfGenerationStatus }> {
    try {
      if (
        this.config.strategy === PdfGenerationStrategy.BACKEND ||
        this.config.strategy === PdfGenerationStrategy.AUTO
      ) {
        try {
          const url = await previewPdfInIframe(content, title);
          return {
            url,
            status: PdfGenerationStatus.SUCCESS,
          };
        } catch (backendError) {
          console.error('Backend PDF preview failed:', backendError);

          if (this.config.fallbackToFrontend) {
            console.log('Falling back to frontend PDF preview');
            return this.previewPdfFrontend(content, title);
          }

          throw backendError;
        }
      }

      return this.previewPdfFrontend(content, title);
    } catch (error) {
      console.error('PDF preview failed:', error);
      return {
        url: '',
        status: PdfGenerationStatus.ERROR,
      };
    }
  }

  /**
   * Preview PDF using frontend approach
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @returns Promise with PDF URL
   */
  private async previewPdfFrontend(
    content: string,
    title?: string
  ): Promise<{ url: string; status: PdfGenerationStatus }> {
    try {
      const { createFastPdfFromText, getHtmlDataUrl } = await import(
        './fast-pdf-generator'
      );

      const blob = await createFastPdfFromText(content, 'preview.pdf');
      const url = URL.createObjectURL(blob);
      return {
        url,
        status: PdfGenerationStatus.SUCCESS,
      };
    } catch (error) {
      console.error('Frontend PDF preview failed:', error);
      throw error;
    }
  }

  /**
   * Create PDF download button
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @param filename - Optional filename
   * @param onSuccess - Success callback
   * @param onError - Error callback
   * @returns Button HTML and download function
   */
  createDownloadButton(
    content: string,
    title?: string,
    filename?: string,
    onSuccess?: () => void,
    onError?: (error: Error) => void
  ) {
    // Try backend button first
    if (
      this.config.strategy === PdfGenerationStrategy.BACKEND ||
      this.config.strategy === PdfGenerationStrategy.AUTO
    ) {
      try {
        const { buttonHtml, download } = createPdfDownloadButton(
          content,
          title,
          filename,
          onSuccess,
          onError
        );

        // Wrap download to try frontend as fallback
        const wrappedDownload = async () => {
          try {
            await download();
          } catch (error) {
            console.error('Backend download failed:', error);
            if (this.config.fallbackToFrontend) {
              console.log('Falling back to frontend download');
              await this.downloadPdfFrontend(content, title, filename);
            } else {
              onError?.(error as Error);
            }
          }
        };

        return {
          buttonHtml,
          download: wrappedDownload,
        };
      } catch (error) {
        console.error('Could not create backend button:', error);
        if (this.config.fallbackToFrontend) {
          return this.createDownloadButtonFrontend(
            content,
            title,
            filename,
            onSuccess,
            onError
          );
        }
      }
    }

    return this.createDownloadButtonFrontend(
      content,
      title,
      filename,
      onSuccess,
      onError
    );
  }

  /**
   * Create PDF download button using frontend approach
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @param filename - Optional filename
   * @param onSuccess - Success callback
   * @param onError - Error callback
   * @returns Button HTML and download function
   */
  private createDownloadButtonFrontend(
    content: string,
    title?: string,
    filename?: string,
    onSuccess?: () => void,
    onError?: (error: Error) => void
  ) {
    const download = async () => {
      try {
        await this.downloadPdfFrontend(content, title, filename);
        onSuccess?.();
      } catch (error) {
        onError?.(error as Error);
      }
    };

    // Create a simple button
    const buttonHtml = `
      <button
        onclick="window.generatePdfDownloadFrontend('${content.replace(
          /'/g,
          "\\'"
        )}', '${title || ''}', '${filename || ''}')"
        style="
          padding: 8px 16px;
          background: #6366f1;
          color: white;
          border: none;
          border-radius: 4px;
          cursor: pointer;
          font-size: 14px;
          font-weight: 500;
          transition: background 0.2s;
        "
        onmouseover="this.style.background='#5856eb'"
        onmouseout="this.style.background='#6366f1'"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" style="margin-right: 8px;">
          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          <polyline points="7 10 12 15 17 10" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          <line x1="12" y1="15" x2="12" y2="21" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        Download PDF (Frontend)
      </button>
    `;

    return {
      buttonHtml,
      download,
    };
  }

  /**
   * Create PDF preview button
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @param onSuccess - Success callback
   * @param onError - Error callback
   * @returns Button HTML and preview function
   */
  createPreviewButton(
    content: string,
    title?: string,
    onSuccess?: (pdfUrl: string) => void,
    onError?: (error: Error) => void
  ) {
    // Try backend button first
    if (
      this.config.strategy === PdfGenerationStrategy.BACKEND ||
      this.config.strategy === PdfGenerationStrategy.AUTO
    ) {
      try {
        const { buttonHtml, preview } = createPdfPreviewButton(
          content,
          title,
          onSuccess,
          onError
        );

        // Wrap preview to try frontend as fallback
        const wrappedPreview = async () => {
          try {
            const url = await preview();
            onSuccess?.(url);
            return url;
          } catch (error) {
            console.error('Backend preview failed:', error);
            if (this.config.fallbackToFrontend) {
              console.log('Falling back to frontend preview');
              const { url } = await this.previewPdfFrontend(content, title);
              onSuccess?.(url);
              return url;
            } else {
              onError?.(error as Error);
              throw error;
            }
          }
        };

        return {
          buttonHtml,
          preview: wrappedPreview,
        };
      } catch (error) {
        console.error('Could not create backend button:', error);
        if (this.config.fallbackToFrontend) {
          return this.createPreviewButtonFrontend(
            content,
            title,
            onSuccess,
            onError
          );
        }
      }
    }

    return this.createPreviewButtonFrontend(
      content,
      title,
      onSuccess,
      onError
    );
  }

  /**
   * Create PDF preview button using frontend approach
   *
   * @param content - Markdown content
   * @param title - Optional title
   * @param onSuccess - Success callback
   * @param onError - Error callback
   * @returns Button HTML and preview function
   */
  private createPreviewButtonFrontend(
    content: string,
    title?: string,
    onSuccess?: (pdfUrl: string) => void,
    onError?: (error: Error) => void
  ) {
    const preview = async () => {
      try {
        const { url } = await this.previewPdfFrontend(content, title);
        onSuccess?.(url);
        return url;
      } catch (error) {
        onError?.(error as Error);
        throw error;
      }
    };

    // Create a simple button
    const buttonHtml = `
      <button
        onclick="window.generatePdfPreviewFrontend('${content.replace(
          /'/g,
          "\\'"
        )}', '${title || ''}')"
        style="
          padding: 8px 16px;
          background: #10b981;
          color: white;
          border: none;
          border-radius: 4px;
          cursor: pointer;
          font-size: 14px;
          font-weight: 500;
          margin-left: 8px;
          transition: background 0.2s;
        "
        onmouseover="this.style.background='#059669'"
        onmouseout="this.style.background='#10b981'"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" style="margin-right: 8px;">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          <polyline points="14 2 14 8 20 8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          <line x1="16" y1="13" x2="8" y2="13" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          <line x1="16" y1="17" x2="8" y2="17" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          <polyline points="10 9 9 9 8 9" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        Preview PDF (Frontend)
      </button>
    `;

    return {
      buttonHtml,
      preview,
    };
  }

  /**
   * Set configuration
   *
   * @param config - New configuration
   */
  setConfig(config: PdfServiceConfig) {
    this.config = { ...this.config, ...config };
  }

  /**
   * Get current configuration
   *
   * @returns Current configuration
   */
  getConfig(): PdfServiceConfig {
    return { ...this.config };
  }
}

/**
 * Global functions for inline event handlers
 */
declare global {
  interface Window {
    generatePdfDownloadFrontend: (
      content: string,
      title?: string,
      filename?: string
    ) => Promise<void>;
    generatePdfPreviewFrontend: (content: string, title?: string) => Promise<string>;
  }
}

// Register global functions
window.generatePdfDownloadFrontend = async (content, title, filename) => {
  const service = new PdfService();
  await service.downloadPdf(content, title, filename);
};

window.generatePdfPreviewFrontend = async (content, title) => {
  const service = new PdfService();
  const { url } = await service.previewPdf(content, title);
  return url;
};

/**
 * Create a default PDF service instance
 *
 * @param config - Optional configuration
 * @returns PDF service instance
 */
export function createPdfService(config?: PdfServiceConfig): PdfService {
  return new PdfService(config);
}