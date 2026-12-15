/**
 * PDF Migration Utilities
 *
 * Helper functions for migrating from frontend to backend PDF generation
 */

import { PdfService, PdfGenerationStrategy } from './pdf-service-wrapper';

/**
 * Create a PDF service with automatic fallback
 *
 * @returns Configured PDF service
 */
export function createMigratedPdfService(): PdfService {
  return new PdfService({
    strategy: PdfGenerationStrategy.BACKEND,
    fallbackToFrontend: true,
  });
}

/**
 * Replace old PDF generation code with new backend service
 *
 * @param oldCode - Old PDF generation code (function or component)
 * @param newService - New PDF service
 * @returns Wrapped function that uses backend service with fallback
 */
export function migratePdfGeneration(
  oldCode: any,
  newService: PdfService
): any {
  return async (content: string, title?: string, filename?: string) => {
    try {
      // Try new backend service first
      return await newService.generatePdf(content, title, filename);
    } catch (error) {
      console.warn(
        'Backend PDF generation failed, falling back to old implementation:',
        error
      );
      // Fall back to old implementation
      return await oldCode(content, title, filename);
    }
  };
}

/**
 * Create migration wrapper for download functionality
 *
 * @param oldDownload - Old download function
 * @param newService - New PDF service
 * @returns Wrapped download function
 */
export function migratePdfDownload(
  oldDownload: any,
  newService: PdfService
): any {
  return async (content: string, title?: string, filename?: string) => {
    try {
      // Try new backend service first
      await newService.downloadPdf(content, title, filename);
    } catch (error) {
      console.warn(
        'Backend PDF download failed, falling back to old implementation:',
        error
      );
      // Fall back to old implementation
      await oldDownload(content, title, filename);
    }
  };
}

/**
 * Create migration wrapper for preview functionality
 *
 * @param oldPreview - Old preview function
 * @param newService - New PDF service
 * @returns Wrapped preview function
 */
export function migratePdfPreview(
  oldPreview: any,
  newService: PdfService
): any {
  return async (content: string, title?: string) => {
    try {
      // Try new backend service first
      const result = await newService.previewPdf(content, title);
      return result;
    } catch (error) {
      console.warn(
        'Backend PDF preview failed, falling back to old implementation:',
        error
      );
      // Fall back to old implementation
      return await oldPreview(content, title);
    }
  };
}

/**
 * Replace PDF generation button with migrated version
 *
 * @param oldButton - Old button HTML or component
 * @param newService - New PDF service
 * @param content - Content to generate PDF from
 * @param title - Optional title
 * @param filename - Optional filename
 * @returns Migrated button configuration
 */
export function migratePdfButton(
  oldButton: any,
  newService: PdfService,
  content: string,
  title?: string,
  filename?: string
): {
  buttonHtml: string;
  download: () => Promise<void>;
  preview?: () => Promise<string>;
} {
  try {
    // Try to create new backend button
    const downloadButton = newService.createDownloadButton(
      content,
      title,
      filename
    );
    const previewButton = newService.createPreviewButton(
      content,
      title,
      (url) => console.log('Preview ready:', url),
      (error) => console.error('Preview error:', error)
    );

    // Combine buttons
    const combinedHtml = `
      <div style="display: flex; gap: 8px; align-items: center;">
        ${downloadButton.buttonHtml}
        ${previewButton.buttonHtml}
      </div>
    `;

    return {
      buttonHtml: combinedHtml,
      download: downloadButton.download,
      preview: previewButton.preview,
    };
  } catch (error) {
    console.warn(
      'Could not create backend button, using old implementation:',
      error
    );
    // Fall back to old button
    return {
      buttonHtml: oldButton.buttonHtml || oldButton,
      download: oldButton.download || (() => Promise.resolve()),
      preview: oldButton.preview,
    };
  }
}

/**
 * Check if backend PDF service is available
 *
 * @returns Promise with availability status
 */
export async function checkBackendPdfServiceAvailable(): Promise<boolean> {
  try {
    // Try a simple request to check if backend is available
    const response = await fetch('http://localhost:8000/health', {
      method: 'GET',
      cache: 'no-store',
    });

    return response.ok;
  } catch (error) {
    console.error('Backend service check failed:', error);
    return false;
  }
}

/**
 * Get recommended PDF generation strategy
 *
 * @returns Recommended strategy
 */
export async function getRecommendedPdfStrategy(): Promise<PdfGenerationStrategy> {
  const backendAvailable = await checkBackendPdfServiceAvailable();

  if (backendAvailable) {
    return PdfGenerationStrategy.BACKEND;
  }

  return PdfGenerationStrategy.FRONTEND;
}

/**
 * Create PDF service with recommended strategy
 *
 * @returns Configured PDF service
 */
export async function createRecommendedPdfService(): Promise<PdfService> {
  const strategy = await getRecommendedPdfStrategy();

  return new PdfService({
    strategy,
    fallbackToFrontend: true,
  });
}

/**
 * Monitor PDF generation performance
 */
export class PdfPerformanceMonitor {
  private stats: {
    backendSuccess: number;
    backendFailures: number;
    frontendSuccess: number;
    frontendFailures: number;
    totalTime: number;
    backendTime: number;
    frontendTime: number;
  };

