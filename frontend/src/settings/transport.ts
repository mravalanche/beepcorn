// SPDX-License-Identifier: AGPL-3.0-only
export type Send = <T>(path: string, options?: RequestInit) => Promise<T>;

export class SettingsRequestError extends Error {
  constructor(readonly status: number) {
    super("Settings request failed");
  }
}

export function makeTransport(request: typeof fetch): Send {
  return async (path, options = {}) => {
    const response = await request(`/api/v1/${path}`, {
      mode: "same-origin", credentials: "same-origin", cache: "no-store", redirect: "error",
      ...options,
    });
    if (!response.ok) throw new SettingsRequestError(response.status);
    return response.json();
  };
}

export function write(method: string, body?: object): RequestInit {
  return {
    method,
    headers: {
      "X-Beepcorn-Request": "1",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  };
}
