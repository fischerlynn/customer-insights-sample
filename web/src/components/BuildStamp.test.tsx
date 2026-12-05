import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import { ApiProvider } from "../api/ApiContext";
import { AppConfigProvider, parseConfig } from "../config";
import { analystMe } from "../test/fixtures";
import { makeApi } from "../test/render";
import { BuildStamp } from "./BuildStamp";

const config = parseConfig({
  oidc: { authority: "http://localhost:9000", client_id: "insights-web", scope: "openid" },
  api_base: "/api/v1",
  build: "0123456789abcdef0123456789abcdef01234567",
});

describe("BuildStamp", () => {
  it("shows the web build from config and the API build from /me, with an explaining title", async () => {
    const api = makeApi({ me: () => Promise.resolve({ ...analystMe, build: "abc1234" }) });
    render(
      <AppConfigProvider value={config}>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <ApiProvider api={api}>
            <BuildStamp />
          </ApiProvider>
        </QueryClientProvider>
      </AppConfigProvider>,
    );
    const stamp = screen.getByTestId("build-stamp");
    expect(await screen.findByText("abc1234")).toBeInTheDocument();
    expect(stamp).toHaveTextContent("web 0123456 · api abc1234");
    expect(stamp).toHaveAttribute("title", expect.stringContaining("commit each running image was built from"));
  });
});
