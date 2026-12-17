import { mockApi } from "./mock";
import type { CaseDetail, CaseSummary, DecisionInput } from "./types";

// The real API by default; VITE_USE_MOCKS=true runs the UI on the built-in sample cases.
const USE_MOCKS = import.meta.env.VITE_USE_MOCKS === "true";
const BASE = "/api";

/** An error the UI can show as is: plain words, never a stack trace. */
export class FriendlyError extends Error {}

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
      signal: AbortSignal.timeout(15000),
    });
  } catch {
    throw new FriendlyError("We couldn't reach Magic. Check your connection and try again.");
  }
  if (!res.ok) {
    // The API answers {"error": "..."} in plain words (409: already decided, 422: bad input,
    // 503: busy). Other 5xx may come from a proxy, so they get our own message.
    const body = (await res.json().catch(() => null)) as { error?: unknown } | null;
    const plain = res.status < 500 || res.status === 503;
    if (plain && typeof body?.error === "string") throw new FriendlyError(body.error);
    if (res.status === 429)
      throw new FriendlyError("Too many requests at once. Wait a moment and try again.");
    if (res.status === 404) throw new FriendlyError("This case no longer exists.");
    throw new FriendlyError("Something went wrong on our side. Try again in a moment.");
  }
  return res.json() as Promise<T>;
}

export const api = {
  listCases: (): Promise<CaseSummary[]> => (USE_MOCKS ? mockApi.listCases() : http("/cases")),
  getCase: (id: number): Promise<CaseDetail> =>
    USE_MOCKS ? mockApi.getCase(id) : http(`/cases/${id}`),
  runCase: async (id: number): Promise<void> => {
    if (USE_MOCKS) {
      void mockApi.runCase(id); // runs in the background; the UI polls the case
      return;
    }
    await http(`/cases/${id}/run`, { method: "POST" });
  },
  decide: (id: number, input: DecisionInput): Promise<CaseDetail> =>
    USE_MOCKS
      ? mockApi.decide(id, input)
      : http(`/cases/${id}/decision`, {
          method: "POST",
          body: JSON.stringify(input),
          headers: { "Idempotency-Key": input.idempotencyKey },
        }),
};
