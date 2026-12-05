import { defineConfig, devices } from "@playwright/test";

// Against a hosted demo the suite types real demo passwords, and a trace
// records what is typed, so traces are off whenever a passwords file is used.
const passwordMode = Boolean(process.env.E2E_DEMO_PASSWORDS_FILE);

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8090",
    trace: passwordMode ? "off" : "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
