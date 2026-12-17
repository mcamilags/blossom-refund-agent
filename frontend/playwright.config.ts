import { defineConfig, devices } from "@playwright/test";

// Two copies of the UI, no backend and no LLM, so the run is fast and the same every time:
// one on the built-in sample cases, one with the real client and the network under test control.
const MOCK = 5174;
const LIVE = 5175;

export default defineConfig({
  testDir: "e2e",
  testMatch: "**/*.e2e.ts",
  fullyParallel: true,
  // The first visit waits for Vite to compile its dependencies, so allow more than the 5 s default.
  expect: { timeout: 10_000 },
  retries: 1,
  reporter: "list",
  use: { ...devices["Desktop Chrome"], trace: "retain-on-failure" },
  projects: [
    {
      name: "sample cases",
      testMatch: "happy-path.e2e.ts",
      use: { baseURL: `http://localhost:${MOCK}` },
    },
    {
      name: "failures",
      testMatch: "failures.e2e.ts",
      use: { baseURL: `http://localhost:${LIVE}` },
    },
  ],
  webServer: [
    {
      command: `npx vite --port ${MOCK} --strictPort`,
      port: MOCK,
      env: { VITE_USE_MOCKS: "true" },
      reuseExistingServer: false,
    },
    { command: `npx vite --port ${LIVE} --strictPort`, port: LIVE, reuseExistingServer: false },
  ],
});
