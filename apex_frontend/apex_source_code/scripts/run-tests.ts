// Test runner script for Apex UI configuration tests.
// Executes the tests defined in lib/__tests__/config.test.ts.

import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

interface TsNodeModule {
  register(options: {
    transpileOnly?: boolean;
    compilerOptions?: Record<string, string | boolean>;
  }): void;
}

const require = createRequire(import.meta.url);
const scriptDir = path.dirname(fileURLToPath(import.meta.url));

// ts-node is an optional local tool used only by this runner.
const tsNode = require("ts-node") as TsNodeModule;

tsNode.register({
  transpileOnly: true,
  compilerOptions: {
    target: "ES2017",
    module: "commonjs",
    esModuleInterop: true,
    allowSyntheticDefaultImports: true,
  },
});

const testFilePath = path.join(scriptDir, "../lib/__tests__/config.test.ts");
const testFileContent = fs.readFileSync(testFilePath, "utf8");

const wrapper = `
${testFileContent}
runAllTests();
`;

eval(wrapper);
