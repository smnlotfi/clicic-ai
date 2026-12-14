export function getCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
  return match ? decodeURIComponent(match[1]) : null;
}

export class ApiError extends Error {
  status: number;
  retryAfter?: string | null;
  constructor(status: number, message: string, retryAfter?: string | null) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

let refreshPromise: Promise<boolean> | null = null;

async function refreshSession(): Promise<boolean> {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    try {
      const headers: Record<string, string> = {};
      const csrf = getCookie("csrf_token");
      if (csrf) headers["X-CSRF-Token"] = csrf;
      const res = await fetch("/api/auth/refresh", {
        method: "POST",
        headers,
        credentials: "include",
      });
      return res.ok;
    } catch {
      return false;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  _retried = false,
): Promise<T> {
  const method = (init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers || {});
  if (!headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }
  if (["POST", "PATCH", "PUT", "DELETE"].includes(method)) {
    const csrf = getCookie("csrf_token");
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }

  const res = await fetch(`/api${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  if (
    res.status === 401 &&
    !_retried &&
    !path.startsWith("/auth/refresh") &&
    !path.startsWith("/auth/login") &&
    !path.startsWith("/auth/register")
  ) {
    const refreshed = await refreshSession();
    if (refreshed) {
      return apiFetch<T>(path, init, true);
    }
  }

  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data?.error?.message || data?.detail || msg;
    } catch {
      // ignore
    }
    throw new ApiError(res.status, msg, res.headers.get("Retry-After"));
  }

  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export interface UserResponse {
  user_id: string;
  role: "patient" | "doctor" | "admin" | string;
  full_name: string;
  patient_id?: string | null;
  doctor_id?: string | null;
}

export interface DoctorOut {
  id: string;
  full_name: string;
  specialty: string;
  slot_minutes: number;
  bio?: string | null;
}

export interface SlotOut {
  start_time: string;
  end_time: string;
}

export interface AppointmentOut {
  id: string;
  doctor_id: string;
  doctor_name?: string | null;
  patient_id: string;
  patient_name?: string | null;
  start_time: string;
  end_time: string;
  status: string;
  reason?: string | null;
  created_via: string;
}

export interface TimeBlockOut {
  id: string;
  doctor_id: string;
  start_time: string;
  end_time: string;
  reason?: string | null;
}

export interface WorkingHourItem {
  weekday: number;
  start_time: string;
  end_time: string;
}

export interface WorkingHourOut extends WorkingHourItem {
  id: string;
}

export interface SummaryOut {
  appointment_id: string;
  summary_text: string;
  model: string;
  created_at: string;
}

export interface AgentMetricsOut {
  total_runs: number;
  avg_latency_ms: number;
  error_rate: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_cost_usd: number;
  fallback_calls: number;
  today_cost_usd: number;
  daily_cost_cap_usd_global: number;
  daily_cost_cap_usd_per_user: number;
}

export interface ChannelStatusOut {
  channel: string;
  label: string;
  active: boolean;
  status: string;
  linked_identities: number;
  webhook_path: string;
}

export interface AdminConfigOut {
  runtime: {
    app_name: string;
    environment: string;
    clinic_timezone: string;
    emergency_number: string;
    cancellation_min_hours: number;
    max_booking_days_ahead: number;
    message_retention_days: number;
    reminder_interval_seconds: number;
    llm_model_agent: string;
    llm_model_guard: string;
    llm_model_summary: string;
    llm_model_agent_fallback: string;
    llm_timeout_seconds: number;
    llm_base_url_configured: boolean;
    daily_cost_cap_usd_per_user: number;
    daily_cost_cap_usd_global: number;
  };
  clinic_info: Record<string, string>;
}

export interface ChatFinalEvent {
  conversation_id: string;
  run_id: string;
  status: string;
  reply: string;
  emergency: boolean;
}

export async function streamChatMessage(
  body: { conversation_id?: string | null; text: string },
  onProgress: (stage: string) => void,
  onDelta?: (text: string) => void,
  _retried = false,
): Promise<ChatFinalEvent> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const csrf = getCookie("csrf_token");
  if (csrf) headers["X-CSRF-Token"] = csrf;

  const res = await fetch("/api/chat/messages/stream", {
    method: "POST",
    headers,
    credentials: "include",
    body: JSON.stringify(body),
  });

  if (res.status === 401 && !_retried) {
    const refreshed = await refreshSession();
    if (refreshed) {
      return streamChatMessage(body, onProgress, onDelta, true);
    }
  }

  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = err?.error?.message || err?.detail || msg;
    } catch {
      // ignore
    }
    throw new ApiError(res.status, msg, res.headers.get("Retry-After"));
  }

  const reader = res.body?.getReader();
  if (!reader) throw new Error("Streaming unsupported");

  const decoder = new TextDecoder();
  let buffer = "";
  let finalEvent: ChatFinalEvent | null = null;

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() || "";
    for (const chunk of chunks) {
      const lines = chunk.split("\n");
      let evName = "message";
      let dataLine = "";
      for (const l of lines) {
        if (l.startsWith("event:")) evName = l.slice(6).trim();
        if (l.startsWith("data:")) dataLine = l.slice(5).trim();
      }
      if (!dataLine) continue;
      const parsed = JSON.parse(dataLine);
      if (evName === "progress") onProgress(parsed.stage);
      if (evName === "delta" && onDelta && typeof parsed.text === "string") {
        onDelta(parsed.text);
      }
      if (evName === "final") finalEvent = parsed as ChatFinalEvent;
    }
  }

  if (!finalEvent) throw new Error("No final event received");
  return finalEvent;
}