  constructor() {
    this.stats = {
      backendSuccess: 0,
      backendFailures: 0,
      frontendSuccess: 0,
      frontendFailures: 0,
      totalTime: 0,
      backendTime: 0,
      frontendTime: 0,
    };
  }

  /**
   * Record backend success
   *
   * @param duration - Time taken in milliseconds
   */
  recordBackendSuccess(duration: number): void {
    this.stats.backendSuccess++;
    this.stats.backendTime += duration;
    this.stats.totalTime += duration;
  }

  /**
   * Record backend failure
   *
   * @param duration - Time taken before failure in milliseconds
   */
  recordBackendFailure(duration: number): void {
    this.stats.backendFailures++;
    this.stats.backendTime += duration;
    this.stats.totalTime += duration;
  }

  /**
   * Record frontend success
   *
   * @param duration - Time taken in milliseconds
   */
  recordFrontendSuccess(duration: number): void {
    this.stats.frontendSuccess++;
    this.stats.frontendTime += duration;
    this.stats.totalTime += duration;
  }

  /**
   * Record frontend failure
   *
   * @param duration - Time taken before failure in milliseconds
   */
  recordFrontendFailure(duration: number): void {
    this.stats.frontendFailures++;
    this.stats.frontendTime += duration;
    this.stats.totalTime += duration;
  }

  /**
   * Get performance statistics
   *
   * @returns Performance statistics
   */
  getStats(): {
    backendSuccessRate: number;
    frontendSuccessRate: number;
    backendAvgTime: number;
    frontendAvgTime: number;
    totalRequests: number;
  } {
    const totalBackend = this.stats.backendSuccess + this.stats.backendFailures;
    const totalFrontend = this.stats.frontendSuccess + this.stats.frontendFailures;
    const totalRequests = totalBackend + totalFrontend;

    return {
      backendSuccessRate:
        totalBackend > 0
          ? this.stats.backendSuccess / totalBackend
          : this.stats.backendSuccess,
      frontendSuccessRate:
        totalFrontend > 0
          ? this.stats.frontendSuccess / totalFrontend
          : this.stats.frontendSuccess,
      backendAvgTime:
        this.stats.backendSuccess > 0
          ? this.stats.backendTime / this.stats.backendSuccess
          : 0,
      frontendAvgTime:
        this.stats.frontendSuccess > 0
          ? this.stats.frontendTime / this.stats.frontendSuccess
          : 0,
      totalRequests,
    };
  }

  /**
   * Get recommended strategy based on performance
   *
   * @returns Recommended strategy
   */
  getRecommendedStrategy(): PdfGenerationStrategy {
    const stats = this.getStats();

    // If backend is consistently successful and faster, prefer it
    if (
      stats.backendSuccessRate > 0.9 &&
      stats.backendAvgTime < stats.frontendAvgTime * 1.5
    ) {
      return PdfGenerationStrategy.BACKEND;
    }

    // If frontend is better, use it
    if (
      stats.frontendSuccessRate > 0.9 &&
      stats.frontendAvgTime < stats.backendAvgTime * 1.5
    ) {
      return PdfGenerationStrategy.FRONTEND;
    }

    // Default to auto with fallback
    return PdfGenerationStrategy.AUTO;
  }

  /**
   * Reset statistics
   */
  reset(): void {
    this.stats = {
      backendSuccess: 0,
      backendFailures: 0,
      frontendSuccess: 0,
      frontendFailures: 0,
      totalTime: 0,
      backendTime: 0,
      frontendTime: 0,
    };
  }
}

/**
 * Create a performance-monitored PDF service
 *
 * @returns PDF service with performance monitoring
 */
export function createMonitoredPdfService(): {
  service: PdfService;
  monitor: PdfPerformanceMonitor;
} {
  const monitor = new PdfPerformanceMonitor();
  const service = new PdfService({
    strategy: PdfGenerationStrategy.AUTO,
    fallbackToFrontend: true,
  });

  // Wrap generatePdf to track performance
  const originalGeneratePdf = service.generatePdf.bind(service);
  service.generatePdf = async (content, title, filename) => {
    const startTime = performance.now();

    try {
      const result = await originalGeneratePdf(content, title, filename);
      const duration = performance.now() - startTime;

      if (result.status === 'success') {
        monitor.recordBackendSuccess(duration);
      } else {
        monitor.recordBackendFailure(duration);
      }

      return result;
    } catch (error) {
      const duration = performance.now() - startTime;
      monitor.recordBackendFailure(duration);

      // Try frontend as fallback
      try {
        const { createFastPdfFromText } = await import('./fast-pdf-generator');
        const blob = await createFastPdfFromText(content, filename);
        const durationFrontend = performance.now() - startTime - duration;

        monitor.recordFrontendSuccess(durationFrontend);

        return {
          status: 'success',
          blob,
          filename: filename || 'document.pdf',
        };
      } catch (frontendError) {
        monitor.recordFrontendFailure(performance.now() - startTime - duration);
        throw frontendError;
      }
    }
  };

  return { service, monitor };
}