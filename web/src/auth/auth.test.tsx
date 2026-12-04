import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { makeApi, makeAuthClient, renderApp } from "../test/render";

describe("sign-in flow", () => {
  it("sends a signed-out visitor to the explanation page and returns them afterwards", async () => {
    const user = userEvent.setup();
    const auth = makeAuthClient(null);
    renderApp({ api: makeApi(), auth, path: "/customers?q=c_9" });

    const button = await screen.findByRole("button", { name: "Sign in" });
    expect(screen.getByTestId("location")).toHaveTextContent(/^\/$/);
    expect(screen.getByText(/portfolio sample running on synthetic data/)).toBeInTheDocument();

    await user.click(button);
    expect(auth.signIn).toHaveBeenCalledWith("/customers?q=c_9");
  });

  it("completes the callback and lands on the stored return path", async () => {
    const auth = makeAuthClient(null);
    renderApp({ api: makeApi(), auth, path: "/auth/callback?code=abc&state=xyz" });
    await waitFor(() => {
      expect(screen.getByTestId("location")).toHaveTextContent("/profiles");
    });
    expect(auth.completeSignIn).toHaveBeenCalledOnce();
    expect(await screen.findByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });
});
