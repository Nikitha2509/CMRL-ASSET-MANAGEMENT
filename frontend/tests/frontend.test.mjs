import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { pathToFileURL } from "node:url";
import * as esbuild from "esbuild";

const FRONTEND_DIR = path.resolve(import.meta.dirname, "..");

function createMemoryStorage() {
  const store = new Map();
  return {
    getItem(k) {
      return store.has(k) ? store.get(k) : null;
    },
    setItem(k, v) {
      store.set(k, String(v));
    },
    removeItem(k) {
      store.delete(k);
    },
    clear() {
      store.clear();
    },
  };
}

// Install minimal browser globals for client & SSR React component tests
globalThis.localStorage = createMemoryStorage();
globalThis.sessionStorage = createMemoryStorage();
globalThis.window = {
  localStorage: globalThis.localStorage,
  sessionStorage: globalThis.sessionStorage,
  location: { origin: "http://localhost:5173", pathname: "/login", href: "http://localhost:5173/login" },
  addEventListener() {},
  removeEventListener() {},
};

const bundleDir = fs.mkdtempSync(path.join(os.tmpdir(), "cmrl-fe-test-"));

async function bundleAndImport(entrySource, filename) {
  const entryPath = path.join(bundleDir, filename);
  const outPath = path.join(bundleDir, `${filename}.cjs`);
  fs.writeFileSync(entryPath, entrySource, "utf-8");

  await esbuild.build({
    entryPoints: [entryPath],
    outfile: outPath,
    bundle: true,
    format: "cjs",
    platform: "node",
    jsx: "automatic",
    define: {
      "import.meta.env": "{}",
    },
    alias: {
      "@": path.join(FRONTEND_DIR, "src"),
    },
    resolveExtensions: [".tsx", ".ts", ".jsx", ".js"],
    nodePaths: [path.join(FRONTEND_DIR, "node_modules")],
  });

  return import(pathToFileURL(outPath).href);
}

test("Auth token storage respects Remember Me and clears cleanly", async () => {
  const mod = await bundleAndImport(
    `export { getAuthToken, setAuthToken, getApiErrorMessage } from "@/api/client";`,
    "client_test.ts"
  );

  globalThis.localStorage.clear();
  globalThis.sessionStorage.clear();

  mod.setAuthToken("token-persistent", true);
  assert.equal(globalThis.localStorage.getItem("cmrl_itam_token"), "token-persistent");
  assert.equal(globalThis.sessionStorage.getItem("cmrl_itam_token"), null);
  assert.equal(mod.getAuthToken(), "token-persistent");

  mod.setAuthToken("token-session", false);
  assert.equal(globalThis.localStorage.getItem("cmrl_itam_token"), null);
  assert.equal(globalThis.sessionStorage.getItem("cmrl_itam_token"), "token-session");
  assert.equal(mod.getAuthToken(), "token-session");

  mod.setAuthToken(null);
  assert.equal(mod.getAuthToken(), null);

  const apiErr = { isAxiosError: true, response: { status: 403, data: { detail: "Selected login tab mismatch" } } };
  assert.equal(mod.getApiErrorMessage(apiErr, "Fallback"), "Selected login tab mismatch");
  assert.equal(mod.getApiErrorMessage(new Error("boom"), "Fallback"), "Fallback");
});

test("LoginPage renders 4 role tabs, Remember me, and Terms of Service with accessible roles", async () => {
  const mod = await bundleAndImport(
    `
    import React from "react";
    import { renderToStaticMarkup } from "react-dom/server";
    import { MemoryRouter } from "react-router-dom";
    import { AuthProvider } from "@/context/AuthContext";
    import { LoginPage } from "@/pages/LoginPage";
    export function renderLogin() {
      return renderToStaticMarkup(
        <MemoryRouter>
          <AuthProvider>
            <LoginPage />
          </AuthProvider>
        </MemoryRouter>
      );
    }
    `,
    "login_test.tsx"
  );

  const html = mod.renderLogin();
  assert.match(html, /CMRL ITAM Login/);
  assert.match(html, /role="tablist"/);
  for (const label of ["User", "Store Keeper", "Technician", "Admin"]) {
    assert.match(html, new RegExp(`role="tab"[^>]*>${label}<`));
  }
  assert.match(html, /Welcome Back/);
  assert.match(html, /Remember me/);
  assert.match(html, /Terms of Service/);
});

test("Modal and WarrantyBadge render accessible attributes and expected states", async () => {
  const mod = await bundleAndImport(
    `
    import React from "react";
    import { renderToStaticMarkup } from "react-dom/server";
    import { Modal } from "@/components/ui";
    import { WarrantyBadge } from "@/components/StatusBadge";
    export function renderComponents() {
      return {
        modal: renderToStaticMarkup(
          <Modal open={true} onClose={() => {}} title="Confirm Import" subtitle="Review validation">
            <p>Body</p>
          </Modal>
        ),
        active: renderToStaticMarkup(<WarrantyBadge state="ACTIVE" daysRemaining={120} />),
        expiring: renderToStaticMarkup(<WarrantyBadge state="EXPIRING" daysRemaining={12} />),
        expired: renderToStaticMarkup(<WarrantyBadge state="EXPIRED" daysRemaining={-5} />),
        missing: renderToStaticMarkup(<WarrantyBadge state="MISSING" />),
        retired: renderToStaticMarkup(<WarrantyBadge state="RETIRED" />),
      };
    }
    `,
    "ui_test.tsx"
  );

  const out = mod.renderComponents();
  assert.match(out.modal, /role="dialog"/);
  assert.match(out.modal, /aria-modal="true"/);
  assert.match(out.modal, /aria-label="Close modal"/);
  assert.match(out.active, /120d/);
  assert.match(out.expiring, /12d/);
  assert.match(out.expired, /Expired/);
  assert.match(out.missing, /Missing/);
  assert.match(out.retired, /Retired/);
});
