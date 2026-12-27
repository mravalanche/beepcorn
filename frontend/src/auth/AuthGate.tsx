// SPDX-License-Identifier: AGPL-3.0-only
import {
  type FormEvent,
  type ReactNode,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { Button, CheckboxField, Feedback, Loading, TextField } from "../ui";
import "./auth.css";

type AuthStatus = {
  mode: "unclaimed" | "password" | "disabled";
  authenticated: boolean;
};

type Setup = {
  action: "setup";
  body:
    | { bootstrap_secret: string; mode: "password"; password: string }
    | { bootstrap_secret: string; mode: "disabled" };
};

type AuthRequest =
  | Setup
  | { action: "login"; body: { password: string } }
  | { action: "logout"; body?: never };

async function getStatus(signal?: AbortSignal): Promise<AuthStatus> {
  const response = await fetch("/api/v1/auth/status", {
    signal,
    mode: "same-origin",
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
  });
  if (!response.ok) throw new Error("Auth status unavailable");
  const status: unknown = await response.json();
  if (
    status === null || typeof status !== "object" ||
    !("mode" in status) || !("authenticated" in status) ||
    (status.mode !== "unclaimed" && status.mode !== "password" && status.mode !== "disabled") ||
    typeof status.authenticated !== "boolean" ||
    (status.mode !== "password" && status.authenticated)
  ) {
    throw new Error("Invalid auth status");
  }
  return { mode: status.mode, authenticated: status.authenticated };
}

function sendRequest(request: AuthRequest): Promise<Response> {
  return fetch(`/api/v1/auth/${request.action}`, {
    method: "POST",
    mode: "same-origin",
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    headers: {
      "X-Beepcorn-Request": "1",
      ...(request.body ? { "Content-Type": "application/json" } : {}),
    },
    body: request.body ? JSON.stringify(request.body) : undefined,
  });
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, []);
  return (
    <section className="ui-panel auth-panel" aria-labelledby={id}>
      <header className="ui-page-header">
        <h1 id={id} tabIndex={-1} ref={heading}>{title}</h1>
      </header>
      {children}
    </section>
  );
}

type AuthFormProps = {
  pending: boolean;
  error: string | null;
  send: (request: AuthRequest, form: HTMLFormElement) => void;
};

function SetupForm({ pending, error, send }: AuthFormProps) {
  const [mode, setMode] = useState<Setup["body"]["mode"] | null>(null);
  const [confirmed, setConfirmed] = useState(false);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (pending || !mode || (mode === "disabled" && !confirmed) || !form.reportValidity()) {
      return;
    }
    const fields = new FormData(form);
    const bootstrap_secret = String(fields.get("bootstrap_secret") ?? "");
    const body = mode === "password"
      ? { bootstrap_secret, mode, password: String(fields.get("password") ?? "") }
      : { bootstrap_secret, mode };
    send({ action: "setup", body }, form);
  }

  return (
    <Panel title="Set up Beepcorn">
      <form className="auth-form" onSubmit={submit} aria-busy={pending}>
        <fieldset className="auth-fields" disabled={pending}>
          <TextField
            label="Setup secret"
            hint={<>On the server, run <code>uv run --locked python -m beepcorn.auth</code>.
              The setup secret expires after 15 minutes.</>}
            name="bootstrap_secret"
            type="password"
            autoComplete="off"
            required
            minLength={43}
            maxLength={43}
          />
          <fieldset className="auth-options">
            <legend>Sign-in mode</legend>
            <label>
              <input
                type="radio"
                name="mode"
                value="password"
                required
                checked={mode === "password"}
                onChange={() => { setMode("password"); setConfirmed(false); }}
              />
              Require a password
            </label>
            <label>
              <input
                type="radio"
                name="mode"
                value="disabled"
                required
                checked={mode === "disabled"}
                onChange={() => setMode("disabled")}
              />
              Disable sign-in
            </label>
          </fieldset>
          {mode === "password" && (
            <TextField
              label="New password"
              hint="Use 15–256 characters."
              name="password"
              type="password"
              autoComplete="new-password"
              required
              pattern=".{15,256}"
              title="Use 15–256 characters"
            />
          )}
          {mode === "disabled" && (
            <CheckboxField
              label="I understand that anyone who can reach this server can use Beepcorn."
              checked={confirmed}
              onChange={(event) => setConfirmed(event.currentTarget.checked)}
              required
            />
          )}
          <Button type="submit" disabled={!mode || (mode === "disabled" && !confirmed)}>
            {pending ? "Setting up…" : "Complete setup"}
          </Button>
        </fieldset>
        {error && <Feedback tone="error">{error}</Feedback>}
      </form>
    </Panel>
  );
}

