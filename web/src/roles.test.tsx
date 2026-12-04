import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Me } from "./api/types";
import {
  acceptedDataset,
  adminMe,
  analystMe,
  auditPage,
  profileDetail,
  publishedSummary,
  rejectedDataset,
  validatedProfile,
} from "./test/fixtures";
import { makeApi, renderApp } from "./test/render";

function apiFor(me: Me) {
  return makeApi({
    me: () => Promise.resolve(me),
    listDatasets: () => Promise.resolve({ items: [rejectedDataset, acceptedDataset] }),
    listProfiles: () => Promise.resolve({ items: [publishedSummary] }),
    getProfile: () => Promise.resolve(validatedProfile),
    listAudit: () => Promise.resolve(auditPage),
    verifyAudit: () => Promise.resolve({ valid: true, entries: 1, first_invalid_seq: null }),
  });
}

describe("role-gated UI", () => {
  describe("audit link", () => {
    it("is hidden from analysts", async () => {
      renderApp({ api: apiFor(analystMe), path: "/profiles" });
      expect(await screen.findByText("Orchard Demo Retail")).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Profiles" })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Audit log" })).toBeNull();
    });

    it("is shown to admins", async () => {
      renderApp({ api: apiFor(adminMe), path: "/profiles" });
      expect(await screen.findByRole("link", { name: "Audit log" })).toHaveAttribute("href", "/admin/audit");
    });

    it("guards direct navigation by an analyst", async () => {
      const listAudit = vi.fn(() => Promise.resolve(auditPage));
      renderApp({ api: { ...apiFor(analystMe), listAudit }, path: "/admin/audit" });
      expect(await screen.findByRole("heading", { name: "This page is for admins" })).toBeInTheDocument();
      expect(listAudit).not.toHaveBeenCalled();
    });

    it("lets an admin verify the chain", async () => {
      const user = userEvent.setup();
      renderApp({ api: apiFor(adminMe), path: "/admin/audit" });
      expect(await screen.findByText("profile.published")).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Verify chain" }));
      expect(await screen.findByTestId("verify-result")).toHaveTextContent("Chain valid");
    });
  });

  describe("upload form", () => {
    it("is hidden from analysts", async () => {
      renderApp({ api: apiFor(analystMe), path: "/profiles" });
      expect(await screen.findByTestId("dataset-accepted")).toBeInTheDocument();
      expect(screen.queryByRole("form", { name: "Upload a dataset" })).toBeNull();
    });

    it("is shown to admins, and shows the gate report for the result", async () => {
      const user = userEvent.setup();
      const api = apiFor(adminMe);
      const uploadDataset = vi.fn(() => Promise.resolve(rejectedDataset));
      renderApp({ api: { ...api, uploadDataset }, path: "/profiles" });

      const form = await screen.findByRole("form", { name: "Upload a dataset" });
      expect(form).toBeInTheDocument();
      const file = new File(["customer_ref,email\n"], "export.csv", { type: "text/csv" });
      await user.upload(screen.getByLabelText("CSV file"), file);
      await user.type(screen.getByLabelText("Dataset name"), "Export");
      // jsdom's constraint validation cannot see files set by user-event, so submit the form directly.
      fireEvent.submit(form);

      await waitFor(() => {
        expect(uploadDataset).toHaveBeenCalledWith(file, "Export");
      });
      const message = await screen.findByText("“Export with contact details” was rejected. No rows were stored.");
      const result = message.closest(".upload__result");
      expect(result).toHaveTextContent("Column name looks like a direct identifier.");
      expect(result).toHaveTextContent("Values look like e-mail addresses.");
    });
  });

  it("shows rejected datasets with their reasons to everyone", async () => {
    renderApp({ api: apiFor(analystMe), path: "/profiles" });
    const row = await screen.findByTestId("dataset-rejected");
    expect(row).toHaveTextContent("Rejected");
    expect(row).toHaveTextContent("Values look like e-mail addresses.");
  });

  it("lets anyone build a profile from an accepted dataset", async () => {
    renderApp({ api: apiFor(analystMe), path: "/profiles" });
    const row = await screen.findByTestId("dataset-accepted");
    expect(row.querySelector("button")).toHaveTextContent("Build profile");
    expect(screen.getByTestId("dataset-rejected").querySelector("button")).toBeNull();
  });

  describe("publish button", () => {
    it("is hidden from analysts", async () => {
      renderApp({ api: apiFor(analystMe), path: `/profiles/${validatedProfile.id}` });
      expect(await screen.findByRole("heading", { name: "Written summary" })).toBeInTheDocument();
      await waitFor(() => {
        expect(screen.getByText("Orchard Analyst")).toBeInTheDocument();
      });
      expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
    });

    it("is hidden from admins once a profile is published", async () => {
      const api = { ...apiFor(adminMe), getProfile: () => Promise.resolve(profileDetail) };
      renderApp({ api, path: `/profiles/${profileDetail.id}` });
      await screen.findByRole("heading", { name: "Written summary" });
      await screen.findByRole("link", { name: "Audit log" });
      expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
    });

    it("asks an admin to confirm before publishing a validated profile", async () => {
      const user = userEvent.setup();
      const api = apiFor(adminMe);
      const publishProfile = vi.fn(() => Promise.resolve(profileDetail));
      renderApp({ api: { ...api, publishProfile }, path: `/profiles/${validatedProfile.id}` });

      await user.click(await screen.findByRole("button", { name: "Publish" }));
      expect(publishProfile).not.toHaveBeenCalled();
      expect(screen.getByText(/Publish this profile\?/)).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Cancel" }));
      expect(publishProfile).not.toHaveBeenCalled();

      await user.click(screen.getByRole("button", { name: "Publish" }));
      await user.click(screen.getByRole("button", { name: "Confirm publish" }));
      expect(publishProfile).toHaveBeenCalledWith(validatedProfile.id);
      await waitFor(() => {
        expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
      });
      expect(screen.getByText("Published", { selector: ".pill" })).toBeInTheDocument();
    });
  });
});
