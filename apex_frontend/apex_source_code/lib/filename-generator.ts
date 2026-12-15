/**
 * Dynamic Filename Generator for PDFs
 * Generates meaningful filenames based on content analysis
 */

/**
 * Generate smart filename based on content
 * @param content - The content to analyze
 * @param defaultName - Default filename if no patterns match
 * @returns Generated filename
 */
export function generateSmartFilename(content: any, defaultName: string = 'document.pdf'): string {
  if (!content) {
    return defaultName;
  }

  const lowerContent = String(content).toLowerCase();

  // Check for specific content patterns
  if (lowerContent.includes('ai') && lowerContent.includes('infrastructure')) {
    return 'AI_Infrastructure.pdf';
  }

  if (lowerContent.includes('vllm') && lowerContent.includes('optimization')) {
    return 'vLLM_Optimization.pdf';
  }

  if (lowerContent.includes('tensor') && lowerContent.includes('parallelism')) {
    return 'Tensor_Parallelism.pdf';
  }

  if (lowerContent.includes('summary') || lowerContent.includes('analysis')) {
    return 'Document_Summary.pdf';
  }

  if (lowerContent.includes('guide') || lowerContent.includes('reference')) {
    return 'Reference_Guide.pdf';
  }

  if (lowerContent.includes('best practices')) {
    return 'Best_Practices.pdf';
  }

  if (lowerContent.includes('air-gapped') || lowerContent.includes('air_gapped')) {
    return 'Air_Gapped_Deployment.pdf';
  }

  if (lowerContent.includes('qwen') || lowerContent.includes('llm')) {
    return 'LLM_Deployment.pdf';
  }

  if (lowerContent.includes('quantum') && lowerContent.includes('computing')) {
    return 'Quantum_Computing.pdf';
  }

  if (lowerContent.includes('security') && lowerContent.includes('analysis')) {
    return 'Security_Analysis.pdf';
  }

  if (lowerContent.includes('performance') && lowerContent.includes('benchmark')) {
    return 'Performance_Benchmark.pdf';
  }

  // Extract first meaningful word from content
  const firstWordMatch = String(content).match(/\b([A-Z][a-z]+)\b/);
  if (firstWordMatch && firstWordMatch[1]) {
    return `${firstWordMatch[1]}_Document.pdf`;
  }

  // Return default name
  return defaultName;
}

/**
 * Generate filename from content with fallback
 * @param content - The content to analyze
 * @param defaultName - Default filename if no patterns match
 * @returns Generated filename
 */
export function generateFilenameFromContent(content: any, defaultName: string = 'document.pdf'): string {
  try {
    return generateSmartFilename(content, defaultName);
  } catch (error) {
    console.error('Error generating filename:', error);
    return defaultName;
  }
}