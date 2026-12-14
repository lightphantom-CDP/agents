export interface Persona {
  id: string;
  label: string;
  user: string;
  role: string;
}

export const PERSONAS: Persona[] = [
  { id: "rina", label: "Analyst: Rina", user: "analyst.rina", role: "analyst" },
  { id: "budi", label: "Analyst: Budi", user: "analyst.budi", role: "analyst" },
  { id: "dewi", label: "KYC officer: Dewi", user: "kyc.dewi", role: "kyc_officer" },
  { id: "hendra", label: "Deal lead: Hendra", user: "deal.hendra", role: "deal_lead" },
  { id: "maya", label: "Security officer: Maya", user: "sec.maya", role: "security_officer" },
  { id: "arif", label: "Security officer: Arif", user: "sec.arif", role: "security_officer" },
  { id: "aurora", label: "Seller: Aurora Precision", user: "seller.aurora", role: "seller" },
  { id: "citra", label: "Seller: Citra Nusantara", user: "seller.citra", role: "seller" },
];

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(persona: Persona, path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-LII-User", persona.user);
  headers.set("X-LII-Role", persona.role);
  if (init.body !== undefined && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`/api${path}`, { ...init, headers });
  if (!res.ok) {
    let message = res.statusText;
    try {
      const body = await res.json();
      message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* response had no JSON body */
    }
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as T;
}

export function post<T>(persona: Persona, path: string, body?: unknown): Promise<T> {
  return api<T>(persona, path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
}

export function short(value: string | null | undefined, length = 12): string {
  if (!value) return "-";
  return value.length > length ? `${value.slice(0, length)}...` : value;
}

export function fmt(value: unknown): string {
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(2);
  if (value === null || value === undefined || value === "") return "-";
  return String(value);
}
