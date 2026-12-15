/**
 * Test for filename generator
 */

import { generateSmartFilename, generateFilenameFromContent } from './filename-generator';

// Test generateSmartFilename
console.log('Testing generateSmartFilename...');

// Test AI infrastructure
const aiInfrastructureResult = generateSmartFilename('This is about AI infrastructure');
console.log('AI Infrastructure test:', aiInfrastructureResult);
console.assert(aiInfrastructureResult === 'AI_Infrastructure.pdf', 'Should return AI_Infrastructure.pdf');

// Test vLLM optimization
const vllmResult = generateSmartFilename('vLLM optimization for Qwen3-32B');
console.log('vLLM Optimization test:', vllmResult);
console.assert(vllmResult === 'vLLM_Optimization.pdf', 'Should return vLLM_Optimization.pdf');

// Test tensor parallelism
const tensorResult = generateSmartFilename('A technical deep-dive into tensor parallelism with vLLM');
console.log('Tensor Parallelism test:', tensorResult);
console.assert(tensorResult === 'Tensor_Parallelism.pdf', 'Should return Tensor_Parallelism.pdf');

// Test summary
const summaryResult = generateSmartFilename('Here is the summary of the document');
console.log('Summary test:', summaryResult);
console.assert(summaryResult === 'Document_Summary.pdf', 'Should return Document_Summary.pdf');

// Test default
const defaultResult = generateSmartFilename('Some random content');
console.log('Default test:', defaultResult);
console.assert(defaultResult === 'document.pdf', 'Should return document.pdf');

// Test generateFilenameFromContent
console.log('\nTesting generateFilenameFromContent...');

const contentResult = generateFilenameFromContent('This is a test document about AI');
console.log('Content-based filename test:', contentResult);
console.assert((contentResult as any).indexOf('Test') !== -1 || (contentResult as any).indexOf('Document') !== -1, 'Should contain meaningful words');

// Test with empty content
const emptyResult = generateFilenameFromContent('');
console.log('Empty content test:', emptyResult);
console.assert(emptyResult === 'document.pdf', 'Should return default for empty content');

console.log('\nAll tests completed!');