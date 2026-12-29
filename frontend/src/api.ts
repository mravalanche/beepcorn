// SPDX-License-Identifier: AGPL-3.0-only
export type Send = <T>(path: string, options?: RequestInit) => Promise<T>;

export class ApiRequestError extends Error {
  constructor(readonly status: number) {
    super("API request failed");
  }
}

export async function apiResponse(request: typeof fetch, path: string, options: RequestInit = {}) {
  const response = await request(`/api/v1/${path}`, {
    mode: "same-origin", credentials: "same-origin", cache: "no-store", redirect: "error",
    ...options,
  });
  if (!response.ok) throw new ApiRequestError(response.status);
  return response;
}

export function makeTransport(request: typeof fetch): Send {
  return async (path, options) => (await apiResponse(request, path, options)).json();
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
