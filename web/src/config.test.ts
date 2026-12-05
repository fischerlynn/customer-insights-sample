import { describe, expect, it } from "vitest";
import { parseConfig } from "./config";

const base = {
  oidc: { authority: "http://localhost:9000", client_id: "insights-web", scope: "openid profile" },
  api_base: "/api/v1",
};

describe("parseConfig", () => {
  it("reads the build and the guide switch", () => {
    const config = parseConfig({ ...base, build: "abc1234", demo_guide: true });
    expect(config.build).toBe("abc1234");
    expect(config.demo_guide).toBe(true);
  });

  it("defaults a missing build to unknown and the guide to off", () => {
    const config = parseConfig(base);
    expect(config.build).toBe("unknown");
    expect(config.demo_guide).toBe(false);
  });

  it("treats anything but true as the guide being off", () => {
    expect(parseConfig({ ...base, build: "", demo_guide: "on" })).toMatchObject({ build: "unknown", demo_guide: false });
  });
});
