import type { AskResponse, Health } from "./types";

async function readError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    const message = body?.error?.message ?? body?.detail;
    if (typeof message === "string") {
      return message;
    }
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
      return String(body.detail[0].msg);
    }
  } catch {
    // Fall through to the status text.
  }
  return response.statusText || `Request failed (${response.status})`;
}

export async function ask(query: string, limit = 3): Promise<AskResponse> {
  const response = await fetch("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, language: "en", limit }),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return (await response.json()) as AskResponse;
}

export async function health(): Promise<Health> {
  const response = await fetch("/api/health");
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return (await response.json()) as Health;
}
