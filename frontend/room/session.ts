// SPDX-License-Identifier: AGPL-3.0-only

export async function roomSession(signal: AbortSignal, code?: string): Promise<string> {
  const operation = code === undefined ? "session" : "access";
  const response = await fetch(`/room/api/v1/${operation}`, {
    signal,
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    ...(code === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Beepcorn-Request": "1" },
      body: JSON.stringify({ code }),
    }),
  });
  if (!response.ok) throw new Error("Room locked");
  const session = await response.json();
  if (typeof session?.csrf !== "string" || !session.csrf) throw new Error("Invalid session");
  return session.csrf;
}
