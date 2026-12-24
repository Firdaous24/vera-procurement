import { defineConfig } from "@playwright/test";

const api = "http://localhost:8031";
const screen = "http://localhost:5193";
const built = "node_modules/.eva-browser-tests";

/** Browser tests, on a disposable database. They never touch the application's data. */
export default defineConfig({
  testDir: "./e2e",
  testMatch: "*.e2e.ts",
  // The files share one server: each test creates its own tenders.
  workers: 3,
  fullyParallel: true,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: "line",
  use: {
    baseURL: screen,
    // Uses the browser already installed; set to "chrome" where Edge is missing.
    channel: process.env.EVA_E2E_BROWSER ?? "msedge",
    locale: "fr-FR",
    screenshot: "only-on-failure"
  },
  webServer: [
    {
      command: `"${process.env.EVA_E2E_PYTHON ?? "python"}" -m tests.browser_server --port 8031 --origin ${screen}`,
      cwd: "..",
      url: `${api}/health`,
      timeout: 90_000
    },
    {
      // The built application: what people really receive, and quick to open.
      command: `npx vite build --outDir ${built} --logLevel error && npx vite preview --outDir ${built} --port 5193 --strictPort`,
      url: screen,
      env: { VITE_EVA_API_BASE_URL: api },
      timeout: 120_000
    }
  ]
});
