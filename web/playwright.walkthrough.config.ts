import { defineConfig, devices } from "@playwright/test";

// The client walkthrough: a first-time visitor's path through the app, recorded step by step
// into $WALK_OUT/<part>/. Parts are projects; run one with --project="<part>*".
// No trace or video ever: against a hosted demo they would record typed passwords.
export default defineConfig({
  testDir: "./walkthrough",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  // A part must finish within six minutes on the local stack.
  globalTimeout: 6 * 60_000,
  timeout: 5 * 60_000,
  expect: { timeout: 10_000 },
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8090",
    viewport: { width: 1440, height: 900 },
    colorScheme: "light",
    actionTimeout: 10_000,
    navigationTimeout: 20_000,
    trace: "off",
    video: "off",
    screenshot: "off",
  },
  // Each part (all projects whose names start with it) finishes within six minutes locally.
  projects: [
    { name: "guide", testMatch: "guide.spec.ts" },
    { name: "try", testMatch: "try.spec.ts" },
    { name: "look", testMatch: "look.spec.ts" },
    { name: "faults", testMatch: "faults.spec.ts" },
    // The guide part again, as orchard-admin only, in the other two browser engines.
    // Firefox has its own walk of the same steps, without locators (see firefox.spec.ts).
    {
      name: "browsers-firefox",
      testMatch: "firefox.spec.ts",
      use: { ...devices["Desktop Firefox"], viewport: { width: 1440, height: 900 } },
    },
    {
      name: "browsers-webkit",
      testMatch: "guide.spec.ts",
      use: { ...devices["Desktop Safari"], viewport: { width: 1440, height: 900 } },
    },
  ],
});
