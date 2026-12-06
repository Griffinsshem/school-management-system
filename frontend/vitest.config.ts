import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

// Unit tests for code that needs no browser or server: the helpers in
// src/lib (money, scores, grades, paths, the API client). The browser tests
// in e2e/ (Playwright) cover pages end to end.
export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    include: ["src/**/*.test.ts"],
    environment: "node",
    // Dates are shown in Kenya time; tests must not depend on the machine's zone.
    env: { TZ: "Africa/Nairobi" },
  },
});
