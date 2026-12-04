import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CustomerQuery } from "../api/types";
import { analystMe, customerPage, publishedSummary, validatedProfile } from "../test/fixtures";
import { makeApi, renderApp } from "../test/render";
import { SEARCH_DEBOUNCE_MS } from "./CustomersPage";

function customersApi() {
  const listCustomers = vi.fn((query: CustomerQuery) =>
    Promise.resolve({ ...customerPage, offset: query.offset ?? 0 }),
  );
  const api = makeApi({
    me: () => Promise.resolve(analystMe),
    listProfiles: () => Promise.resolve({ items: [validatedProfile, publishedSummary].map((p, i) => ({ ...p, id: `p${i}` })) }),
    listCustomers,
  });
  return { api, listCustomers };
}

const location = () => screen.getByTestId("location").textContent;

describe("CustomersPage", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("debounces the search and keeps it in the URL", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { api, listCustomers } = customersApi();
    renderApp({ api, path: "/customers?segment=valuable" });

    expect(await screen.findByRole("link", { name: "c_9f3a2b7d10" })).toBeInTheDocument();
    expect(listCustomers).toHaveBeenLastCalledWith(
      expect.objectContaining({ segment: "valuable", q: undefined, offset: 0, limit: 25 }),
    );
    const callsBefore = listCustomers.mock.calls.length;

    await user.type(screen.getByRole("searchbox", { name: "Search customer ref" }), "c_9f");
    // Typing alone does not query or touch the URL.
    expect(listCustomers).toHaveBeenCalledTimes(callsBefore);
    expect(location()).toBe("/customers?segment=valuable");

    await act(() => vi.advanceTimersByTimeAsync(SEARCH_DEBOUNCE_MS));

    expect(location()).toBe("/customers?segment=valuable&q=c_9f");
    expect(listCustomers).toHaveBeenCalledTimes(callsBefore + 1);
    expect(listCustomers).toHaveBeenLastCalledWith(expect.objectContaining({ q: "c_9f", segment: "valuable" }));
  });

  it("restores the search box and filters from the URL", async () => {
    const { api, listCustomers } = customersApi();
    renderApp({ api, path: "/customers?q=c_1a&segment=promising" });
    expect(await screen.findByRole("searchbox", { name: "Search customer ref" })).toHaveValue("c_1a");
    expect(screen.getByRole("radio", { name: "Promising" })).toBeChecked();
    await screen.findByRole("link", { name: "c_9f3a2b7d10" });
    expect(listCustomers).toHaveBeenLastCalledWith(expect.objectContaining({ q: "c_1a", segment: "promising" }));
  });

  it("changes segment and resets to the first page", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { api } = customersApi();
    renderApp({ api, path: "/customers?offset=25" });
    await screen.findByRole("link", { name: "c_9f3a2b7d10" });
    await user.click(screen.getByRole("radio", { name: "Promising" }));
    expect(location()).toBe("/customers?segment=promising");
  });

  it("defaults the profile selector to the server's default profile", async () => {
    const { api } = customersApi();
    const listCustomers = vi.fn(() => Promise.resolve({ ...customerPage, profile_id: "p1" }));
    renderApp({ api: { ...api, listCustomers }, path: "/customers" });
    const select = await screen.findByRole("combobox", { name: "Profile" });
    await screen.findByRole("link", { name: "c_9f3a2b7d10" });
    expect(select).toHaveValue("p1");
    expect(within(select).getAllByRole("option")).toHaveLength(2);
  });

  it("shows an empty state for a search with no matches", async () => {
    const { api } = customersApi();
    const listCustomers = vi.fn(() => Promise.resolve({ ...customerPage, items: [], total: 0 }));
    renderApp({ api: { ...api, listCustomers }, path: "/customers?q=zzz" });
    expect(await screen.findByText("No customer refs contain “zzz”")).toBeInTheDocument();
  });
});
