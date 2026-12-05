import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Sample } from "../api/samples";
import { adminMe, analystMe } from "../test/fixtures";
import { makeApi, makeHttp, renderApp } from "../test/render";

const samples: Sample[] = [
  {
    name: "planted-trait",
    title: "Planted trait",
    description: "A trait planted among the valuable customers.",
    expected: "The profile lists the trait with a lift close to 3.",
  },
  {
    name: "shuffled-history",
    title: "Shuffled history",
    description: "Purchases after the cutoff shuffled across customers.",
    expected: "The holdout test fails.",
  },
];

function samplesApi(me = adminMe) {
  const fetchRaw = vi.fn(() => Promise.resolve(new Response("customer_ref\n", { headers: { "Content-Type": "text/csv" } })));
  const http = makeHttp({
    getJson: <T,>(path: string): Promise<T> =>
      path === "/samples" ? Promise.resolve({ items: samples } as T) : Promise.reject(new Error(path)),
    fetchRaw,
  });
  return { api: makeApi({ http, me: () => Promise.resolve(me) }), fetchRaw };
}

describe("SamplesPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("lists each file with what it tests and the expected result, and points admins to the upload form", async () => {
    const { api } = samplesApi();
    renderApp({ api, path: "/samples" });

    const item = await screen.findByTestId("sample-planted-trait");
    expect(within(item).getByRole("heading", { name: /Planted trait/ })).toBeInTheDocument();
    expect(within(item).getByText("A trait planted among the valuable customers.")).toBeInTheDocument();
    expect(within(item).getByText("The profile lists the trait with a lift close to 3.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Download .*\.csv$/ })).toHaveLength(2);
    const hint = screen.getByTestId("samples-upload-hint");
    expect(within(hint).getByRole("link", { name: "Profiles" })).toHaveAttribute("href", "/profiles");
  });

  it("tells analysts that only admins can upload", async () => {
    const { api } = samplesApi(analystMe);
    renderApp({ api, path: "/samples" });
    await screen.findByTestId("sample-planted-trait");
    expect(await screen.findByText(/Only an admin of your workspace can upload/)).toBeInTheDocument();
  });

  it("downloads a file through the authorised client", async () => {
    const user = userEvent.setup();
    const createObjectURL = vi.fn(() => "blob:sample");
    const revokeObjectURL = vi.fn();
    URL.createObjectURL = createObjectURL;
    URL.revokeObjectURL = revokeObjectURL;
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    const { api, fetchRaw } = samplesApi();
    renderApp({ api, path: "/samples" });

    await user.click(await screen.findByRole("button", { name: "Download planted-trait.csv" }));

    expect(fetchRaw).toHaveBeenCalledWith("/samples/planted-trait.csv", expect.anything());
    await vi.waitFor(() => {
      expect(click).toHaveBeenCalled();
    });
    expect(createObjectURL).toHaveBeenCalled();
  });
});
