// SPDX-License-Identifier: AGPL-3.0-only
// @vitest-environment-options {"url":"https://beepcorn.test"}
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { AuthGate } from "./AuthGate";

const bootstrap = "s".repeat(43);
const password = "a long fixture password";
const authApi = "/api/v1/auth";
const unclaimed = { mode: "unclaimed", authenticated: false };
const signedOut = { mode: "password", authenticated: false };
const signedIn = { mode: "password", authenticated: true };
const disabled = { mode: "disabled", authenticated: false };

function status(payload: object) {
  return Response.json(payload);
}

function completed() {
  return new Response(null, { status: 204 });
}

function mockRequests(...responses: Response[]) {
  const fetchMock = vi.fn<typeof fetch>();
  for (const response of responses) fetchMock.mockResolvedValueOnce(response);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function showAuth() {
  return render(<AuthGate><p>Card collection</p></AuthGate>);
}

function enter(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function submit(name: string) {
  fireEvent.click(screen.getByRole("button", { name }));
}

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
});

test("sets up password mode once, then prompts for sign-in", async () => {
  const requests = mockRequests(status(unclaimed), completed(), status(signedOut));
  showAuth();
  await screen.findByRole("heading", { name: "Set up Beepcorn" });

  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Complete setup" }).disabled).toBe(true);
  enter("Setup secret", bootstrap);
  fireEvent.click(screen.getByRole("radio", { name: "Require a password" }));
  enter("New password", password);
  submit("Complete setup");

  await screen.findByRole("heading", { name: "Sign in to Beepcorn" });
  expect(requests).toHaveBeenNthCalledWith(2, `${authApi}/setup`, expect.objectContaining({
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    headers: { "X-Beepcorn-Request": "1", "Content-Type": "application/json" },
    body: JSON.stringify({ bootstrap_secret: bootstrap, mode: "password", password }),
  }));
  expect(screen.queryByLabelText("Setup secret")).toBeNull();
  expect(screen.getByLabelText<HTMLInputElement>("Password").value).toBe("");
  expect(screen.queryByText("Card collection")).toBeNull();
  expect(window.localStorage.length).toBe(0);
  expect(window.sessionStorage.length).toBe(0);
});

test("requires separate confirmation when disabling sign-in", async () => {
  const requests = mockRequests(status(unclaimed), completed(), status(disabled));
  showAuth();
  await screen.findByRole("heading", { name: "Set up Beepcorn" });
  enter("Setup secret", bootstrap);
  fireEvent.click(screen.getByRole("radio", { name: "Require a password" }));
  enter("New password", password);
  fireEvent.click(screen.getByRole("radio", { name: "Disable sign-in" }));

  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Complete setup" }).disabled).toBe(true);
  expect(requests).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("checkbox", { name: /anyone who can reach this server/i }));
  submit("Complete setup");

  await screen.findByText("Card collection");
  expect(requests).toHaveBeenNthCalledWith(2, `${authApi}/setup`, expect.objectContaining({
    body: JSON.stringify({ bootstrap_secret: bootstrap, mode: "disabled" }),
  }));
  expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  expect(screen.queryByLabelText("Setup secret")).toBeNull();
});

test("handles invalid login and then signs in and out of the current session", async () => {
  const requests = mockRequests(
    status(signedOut),
    Response.json({ detail: "Internal details" }, { status: 401 }),
    completed(),
    status(signedIn),
    completed(),
  );
  showAuth();
  await screen.findByRole("heading", { name: "Sign in to Beepcorn" });
  enter("Password", "wrong fixture password");
  submit("Sign in");
  expect((await screen.findByRole("alert")).textContent).toBe("That password was not accepted.");
  expect(screen.queryByText("Internal details")).toBeNull();

  enter("Password", password);
  submit("Sign in");
  await screen.findByText("Card collection");
  expect(requests).toHaveBeenNthCalledWith(3, `${authApi}/login`, expect.objectContaining({
    headers: { "X-Beepcorn-Request": "1", "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  }));
  submit("Sign out");
  await screen.findByRole("heading", { name: "Sign in to Beepcorn" });
  expect(screen.queryByText("Card collection")).toBeNull();
  expect(screen.getByLabelText<HTMLInputElement>("Password").value).toBe("");
  expect(requests).toHaveBeenNthCalledWith(5, `${authApi}/logout`, expect.objectContaining({
    method: "POST",
    credentials: "same-origin",
    headers: { "X-Beepcorn-Request": "1" },
  }));
});

test("blocks private content until a valid status is returned and lets the user retry", async () => {
  mockRequests(status({ mode: ["disabled"], authenticated: true }), status(signedOut));
  showAuth();
  expect(screen.getByRole("status").textContent).toBe("Checking sign-in status…");
  await screen.findByRole("alert");
  expect(screen.queryByText("Card collection")).toBeNull();
  submit("Try again");
  await screen.findByRole("heading", { name: "Sign in to Beepcorn" });
});

test("uses the server's status when another tab already completed setup", async () => {
  const requests = mockRequests(
    status(unclaimed),
    Response.json({ detail: "Initial setup is complete" }, { status: 409 }),
    status(signedOut),
  );
  showAuth();
  await screen.findByRole("heading", { name: "Set up Beepcorn" });
  enter("Setup secret", bootstrap);
  fireEvent.click(screen.getByRole("radio", { name: "Require a password" }));
  enter("New password", password);
  submit("Complete setup");
  await screen.findByRole("heading", { name: "Sign in to Beepcorn" });
  expect(requests).toHaveBeenCalledTimes(3);
});

test("clears a submitted password when a session cookie is not accepted", async () => {
  mockRequests(status(signedOut), completed(), status(signedOut));
  showAuth();
  await screen.findByRole("heading", { name: "Sign in to Beepcorn" });
  enter("Password", password);
  submit("Sign in");
  expect((await screen.findByRole("alert")).textContent).toMatch(/Check that cookies are enabled/);
  expect(screen.getByLabelText<HTMLInputElement>("Password").value).toBe("");
  expect(screen.queryByText("Card collection")).toBeNull();
});

test("shows a pending sign-in and rejects a second submit until it completes", async () => {
  let finish = (_: Response) => {};
  const response = new Promise<Response>((resolve) => { finish = resolve; });
  const requests = mockRequests(status(signedOut));
  requests.mockImplementationOnce(() => response).mockResolvedValueOnce(status(signedIn));
  showAuth();
  await screen.findByRole("heading", { name: "Sign in to Beepcorn" });
  enter("Password", password);
  submit("Sign in");

  const pendingButton = screen.getByRole<HTMLButtonElement>("button", { name: "Signing in…" });
  expect(pendingButton.matches(":disabled")).toBe(true);
  expect(pendingButton.form?.getAttribute("aria-busy")).toBe("true");
  fireEvent.submit(pendingButton.form!);
  expect(requests).toHaveBeenCalledTimes(2);
  finish(completed());
  await screen.findByText("Card collection");
});
