// SPDX-License-Identifier: AGPL-3.0-only
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { PlexWizard } from "./PlexWizard";

afterEach(cleanup);

const base = "/api/v1/settings/plex";
const signInId = "762bc7ee-cd4d-43b0-9e24-e8d154449e5b";
const authorizationUrl = "https://app.plex.tv/auth#?clientID=test&code=fixture-code";
const localOrigin = "https://local.plex.example.test:32400";
const remoteOrigin = "https://remote.plex.example.test";
const server = { id: "fixture-server", name: "Fixture Plex", https_origins: [localOrigin, remoteOrigin] };
const films = { id: "5", name: "Films", kind: "film" };
const series = { id: "7", name: "Series", kind: "series" };
const selection = { account_profile_id: "70", server_id: server.id, server_url: remoteOrigin, library_ids: [films.id] };
const unconfigured = { token_configured: false, locked: {}, selection: null };
const configured = { token_configured: true, locked: {}, selection };
const secret = "fixture-plex-token";
const privateDetail = "private-provider-response";

function fixture({
  settings = unconfigured,
  signInChecks = ["authorized"],
  failDiscovery = false,
  failSave = false,
  signInUrl = authorizationUrl,
}: {
  settings?: { token_configured: boolean; locked: { token?: string }; selection: typeof selection | null };
  signInChecks?: string[];
  failDiscovery?: boolean;
  failSave?: boolean;
  signInUrl?: string;
} = {}) {
  const checks = [...signInChecks];
  const request = vi.fn<typeof fetch>(async (input, options) => {
    const path = String(input);
    const method = options?.method ?? "GET";
    const data = options?.body ? JSON.parse(String(options.body)) : {};
    if (path === base && method === "GET") return Response.json(settings);
    if (path === base && method === "PUT") {
      if (failSave) {
        failSave = false;
        return Response.json({ detail: privateDetail }, { status: 502 });
      }
      return Response.json({
        ...settings,
        token_configured: true,
        selection: {
          account_profile_id: "70",
          server_id: data.server_id,
          server_url: data.server_url,
          library_ids: data.library_ids,
        },
      });
    }
    if (path === `${base}/discover` && method === "POST") {
      if (!data.server_id && failDiscovery) {
        failDiscovery = false;
        return Response.json({ detail: privateDetail }, { status: 502 });
      }
      return Response.json({
        account_profile_id: "70",
        home_profile_ids: ["70"],
        servers: [server],
        libraries: data.server_id ? [films, series] : null,
      });
    }
    if (path === `${base}/sign-in` && method === "POST") {
      return Response.json({ id: signInId, status: "pending", authorization_url: signInUrl, expires_in: 300 });
    }
    if (path === `${base}/sign-in/${signInId}/check` && method === "POST") {
      const status = checks.shift() ?? "authorized";
      if (status === "failure") return Response.json({ detail: privateDetail }, { status: 502 });
      return Response.json({ id: signInId, status });
    }
    if (path === `${base}/sign-in/${signInId}` && method === "DELETE") {
      return Response.json({ id: signInId, status: "cancelled" });
    }
    throw new Error(`Unexpected test request ${method} ${path}`);
  });

  return {
    request,
    bodies(path: string, method: string) {
      return request.mock.calls.filter(([input, options]) => input === path && options?.method === method)
        .map(([, options]) => options?.body ? JSON.parse(String(options.body)) : undefined);
    },
  };
}

async function chooseLibraries() {
  const chooser = await screen.findByLabelText<HTMLSelectElement>("Plex server");
  fireEvent.change(chooser, { target: { value: server.id } });
  fireEvent.change(screen.getByLabelText("Server connection"), { target: { value: remoteOrigin } });
  fireEvent.click(screen.getByRole("button", { name: "Find libraries" }));
  return screen.findByRole<HTMLInputElement>("checkbox", { name: /^Films/ });
}

test("guided sign-in retries a failed check, waits for authorization, and saves without a token", async () => {
  const { request, bodies } = fixture({ signInChecks: ["failure", "pending", "authorized"] });
  render(<PlexWizard request={request} />);
  fireEvent.click(await screen.findByRole("button", { name: "Guided sign-in" }));
  const signIn = await screen.findByRole<HTMLAnchorElement>("link", { name: "Open Plex sign-in" });
  expect(signIn.href).toBe(authorizationUrl);
  expect(signIn.target).toBe("_blank");
  const check = screen.getByRole("button", { name: "Check sign-in" });
  fireEvent.click(check);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText(privateDetail)).toBeNull();
  fireEvent.click(check);
  await waitFor(() => expect(bodies(`${base}/sign-in/${signInId}/check`, "POST")).toHaveLength(2));
  await waitFor(() => expect(check).toHaveProperty("disabled", false));
  expect(bodies(`${base}/discover`, "POST")).toHaveLength(0);
  fireEvent.click(check);
  fireEvent.click(await chooseLibraries());
  fireEvent.click(screen.getByRole("button", { name: "Save Plex settings" }));
  expect(await screen.findByText("Plex settings saved.")).toBeTruthy();
  expect(screen.getByText("Signed-in Plex account ID · 70")).toBeTruthy();
  expect(bodies(base, "PUT")).toEqual([{
    sign_in_id: signInId, server_id: server.id, server_url: remoteOrigin, library_ids: [films.id],
  }]);
  expect(bodies(`${base}/discover`, "POST")).toEqual([
    { sign_in_id: signInId },
    { sign_in_id: signInId, server_id: server.id, server_url: remoteOrigin },
  ]);
  expect(new Headers(request.mock.calls.find(([path, options]) => path === base && options?.method === "PUT")?.[1]?.headers)
    .get("X-Beepcorn-Request")).toBe("1");
});

