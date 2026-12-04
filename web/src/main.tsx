import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { createOidcAuthClient } from "./auth/oidc";
import { loadConfig } from "./config";
import "./styles/global.css";

const container = document.getElementById("root");
if (!container) throw new Error("index.html is missing #root");
const root = createRoot(container);

loadConfig().then(
  (config) => {
    root.render(
      <StrictMode>
        <App config={config} authClient={createOidcAuthClient(config.oidc)} />
      </StrictMode>,
    );
  },
  (error: unknown) => {
    root.render(
      <main className="page">
        <div className="state state--error" role="alert">
          <p className="state__title">The workspace could not start</p>
          <p className="state__body">{error instanceof Error ? error.message : "config.json could not be read."}</p>
        </div>
      </main>,
    );
  },
);
