import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import { adminMe } from "../test/fixtures";
import { makeApi, renderWithProviders } from "../test/render";
import { GuidePanel } from "./GuidePanel";

function what(): HTMLElement {
  const found = screen.getByTestId("guide-step-summary").querySelector<HTMLElement>(".guide-step__what");
  if (!found) throw new Error("step 2 has no wording");
  return found;
}
const SAYS_NONE = /no profile/i;
const SAYS_SOME = /\bmarked\b|published profile|opens the profile/i;

beforeEach(() => {
  localStorage.clear();
});
afterEach(() => {
  localStorage.clear();
});

describe("guide step 2 before the list of profiles is known", () => {
  it("while the list is loading, says neither that there is a profile nor that there is none", () => {
    const api = makeApi({ me: () => Promise.resolve(adminMe), listProfiles: () => new Promise(() => undefined) });
    renderWithProviders(<GuidePanel />, { api, path: "/customers" });
    const text = what().textContent;
    expect(text).not.toMatch(SAYS_NONE);
    expect(text).not.toMatch(SAYS_SOME);
  });

  it("when the list could not be loaded, says neither that there is a profile nor that there is none", async () => {
    const api = makeApi({
      me: () => Promise.resolve(adminMe),
      listProfiles: () => Promise.reject(new ApiError({ status: 500, title: "Internal Server Error" })),
    });
    renderWithProviders(<GuidePanel />, { api, path: "/customers" });
    await waitFor(() => {
      expect(what()).toHaveTextContent(/could not be loaded/);
    });
    const text = what().textContent;
    expect(text).not.toMatch(SAYS_NONE);
    expect(text).not.toMatch(SAYS_SOME);
  });

  it("when the tenant really has none, says so and does not ask to read its summary", async () => {
    const api = makeApi({ me: () => Promise.resolve(adminMe), listProfiles: () => Promise.resolve({ items: [] }) });
    renderWithProviders(<GuidePanel />, { api, path: "/customers" });
    await waitFor(() => {
      expect(what()).toHaveTextContent(SAYS_NONE);
    });
    expect(what()).not.toHaveTextContent(/read its written summary/i);
  });
});
