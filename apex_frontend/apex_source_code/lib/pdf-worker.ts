/**
 * PDF Generation Web Worker
 * Generates PDFs in the background for faster performance.
 *
 * This is a classic worker script. It still loads ./file-converter.js via
 * importScripts; that helper is not bundled with this TypeScript source.
 */

interface PdfWorkerRequest {
  text: string;
  filename: string;
}

interface PdfWorkerSuccess {
  success: true;
  blob: ArrayBuffer;
  filename: string;
}

interface PdfWorkerFailure {
  success: false;
  error: string;
}

declare function createPdfFromText(text: string, filename: string): Blob;

interface PdfWorkerScope {
  importScripts(...urls: string[]): void;
  onmessage: ((event: MessageEvent<PdfWorkerRequest>) => void) | null;
  postMessage(
    message: PdfWorkerSuccess | PdfWorkerFailure,
    transfer?: Transferable[]
  ): void;
}

const workerScope = self as unknown as PdfWorkerScope;

workerScope.importScripts("./file-converter.js");

workerScope.onmessage = function (event: MessageEvent<PdfWorkerRequest>) {
  const { text, filename } = event.data;

  try {
    const blob = createPdfFromText(text, filename);

    const reader = new FileReader();
    reader.onload = function (loadEvent: ProgressEvent<FileReader>) {
      const arrayBuffer = loadEvent.target?.result;
      if (!(arrayBuffer instanceof ArrayBuffer)) {
        const failure: PdfWorkerFailure = {
          success: false,
          error: "Failed to read the generated PDF",
        };
        workerScope.postMessage(failure);
        return;
      }

      const success: PdfWorkerSuccess = {
        success: true,
        blob: arrayBuffer,
        filename,
      };
      workerScope.postMessage(success, [arrayBuffer]);
    };
    reader.readAsArrayBuffer(blob);
  } catch (error) {
    const failure: PdfWorkerFailure = {
      success: false,
      error: error instanceof Error ? error.message : String(error),
    };
    workerScope.postMessage(failure);
  }
};
