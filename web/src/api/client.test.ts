import { describe, expect, it, vi } from "vitest";
import { ApiError, createHttpApi, problemFromResponse } from "./client";

function problem(status: number, body: Record<string, unknown>, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/problem+json", ...headers },
  });
}

function setup(response: Response | Error, token: string | null = "tok-123") {
  const fetchFn = vi.fn<typeof fetch>(() =>
    response instanceof Error ? Promise.reject(response) : Promise.resolve(response),
  );
  const onUnauthorized = vi.fn();
  const api = createHttpApi({ baseUrl: "/api/v1/", getToken: () => token, onUnauthorized, fetchFn });
  return { api, fetchFn, onUnauthorized };
}

async function rejection(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof ApiError) return error;
    throw error;
  }
  throw new Error("expected the call to fail");
}

describe("problemFromResponse", () => {
  it("parses every problem+json field into a typed error", async () => {
    const error = await problemFromResponse(
      problem(422, {
        type: "https://example.test/problems/validation",
        title: "Validation failed",
        status: 422,
        detail: "The request body is invalid.",
        instance: "/api/v1/profiles",
        request_id: "req-abc",
        errors: [{ field: "dataset_id", message: "must be a UUID" }, { bogus: true }],
      }),
    );
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(422);
    expect(error.title).toBe("Validation failed");
    expect(error.detail).toBe("The request body is invalid.");
    expect(error.type).toBe("https://example.test/problems/validation");
    expect(error.instance).toBe("/api/v1/profiles");
    expect(error.requestId).toBe("req-abc");
    expect(error.fieldErrors).toEqual([{ field: "dataset_id", message: "must be a UUID" }]);
  });

  it("falls back to the X-Request-ID header when the body has no request_id", async () => {
    const error = await problemFromResponse(
      problem(404, { type: "about:blank", title: "Not Found", status: 404 }, { "X-Request-ID": "hdr-1" }),
    );
    expect(error.requestId).toBe("hdr-1");
    expect(error.detail).toBeNull();
    expect(error.fieldErrors).toEqual([]);
  });

  it("copes with a non-JSON error body", async () => {
    const error = await problemFromResponse(
      new Response("<html>bad gateway</html>", {
        status: 502,
        statusText: "Bad Gateway",
        headers: { "Content-Type": "text/html", "X-Request-ID": "hdr-2" },
      }),
    );
    expect(error.status).toBe(502);
    expect(error.title).toBe("Bad Gateway");
    expect(error.requestId).toBe("hdr-2");
  });

  it("copes with a malformed JSON body", async () => {
    const error = await problemFromResponse(
      new Response("{not json", { status: 500, headers: { "Content-Type": "application/problem+json" } }),
    );
    expect(error.status).toBe(500);
    expect(error.title).toBe("Request failed with status 500");
  });
});

describe("createHttpApi", () => {
  it("sends the bearer token to the same-origin API base", async () => {
    const { api, fetchFn } = setup(
      new Response(JSON.stringify({ items: [] }), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    await expect(api.listProfiles()).resolves.toEqual({ items: [] });
    const [url, init] = fetchFn.mock.calls[0]!;
    expect(url).toBe("/api/v1/profiles");
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer tok-123");
  });

  it("builds the customers query string, leaving out unset values", async () => {
    const { api, fetchFn } = setup(new Response("{}", { status: 200 }));
    await api.listCustomers({ q: "c_9f", segment: "promising", limit: 25, offset: 0, profileId: undefined });
    expect(fetchFn.mock.calls[0]![0]).toBe("/api/v1/customers?q=c_9f&segment=promising&limit=25&offset=0");
  });

  it("throws the parsed problem for an error response", async () => {
    const { api, onUnauthorized } = setup(
      problem(409, { title: "Conflict", status: 409, detail: "Only validated profiles can be published.", request_id: "r-9" }),
    );
    const error = await rejection(api.publishProfile("abc"));
    expect(error.status).toBe(409);
    expect(error.detail).toBe("Only validated profiles can be published.");
    expect(error.requestId).toBe("r-9");
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("reports a 401 so the user is sent back to sign-in", async () => {
    const { api, onUnauthorized } = setup(problem(401, { title: "Unauthorized", status: 401, request_id: "r-1" }));
    const error = await rejection(api.me());
    expect(error.status).toBe(401);
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("turns a network failure into an ApiError with status 0", async () => {
    const { api } = setup(new TypeError("Failed to fetch"));
    const error = await rejection(api.me());
    expect(error.status).toBe(0);
    expect(error.detail).toBe("Failed to fetch");
  });

  it("omits the Authorization header when there is no token", async () => {
    const { api, fetchFn } = setup(new Response("{}", { status: 200 }), null);
    await api.me();
    expect(new Headers(fetchFn.mock.calls[0]![1]?.headers).has("Authorization")).toBe(false);
  });
});
