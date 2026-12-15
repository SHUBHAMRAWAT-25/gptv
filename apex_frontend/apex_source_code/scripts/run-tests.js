// Test runner script for Apex UI configuration tests
// This script executes all tests defined in the config.test.ts file

const tsNode = require('ts-node');
const fs = require('fs');
const path = require('path');

// Register ts-node for TypeScript support
tsNode.register({
  transpileOnly: true,
  compilerOptions: {
    target: 'ES2017',
    module: 'commonjs',
    esModuleInterop: true,
    allowSyntheticDefaultImports: true,
  },
});

// Read and execute the test file
const testFilePath = path.join(__dirname, '../lib/__tests__/config.test.ts');
const testFileContent = fs.readFileSync(testFilePath, 'utf8');

// Create a wrapper to execute the test file
const wrapper = `
${testFileContent}
runAllTests();
`;

// Execute the wrapper
eval(wrapper);