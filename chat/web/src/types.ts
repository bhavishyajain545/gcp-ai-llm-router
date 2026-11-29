export type User = { sub: string; name: string; email: string; roles: string[] };
export type Session = { user: User | null; llm_url: string; mcp_url: string };
export type Conversation = { id: string; title: string; model: string; updated_at: string };
export type Server = { id: number; name: string; url: string; enabled: boolean; has_token: boolean; builtin: boolean; note?: string; created_at?: string };
export type ToolsInfo = { server: string; id: number; count: number; groups?: Record<string, string[]>; error?: string };

export type GuardVerdict = { guard?: string; decision?: string; pii?: Record<string, number>; reason?: string; ms?: number; masked_user_message?: string };
export type Guard = { presidio?: GuardVerdict; nemo?: GuardVerdict };
export type Usage = { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number };
export type ToolTrail = { name: string; args: Record<string, unknown>; result?: string; ms?: number };
export type Meta = {
  model: string; answered_by: string; decision: string; guard: Guard; tools: ToolTrail[]; usage: Usage; cost: number;
  ms: { total?: number; llm?: number; guard_preview?: number }; error: string; premasked?: Record<string, number>;
};

export type Step =
  | { kind: "guard"; guard: Guard }
  | { kind: "tools"; server: string; count: number; error?: string }
  | { kind: "status"; text: string }
  | { kind: "routing"; answered_by: string; decision: string; tokens: number }
  | { kind: "tool"; name: string; args: Record<string, unknown>; result?: string; ms?: number }
  | { kind: "error"; status: number; message: string };

export type Message = { id: string; role: "user" | "assistant"; content: string; meta?: Meta; steps: Step[]; live: boolean; created_at?: string };

export type ChatEvent =
  | { type: "guard"; presidio: GuardVerdict; nemo: GuardVerdict }
  | { type: "tools"; server: string; count: number; error?: string }
  | { type: "status"; text: string }
  | { type: "routing"; answered_by: string; decision: string; usage: Usage }
  | { type: "tool_call"; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; name: string; ms: number; result: string }
  | { type: "error"; status: number; message: string }
  | { type: "answer"; content: string; meta: Meta };
