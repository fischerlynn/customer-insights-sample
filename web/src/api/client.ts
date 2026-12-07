import type {
  AuditPage,
  AuditVerification,
  CustomerDetail,
  CustomerPage,
  CustomerQuery,
  Dataset,
  ItemList,
  Me,
  ProblemFieldError,
  ProfileDetail,
  ProfileSummary,
} from "./types";

/** An API failure, parsed from an RFC 9457 `application/problem+json` body when there is one. */
export class ApiError extends Error {
  readonly status: number;
  readonly title: string;
  readonly detail: string | null;
  readonly type: string;
  readonly instance: string | null;
  readonly requestId: string | null;
  readonly fieldErrors: readonly ProblemFieldError[];
  /** Seconds from the `Retry-After` header, when the server sent one (429, 503). */
  readonly retryAfterSeconds: number | null;

  constructor(init: {
    status: number;
    title: string;
    detail?: string | null;
    type?: string;
    instance?: string | null;
    requestId?: string | null;
    fieldErrors?: readonly ProblemFieldError[];
    retryAfterSeconds?: number | null;
  }) {
    super(init.detail ? `${init.title}: ${init.detail}` : init.title);
    this.name = "ApiError";
    this.status = init.status;
    this.title = init.title;
    this.detail = init.detail ?? null;
    this.type = init.type ?? "about:blank";
    this.instance = init.instance ?? null;
    this.requestId = init.requestId ?? null;
    this.fieldErrors = init.fieldErrors ?? [];
    this.retryAfterSeconds = init.retryAfterSeconds ?? null;
  }
}

/**
 * Authorised HTTP access for the feature API modules (builds, workspace, samples,
 * exports): same base URL, bearer token, problem parsing and 401 handling as `Api`.
 */
export interface ApiHttp {
  getJson<T>(path: string): Promise<T>;
  postJson<T>(path: string, body?: unknown): Promise<T>;
  /** A 2xx response whose body the caller reads itself (CSV files, event streams). */
  fetchRaw(path: string, init?: RequestInit): Promise<Response>;
}

export interface Api {
  http: ApiHttp;
  me(): Promise<Me>;
  listDatasets(): Promise<ItemList<Dataset>>;
  uploadDataset(file: File, name: string): Promise<Dataset>;
  listProfiles(): Promise<ItemList<ProfileSummary>>;
  buildProfile(datasetId: string): Promise<ProfileDetail>;
  getProfile(id: string): Promise<ProfileDetail>;
  publishProfile(id: string): Promise<ProfileDetail>;
  listCustomers(query: CustomerQuery): Promise<CustomerPage>;
  getCustomer(ref: string, profileId?: string): Promise<CustomerDetail>;
  listAudit(limit: number, offset: number): Promise<AuditPage>;
  verifyAudit(): Promise<AuditVerification>;
}

export interface HttpApiOptions {
  baseUrl: string;
  getToken: () => string | null;
  onUnauthorized: () => void;
  fetchFn?: typeof fetch;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function optionalString(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

function parseFieldErrors(value: unknown): ProblemFieldError[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item: unknown) =>
    isRecord(item) && typeof item.field === "string" && typeof item.message === "string"
      ? [{ field: item.field, message: item.message }]
      : [],
  );
}

/** `Retry-After` as seconds from now: either a number of seconds or an HTTP date. */
function parseRetryAfter(value: string | null): number | null {
  if (value === null || value.trim() === "") return null;
  const text = value.trim();
  if (/^\d+$/.test(text)) return Number(text);
  const at = Date.parse(text);
  return Number.isNaN(at) ? null : Math.max(0, Math.round((at - Date.now()) / 1000));
}

/** Builds an ApiError from a non-2xx response. Never throws. */
export async function problemFromResponse(response: Response): Promise<ApiError> {
  const headerRequestId = response.headers.get("X-Request-ID");
  const retryAfterSeconds = parseRetryAfter(response.headers.get("Retry-After"));
  const fallbackTitle = response.statusText || `Request failed with status ${response.status}`;
  const contentType = response.headers.get("Content-Type") ?? "";
  if (!contentType.includes("json")) {
    return new ApiError({ status: response.status, title: fallbackTitle, requestId: headerRequestId, retryAfterSeconds });
  }
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return new ApiError({ status: response.status, title: fallbackTitle, requestId: headerRequestId, retryAfterSeconds });
  }
  if (!isRecord(body)) {
    return new ApiError({ status: response.status, title: fallbackTitle, requestId: headerRequestId, retryAfterSeconds });
  }
  return new ApiError({
    status: typeof body.status === "number" ? body.status : response.status,
    title: optionalString(body.title) ?? fallbackTitle,
    detail: optionalString(body.detail),
    type: optionalString(body.type) ?? "about:blank",
    instance: optionalString(body.instance),
    requestId: optionalString(body.request_id) ?? headerRequestId,
    fieldErrors: parseFieldErrors(body.errors),
    retryAfterSeconds,
  });
}

function queryString(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export function createHttpApi({ baseUrl, getToken, onUnauthorized, fetchFn }: HttpApiOptions): Api {
  const doFetch = fetchFn ?? ((input, init) => fetch(input, init));
  const base = baseUrl.replace(/\/+$/, "");

  async function fetchRaw(path: string, init: RequestInit = {}): Promise<Response> {
    const headers = new Headers(init.headers);
    if (!headers.has("Accept")) headers.set("Accept", "application/json, application/problem+json");
    const token = getToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);

    let response: Response;
    try {
      response = await doFetch(`${base}${path}`, { ...init, headers });
    } catch (cause) {
      throw new ApiError({
        status: 0,
        title: "The server could not be reached",
        detail: cause instanceof Error ? cause.message : null,
      });
    }
    if (!response.ok) {
      const error = await problemFromResponse(response);
      if (error.status === 401) onUnauthorized();
      throw error;
    }
    return response;
  }

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const response = await fetchRaw(path, init);
    return (await response.json()) as T;
  }

  function postJson<T>(path: string, body?: unknown): Promise<T> {
    return request<T>(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? null : JSON.stringify(body),
    });
  }

  return {
    http: { getJson: request, postJson, fetchRaw },
    me: () => request("/me"),
    listDatasets: () => request("/datasets"),
    uploadDataset: (file, name) => {
      const form = new FormData();
      form.append("file", file);
      form.append("name", name);
      return request("/datasets", { method: "POST", body: form });
    },
    listProfiles: () => request("/profiles"),
    buildProfile: (datasetId) => postJson("/profiles", { dataset_id: datasetId }),
    getProfile: (id) => request(`/profiles/${encodeURIComponent(id)}`),
    publishProfile: (id) => postJson(`/profiles/${encodeURIComponent(id)}/publish`),
    listCustomers: (query) =>
      request(
        `/customers${queryString({
          profile_id: query.profileId,
          q: query.q,
          segment: query.segment,
          limit: query.limit,
          offset: query.offset,
        })}`,
      ),
    getCustomer: (ref, profileId) =>
      request(`/customers/${encodeURIComponent(ref)}${queryString({ profile_id: profileId })}`),
    listAudit: (limit, offset) => request(`/admin/audit${queryString({ limit, offset })}`),
    verifyAudit: () => request("/admin/audit/verify"),
  };
}
