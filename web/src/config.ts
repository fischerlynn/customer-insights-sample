import { createContext, use } from "react";

/** Runtime configuration served at `/config.json` (build spec section 9). */
export interface AppConfig {
  oidc: { authority: string; client_id: string; scope: string };
  api_base: string;
  /** The deployed web build (BUILD_COMMIT); "unknown" when the server does not say. */
  build: string;
  /** Show the guided tour panel (DEMO_GUIDE=on). */
  demo_guide: boolean;
}

export const UNKNOWN_BUILD = "unknown";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function requireString(source: Record<string, unknown>, key: string): string {
  const value = source[key];
  if (typeof value !== "string" || value.length === 0) {
    throw new Error(`config.json: "${key}" must be a non-empty string`);
  }
  return value;
}

export function parseConfig(raw: unknown): AppConfig {
  if (!isRecord(raw) || !isRecord(raw.oidc)) throw new Error('config.json: missing "oidc" section');
  return {
    oidc: {
      authority: requireString(raw.oidc, "authority"),
      client_id: requireString(raw.oidc, "client_id"),
      scope: requireString(raw.oidc, "scope"),
    },
    api_base: requireString(raw, "api_base"),
    build: typeof raw.build === "string" && raw.build.length > 0 ? raw.build : UNKNOWN_BUILD,
    demo_guide: raw.demo_guide === true,
  };
}

export async function loadConfig(fetchFn: typeof fetch = fetch): Promise<AppConfig> {
  const response = await fetchFn("/config.json", { cache: "no-store" });
  if (!response.ok) throw new Error(`config.json could not be loaded (HTTP ${response.status})`);
  return parseConfig(await response.json());
}

const AppConfigContext = createContext<AppConfig | null>(null);

/** Provides the runtime configuration to components (the guide panel, the build stamp). */
export const AppConfigProvider = AppConfigContext;

/** The runtime configuration, or null outside <AppConfigProvider> (component tests). */
export function useAppConfig(): AppConfig | null {
  return use(AppConfigContext);
}