function LoginForm({ pending, error, send }: AuthFormProps) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (pending || !form.reportValidity()) return;
    const password = String(new FormData(form).get("password") ?? "");
    send({ action: "login", body: { password } }, form);
  }

  return (
    <Panel title="Sign in to Beepcorn">
      <form className="auth-form" onSubmit={submit} aria-busy={pending}>
        <fieldset className="auth-fields" disabled={pending}>
          <TextField label="Password" name="password" type="password" autoComplete="current-password" required />
          <Button type="submit">
            {pending ? "Signing in…" : "Sign in"}
          </Button>
        </fieldset>
        {error && <Feedback tone="error">{error}</Feedback>}
      </form>
    </Panel>
  );
}

function AuthGate({
  children,
  renderLocked = (content) => content,
}: {
  children: ReactNode | ((accountControl: ReactNode) => ReactNode);
  renderLocked?: (content: ReactNode) => ReactNode;
}) {
  const secure = window.location.protocol === "https:";
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [statusFailed, setStatusFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submitting = useRef(false);

  useEffect(() => {
    if (!secure) return;
    const controller = new AbortController();
    getStatus(controller.signal).then(
      (next) => { if (!controller.signal.aborted) setStatus(next); },
      () => { if (!controller.signal.aborted) setStatusFailed(true); },
    );
    return () => controller.abort();
  }, [attempt, secure]);

  async function submit(request: AuthRequest, form?: HTMLFormElement) {
    if (!secure || submitting.current) return;
    submitting.current = true;
    setPending(true);
    setError(null);
    try {
      const response = await sendRequest(request);
      if (response.status === 204) {
        form?.reset();
        if (request.action === "logout") {
          setStatus({ mode: "password", authenticated: false });
        } else {
          const next = await getStatus();
          setStatus(next);
          if (request.action === "login" && next.mode === "password" && !next.authenticated) {
            setError("Sign-in did not establish a session. Check that cookies are enabled.");
          } else if (request.action === "setup" && next.mode === "unclaimed") {
            setError("Setup was not confirmed. Generate a new secret and try again.");
          }
        }
      } else if (request.action === "setup" && response.status === 409) {
        const next = await getStatus();
        setStatus(next);
        if (next.mode === "unclaimed") {
          setError("Setup changed. Generate a new secret and try again.");
        } else {
          form?.reset();
        }
      } else if (response.status === 429) {
        setError("Too many attempts. Wait a moment and try again.");
      } else if (request.action === "login" && response.status === 401) {
        setError("That password was not accepted.");
      } else if (request.action === "setup" && response.status === 403) {
        setError("The setup secret was not accepted. Check it and try again.");
      } else {
        setError("Beepcorn could not complete the request. Try again.");
      }
    } catch {
      setError("Beepcorn could not complete the request. Check your connection and try again.");
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }

  if (!secure) {
    return renderLocked(
      <Panel title="HTTPS is required">
        <p>Open the HTTPS address to set up Beepcorn or sign in.</p>
      </Panel>,
    );
  }
  if (statusFailed) {
    return renderLocked(
      <Panel title="Beepcorn is unavailable">
        <Feedback tone="error">Could not check whether setup or sign-in is required.</Feedback>
        <Button onClick={() => {
          setStatusFailed(false);
          setAttempt((value) => value + 1);
        }}>Try again</Button>
      </Panel>,
    );
  }
  if (!status) {
    return renderLocked(
      <Panel title="Beepcorn"><Loading label="Checking sign-in status…" /></Panel>,
    );
  }
  if (status.mode === "unclaimed") {
    return renderLocked(<SetupForm pending={pending} error={error} send={submit} />);
  }
  if (status.mode === "password" && !status.authenticated) {
    return renderLocked(<LoginForm pending={pending} error={error} send={submit} />);
  }

  const accountControl = status.mode === "password" ? (
    <div className="auth-account">
      <Button variant="secondary" onClick={() => void submit({ action: "logout" })} disabled={pending}>
        {pending ? "Signing out…" : "Sign out"}
      </Button>
      {error && <Feedback tone="error">{error}</Feedback>}
    </div>
  ) : null;
  return typeof children === "function" ? children(accountControl) : (
    <>
      {accountControl}
      {children}
    </>
  );
}

export { AuthGate, LoginForm, SetupForm };
