import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { acceptedDataset, adminMe, analystMe, publishedSummary, rejectedDataset } from "../test/fixtures";
import { makeApi, renderApp, renderWithProviders } from "../test/render";
import { ErrorView } from "./States";

/** HTTP reason phrases and programmer text a reader should never see. */
const RAW = /Not Found|Too Many Requests|Failed to fetch|Unprocessable|Request failed with status/;

const notFound = (detail: string, requestId: string | null = null) =>
  new ApiError({ status: 404, title: "Not Found", detail, requestId });

describe("error messages say what happened and what to do next", () => {
  it("a profile that no longer exists has a page heading, mentions a workspace reset and links back to Profiles", async () => {
    const api = makeApi({
      me: () => Promise.resolve(analystMe),
      getProfile: () => Promise.reject(notFound("Profile not found.", "req-404")),
    });
    renderApp({ api, path: "/profiles/gone" });

    const alert = await screen.findByRole("alert");
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(within(alert).getByRole("heading", { level: 1 })).toHaveTextContent("The profile could not be loaded");
    expect(alert).toHaveTextContent(/workspace reset/);
    expect(alert).not.toHaveTextContent(RAW);
    expect(alert).toHaveTextContent("req-404");
    expect(within(alert).getByRole("link", { name: "Back to Profiles" })).toHaveAttribute("href", "/profiles");
  });

  it("another workspace's profile reads exactly like a deleted one", async () => {
    const texts: string[] = [];
    for (const detail of ["Profile not found.", "Profile belongs to another tenant."]) {
      const api = makeApi({
        me: () => Promise.resolve(analystMe),
        getProfile: () => Promise.reject(notFound(detail)),
      });
      const view = renderApp({ api, path: "/profiles/someone-elses" });
      texts.push((await screen.findByRole("alert")).textContent);
      view.unmount();
    }
    expect(texts[0]).toBe(texts[1]);
  });

  it("a customer that no longer exists links back to Customers", async () => {
    const api = makeApi({
      me: () => Promise.resolve(analystMe),
      getCustomer: () => Promise.reject(notFound("Customer not found.")),
    });
    renderApp({ api, path: "/customers/c_000" });

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(alert).toHaveTextContent(/workspace reset/);
    expect(alert).not.toHaveTextContent(RAW);
    expect(within(alert).getByRole("link", { name: "Back to Customers" })).toHaveAttribute("href", "/customers");
  });

  it("an unreachable server offers Try again, which loads the list once it answers", async () => {
    const user = userEvent.setup();
    const unreachable = new ApiError({ status: 0, title: "The server could not be reached", detail: "Failed to fetch" });
    const listProfiles = vi
      .fn()
      .mockRejectedValueOnce(unreachable)
      .mockResolvedValue({ items: [publishedSummary] });
    const api = makeApi({
      me: () => Promise.resolve(analystMe),
      listDatasets: () => Promise.resolve({ items: [acceptedDataset] }),
      listProfiles,
    });
    renderApp({ api, path: "/profiles" });

    const alert = await screen.findByRole("alert");
    expect(alert).not.toHaveTextContent(RAW);
    expect(alert).toHaveTextContent(/try again/i);
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(screen.queryByRole("alert")).toBeNull();
    });
    expect(listProfiles).toHaveBeenCalledTimes(2);
  });

  it("the daily limit says when it resets, keeps the request ID and never says Too Many Requests", () => {
    const error = new ApiError({
      status: 429,
      title: "Too Many Requests",
      detail: "Daily decision-model limit reached: only 3 of 200 calls remain today.",
      requestId: "req-limit",
      retryAfterSeconds: 3600,
    });
    renderWithProviders(<ErrorView error={error} context="The profile could not be built" />, { api: makeApi() });

    const alert = screen.getByRole("alert");
    expect(alert).not.toHaveTextContent(RAW);
    expect(alert).toHaveTextContent(/resets at \d{1,2}:\d{2}/);
    expect(alert).toHaveTextContent(/try again after/i);
    expect(alert).toHaveTextContent("req-limit");
  });

  it("a rejected upload names the columns a file needs and says to fix it and upload again", async () => {
    const user = userEvent.setup();
    const api = makeApi({
      me: () => Promise.resolve(adminMe),
      listDatasets: () => Promise.resolve({ items: [acceptedDataset] }),
      listProfiles: () => Promise.resolve({ items: [publishedSummary] }),
      uploadDataset: () => Promise.resolve(rejectedDataset),
    });
    renderApp({ api, path: "/profiles" });

    const form = await screen.findByRole("form", { name: "Upload a dataset" });
    await user.upload(screen.getByLabelText("CSV file"), new File(["email\n"], "export.csv", { type: "text/csv" }));
    await user.type(screen.getByLabelText("Dataset name"), "Export");
    fireEvent.submit(form);

    const title = await waitFor(() => {
      const found = document.querySelector(".upload__result-title");
      expect(found).not.toBeNull();
      return found as HTMLElement;
    });
    expect(title).toHaveTextContent(/customer_ref, occurred_at, amount, category, channel/);
    expect(title).toHaveTextContent(/fix the file and upload it again/i);
  });

  it("an upload refused as not valid says which columns a file needs, without raw status text", async () => {
    const user = userEvent.setup();
    const api = makeApi({
      me: () => Promise.resolve(adminMe),
      listDatasets: () => Promise.resolve({ items: [acceptedDataset] }),
      listProfiles: () => Promise.resolve({ items: [publishedSummary] }),
      uploadDataset: () =>
        Promise.reject(
          new ApiError({
            status: 422,
            title: "Unprocessable Content",
            detail: "The request is not valid.",
            fieldErrors: [{ field: "file", message: "Field required" }],
          }),
        ),
    });
    renderApp({ api, path: "/profiles" });

    const form = await screen.findByRole("form", { name: "Upload a dataset" });
    await user.upload(screen.getByLabelText("CSV file"), new File(["x\n"], "x.csv", { type: "text/csv" }));
    await user.type(screen.getByLabelText("Dataset name"), "X");
    fireEvent.submit(form);

    const alert = await screen.findByRole("alert");
    expect(alert).not.toHaveTextContent(RAW);
    expect(alert).toHaveTextContent(/customer_ref, occurred_at, amount, category, channel/);
    expect(alert).toHaveTextContent(/upload it again/i);
  });
});
