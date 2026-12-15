/**
 * PDF Generation Web Worker
 * Generates PDFs in the background for faster performance
 */

self.importScripts('./file-converter.js');

self.onmessage = function(e) {
  const { text, filename } = e.data;

  try {
    // Generate PDF using the optimized function
    const blob = createPdfFromText(text, filename);

    // Convert blob to array buffer for transfer
    const reader = new FileReader();
    reader.onload = function(event) {
      const arrayBuffer = event.target.result;
      self.postMessage({
        success: true,
        blob: arrayBuffer,
        filename: filename
      }, [arrayBuffer]);
    };
    reader.readAsArrayBuffer(blob);
  } catch (error) {
    self.postMessage({
      success: false,
      error: error.message
    });
  }
};