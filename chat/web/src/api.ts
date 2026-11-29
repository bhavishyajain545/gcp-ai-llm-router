import type { ChatEvent, Conversation, Message, Meta, Server, Session, Step, ToolsInfo } from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, text: string) {
    super(text || `HTTP ${status}`);
    this.status = status;
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { "content-type": "application/json" }, ...init });
  if (!r.ok) {
    let text = await r.text();
    try { text = JSON.parse(text).detail ?? text; } catch { /* plain text */ }
    throw new ApiError(r.status, String(text).slice(0, 300));
  }
  return r.json() as Promise<T>;
}

export const getSession = () => api<Session>("/api/session");
export const getModels = () => api<{ models: string[]; door: string }>("/api/models");
export const getServers = () => api<Server[]>("/api/servers");
export const getTools = () => api<ToolsInfo[]>("/api/tools");
export const addServer = (b: { name: string; url: string; token: string }) => api<{ id: number; tools: number }>("/api/servers", { method: "POST", body: JSON.stringify(b) });
export const toggleServer = (id: number) => api<{ enabled: boolean }>(`/api/servers/${id}/toggle`, { method: "POST" });
export const deleteServer = (id: number) => api<{ ok: true }>(`/api/servers/${id}`, { method: "DELETE" });
export const getConversations = () => api<Conversation[]>("/api/conversations");
export const newConversation = () => api<{ id: string }>("/api/conversations", { method: "POST" });
export const deleteConversation = (id: string) => api<{ ok: true }>(`/api/conversations/${id}`, { method: "DELETE" });

type Row = { id: number; role: "user" | "assistant"; content: string; meta?: Meta | null; created_at: string };

/** Persisted messages: rebuild the step timeline from the stored meta so history reads like a live turn. */
export async function getMessages(cid: string): Promise<Message[]> {
  const rows = await api<Row[]>(`/api/conversations/${cid}/messages`);
  return rows.map((r) => ({
    id: String(r.id), role: r.role, content: r.content || "", meta: r.meta ?? undefined, live: false, created_at: r.created_at,
    steps: r.role === "assistant" && r.meta ? stepsFromMeta(r.meta) : [],
  }));
}

export function stepsFromMeta(meta: Meta): Step[] {
  const s: Step[] = [];
  if (meta.guard?.presidio || meta.guard?.nemo) s.push({ kind: "guard", guard: meta.guard });
  if (meta.answered_by) s.push({ kind: "routing", answered_by: meta.answered_by, decision: meta.decision, tokens: meta.usage?.total_tokens ?? 0 });
  for (const t of meta.tools ?? []) s.push({ kind: "tool", name: t.name, args: t.args, result: t.result, ms: t.ms });
  if (meta.error) s.push({ kind: "error", status: Number(meta.error.split(":")[0]) || 0, message: meta.error });
  return s;
}

/** POST /api/chat answers with server-sent step events; yield them one by one. */
export async function* chatStream(body: { conversation_id: string; message: string; model: string; tools: boolean }): AsyncGenerator<ChatEvent> {
  const r = await fetch("/api/chat", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok || !r.body) throw new ApiError(r.status, (await r.text()).slice(0, 300));
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i).trim();
      buf = buf.slice(i + 2);
      if (!chunk.startsWith("data:")) continue;
      try { yield JSON.parse(chunk.slice(5)) as ChatEvent; } catch { /* keep streaming */ }
    }
  }
}

/** Fold one event into the live assistant message. */
export function applyEvent(m: Message, ev: ChatEvent): Message {
  const steps = m.steps.filter((s) => s.kind !== "status"); // a status line is always transient
  switch (ev.type) {
    case "guard": return { ...m, steps: [...steps, { kind: "guard", guard: { presidio: ev.presidio, nemo: ev.nemo } }] };
    case "tools": return { ...m, steps: [...steps, { kind: "tools", server: ev.server, count: ev.count, error: ev.error }] };
    case "status": return { ...m, steps: [...steps, { kind: "status", text: ev.text }] };
    case "routing": return { ...m, steps: [...steps, { kind: "routing", answered_by: ev.answered_by, decision: ev.decision, tokens: ev.usage?.total_tokens ?? 0 }] };
    case "tool_call": return { ...m, steps: [...steps, { kind: "tool", name: ev.name, args: ev.args }] };
    case "tool_result": {
      const idx = [...steps].reverse().findIndex((s) => s.kind === "tool" && s.name === ev.name && s.result === undefined);
      if (idx < 0) return { ...m, steps };
      const at = steps.length - 1 - idx;
      const t = steps[at] as Extract<Step, { kind: "tool" }>;
      return { ...m, steps: steps.map((s, i) => (i === at ? { ...t, result: ev.result, ms: ev.ms } : s)) };
    }
    case "error": return { ...m, steps: [...steps, { kind: "error", status: ev.status, message: ev.message }] };
    case "answer": return { ...m, steps, content: ev.content, meta: ev.meta, live: false };
  }
}
