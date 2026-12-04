/** Runtime configuration served at `/config.json` (build spec section 9). */
export interface AppConfig {
  oidc: { authority: string; client_id: string; scope: string };
  api_base: string;
}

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
  };
}

export async function loadConfig(fetchFn: typeof fetch = fetch): Promise<AppConfig> {
  const response = await fetchFn("/config.json", { cache: "no-store" });
  if (!response.ok) throw new Error(`config.json could not be loaded (HTTP ${response.status})`);
  return parseConfig(await response.json());
}