test("cancelling guided sign-in cancels its server attempt and returns to sign-in methods", async () => {
  const { request, bodies } = fixture();
  render(<PlexWizard request={request} />);
  fireEvent.click(await screen.findByRole("button", { name: "Guided sign-in" }));
  await screen.findByRole("link", { name: "Open Plex sign-in" });
  fireEvent.click(screen.getByRole("button", { name: "Cancel setup" }));
  expect(await screen.findByRole("button", { name: "Guided sign-in" })).toBeTruthy();
  expect(bodies(`${base}/sign-in/${signInId}`, "DELETE")).toHaveLength(1);
  expect(bodies(`${base}/discover`, "POST")).toHaveLength(0);
  expect(screen.queryByRole("link", { name: "Open Plex sign-in" })).toBeNull();
});

test("guided sign-in rejects authorization URLs outside Plex", async () => {
  const { request } = fixture({ signInUrl: "https://app.plex.tv.example.test/auth#?code=fixture-code" });
  render(<PlexWizard request={request} />);
  fireEvent.click(await screen.findByRole("button", { name: "Guided sign-in" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByRole("link", { name: "Open Plex sign-in" })).toBeNull();
});

test.each(["denied", "expired"])("guided sign-in can restart after an attempt is %s", async (status) => {
  const { request, bodies } = fixture({ signInChecks: [status] });
  render(<PlexWizard request={request} />);
  fireEvent.click(await screen.findByRole("button", { name: "Guided sign-in" }));
  fireEvent.click(await screen.findByRole("button", { name: "Check sign-in" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(bodies(`${base}/discover`, "POST")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Guided sign-in" }));
  expect(await screen.findByRole("link", { name: "Open Plex sign-in" })).toBeTruthy();
  expect(bodies(`${base}/sign-in`, "POST")).toHaveLength(2);
});

test("pasted tokens stay masked through discovery retry and out of provider error text", async () => {
  const { request, bodies } = fixture({ failDiscovery: true, failSave: true });
  render(<PlexWizard request={request} />);
  fireEvent.click(await screen.findByRole("button", { name: "Use Plex token" }));
  const token = screen.getByLabelText<HTMLInputElement>("Plex token");
  expect(token.type).toBe("password");
  expect(token.value).toBe("");
  fireEvent.change(token, { target: { value: secret } });
  fireEvent.click(screen.getByRole("button", { name: "Find servers" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByLabelText<HTMLInputElement>("Plex token").type).toBe("password");
  expect(screen.queryByText(privateDetail)).toBeNull();
  fireEvent.change(screen.getByLabelText("Plex token"), { target: { value: secret } });
  fireEvent.click(screen.getByRole("button", { name: "Find servers" }));
  fireEvent.click(await chooseLibraries());
  expect(screen.queryByText(secret)).toBeNull();
  const save = screen.getByRole("button", { name: "Save Plex settings" });
  fireEvent.click(save);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText(privateDetail)).toBeNull();
  fireEvent.click(save);
  expect(await screen.findByText("Plex settings saved.")).toBeTruthy();
  const body = { token: secret, server_id: server.id, server_url: remoteOrigin, library_ids: [films.id] };
  expect(bodies(base, "PUT")).toEqual([body, body]);
  expect(bodies(`${base}/discover`, "POST")).toEqual([
    { token: secret }, { token: secret }, { token: secret, server_id: server.id, server_url: remoteOrigin },
  ]);
});

test("an environment token locks both sign-in methods and still allows library selection", async () => {
  const { request, bodies } = fixture({
    settings: { ...configured, locked: { token: "BEEPCORN_PLEX_TOKEN" } },
  });
  render(<PlexWizard request={request} />);
  const useConfigured = await screen.findByRole("button", { name: "Use configured token" });
  expect(screen.getByText(/BEEPCORN_PLEX_TOKEN/)).toBeTruthy();
  for (const label of ["Guided sign-in", "Use Plex token"]) {
    const method = screen.queryByRole<HTMLButtonElement>("button", { name: label });
    expect(method === null || method.disabled).toBe(true);
  }
  fireEvent.click(useConfigured);
  const filmsCheckbox = await chooseLibraries();
  expect(filmsCheckbox.checked).toBe(true);
  fireEvent.click(screen.getByRole("checkbox", { name: /^Series/ }));
  fireEvent.click(screen.getByRole("button", { name: "Save Plex settings" }));
  expect(await screen.findByText("Plex settings saved.")).toBeTruthy();
  expect(bodies(base, "PUT")).toEqual([{
    server_id: server.id, server_url: remoteOrigin, library_ids: [films.id, series.id],
  }]);
  expect(bodies(`${base}/discover`, "POST")).toEqual([
    {}, { server_id: server.id, server_url: remoteOrigin },
  ]);
});
