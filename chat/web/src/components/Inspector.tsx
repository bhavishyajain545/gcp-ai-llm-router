import clsx from "clsx";
import { Activity, Boxes, Check, Cpu, Plug, Plus, RefreshCw, Trash2, X } from "lucide-react";
import { useState } from "react";
import { addServer, deleteServer, toggleServer } from "../api";
import type { Meta, Server, ToolsInfo } from "../types";
import { GuardLine } from "./Steps";
import { Badge, Code, Spinner, Switch, fmtMs, fmtUsd } from "./ui";

export type Tab = "connections" | "models" | "turn";

type Props = {
  tab: Tab; onTab: (t: Tab) => void;
  servers: Server[]; tools: ToolsInfo[]; toolsLoading: boolean; onServersChanged: () => void;
  models: string[]; door: string; mcpUrl: string;
  meta: Meta | null;
};

export function Inspector(p: Props) {
  const tabs: { id: Tab; label: string; icon: React.ReactNode }[] = [
    { id: "connections", label: "Connections", icon: <Plug className="h-3.5 w-3.5" /> },
    { id: "models", label: "Models", icon: <Cpu className="h-3.5 w-3.5" /> },
    { id: "turn", label: "Under the hood", icon: <Activity className="h-3.5 w-3.5" /> },
  ];
  return (
    <section className="flex min-h-0 flex-col border-l border-line bg-side text-[13px]">
      <div className="flex gap-1 border-b border-line px-2 pt-2">
        {tabs.map((t) => (
          <button key={t.id} onClick={() => p.onTab(t.id)}
            className={clsx("inline-flex items-center gap-1.5 rounded-t-lg border-b-2 px-2.5 py-2 text-[12.5px] font-medium", p.tab === t.id ? "border-acc text-fg" : "border-transparent text-mut hover:text-fg")}>
            {t.icon}{t.label}
          </button>
        ))}
      </div>
      <div className="flex-1 overflow-y-auto px-3.5 py-3">
        {p.tab === "connections" && <Connections {...p} />}
        {p.tab === "models" && <Models models={p.models} door={p.door} />}
        {p.tab === "turn" && <Turn meta={p.meta} />}
      </div>
    </section>
  );
}

function H({ children }: { children: React.ReactNode }) {
  return <h3 className="mt-3 mb-1.5 text-[11px] font-medium uppercase tracking-wider text-mut first:mt-0">{children}</h3>;
}

function Connections({ servers, tools, toolsLoading, onServersChanged, mcpUrl }: Props) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ name: "", url: "", token: "" });
  const [state, setState] = useState<{ busy?: boolean; msg?: string; ok?: boolean }>({});
  const [pending, setPending] = useState<number | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setState({ busy: true });
    try {
      const r = await addServer(form);
      setState({ ok: true, msg: `registered · ${r.tools} tools` });
      setForm({ name: "", url: "", token: "" });
      onServersChanged();
    } catch (err) {
      setState({ ok: false, msg: (err as Error).message });
    }
  }
  async function act(id: number, fn: () => Promise<unknown>) {
    setPending(id);
    try { await fn(); onServersChanged(); } finally { setPending(null); }
  }

  return (
    <>
      <div className="flex items-center justify-between">
        <H>MCP servers · registered for you</H>
        <button className="rounded p-1 text-mut hover:text-fg" title="refresh tools" onClick={onServersChanged}><RefreshCw className={clsx("h-3.5 w-3.5", toolsLoading && "animate-spin")} /></button>
      </div>
      <div className="flex flex-col gap-2">
        {servers.map((s) => {
          const t = tools.find((x) => x.id === s.id);
          return (
            <div key={s.id} className={clsx("srv rounded-xl border border-line bg-card p-2.5", !s.enabled && "opacity-60")}>
              <div className="flex items-center gap-2">
                <Boxes className="h-4 w-4 shrink-0 text-acc" />
                <b className="min-w-0 flex-1 truncate font-semibold">{s.name}</b>
                {s.builtin ? <Badge tone="acc">built-in</Badge> : pending === s.id ? <Spinner /> : (
                  <>
                    <Switch size="sm" on={s.enabled} onChange={() => act(s.id, () => toggleServer(s.id))} label="enabled" />
                    <button className="rounded p-1 text-mut hover:text-bad" title="remove" onClick={() => act(s.id, () => deleteServer(s.id))}><Trash2 className="h-3.5 w-3.5" /></button>
                  </>
                )}
              </div>
              <div className="mt-1 font-mono text-[11.5px] break-all text-mut">{s.url}</div>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-mut">
                {toolsLoading && !t ? <span className="shimmer inline-block h-3 w-28 rounded" /> : t?.error ? <Badge tone="bad">{t.error}</Badge> : (
                  <>
                    <Badge tone={t?.count ? "ok" : "mut"}>{t?.count ?? 0} tools</Badge>
                    {Object.entries(t?.groups ?? {}).map(([g, l]) => <Badge key={g} title={l.join("\n")}><b className="font-medium text-soft">{g}</b> {l.length}</Badge>)}
                  </>
                )}
              </div>
              {s.note && <div className="mt-1 text-[12px] text-mut">auth: {s.note}</div>}
              {!s.builtin && <div className="mt-1 text-[12px] text-mut">auth: {s.has_token ? "bearer token stored" : "none"}</div>}
            </div>
          );
        })}
      </div>

      <button className="mt-3 inline-flex items-center gap-1.5 text-[12.5px] text-mut hover:text-fg" onClick={() => setOpen(!open)}>
        <Plus className={clsx("h-3.5 w-3.5 transition-transform", open && "rotate-45")} /> register another MCP server
      </button>
      {open && (
        <form onSubmit={submit} className="add rise mt-2 flex flex-col gap-1.5 rounded-xl border border-line bg-card p-2.5">
          <input required placeholder="name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className={inp} />
          <input required placeholder="https://host/mcp  (Streamable HTTP)" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} className={inp} />
          <input placeholder="bearer token (optional)" type="password" value={form.token} onChange={(e) => setForm({ ...form, token: e.target.value })} className={inp} />
          <button type="submit" disabled={state.busy} className="mt-0.5 inline-flex items-center justify-center gap-2 rounded-lg bg-acc px-3 py-1.5 font-semibold text-white hover:brightness-110 disabled:opacity-50">
            {state.busy ? <Spinner className="border-white/40 border-t-white" /> : <Plug className="h-3.5 w-3.5" />} Probe & register
          </button>
          {state.msg && <div className={clsx("flex items-start gap-1.5 text-[12px]", state.ok ? "text-ok" : "text-bad")}>{state.ok ? <Check className="h-3.5 w-3.5 shrink-0" /> : <X className="h-3.5 w-3.5 shrink-0" />}{state.msg}</div>}
          <div className="text-[11.5px] text-mut">The server is probed (initialize + tools/list) before it is saved. Its tools join the model's toolset as <Code>s&lt;id&gt;__name</Code>.</div>
        </form>
      )}
      <H>How tools reach you</H>
      <div className="text-[12.5px] text-mut">The built-in gateway at <Code>{mcpUrl}</Code> gets <b className="text-fg">your</b> Keycloak token: CEL policy decides per role, destructive tools need an approval, every call is audited.</div>
    </>
  );
}
const inp = "w-full rounded-lg border border-line bg-bg px-2.5 py-1.5 text-[12.5px] text-fg outline-none placeholder:text-mut focus:border-acc/60";

const TIERS: Record<string, string> = {
  auto: "the semantic router picks the tier per prompt",
  "gemini-3.5-flash-lite": "small talk · cheapest",
  "gemini-3.5-flash": "default · general work",
  "gemini-3.8-flash": "code · maths · reasoning",
};

function Models({ models, door }: { models: string[]; door: string }) {
  return (
    <>
      <H>Models · from the door's /v1/models</H>
      <div className="flex flex-col gap-1.5">
        {models.map((m) => (
          <div key={m} className="flex items-center gap-2 rounded-xl border border-line bg-card px-2.5 py-2">
            <Cpu className={clsx("h-4 w-4 shrink-0", m === "auto" ? "text-vio" : "text-acc")} />
            <div className="min-w-0 flex-1">
              <Code>{m}</Code>
              <div className="mt-0.5 text-[12px] text-mut">{TIERS[m] ?? "pinned tier"}</div>
            </div>
          </div>
        ))}
      </div>
      <H>Door</H>
      <div className="text-[12.5px] text-mut">OpenAI-compatible at <Code>{door}</Code>. Every call: JWT → Presidio → NeMo → token budget (50k / user / hour) → router or pinned tier → Vertex AI egress under Workload Identity. Pinned tiers skip the router and go straight to the egress.</div>
    </>
  );
}

function Stat({ label, value, sub }: { label: string; value: React.ReactNode; sub?: string }) {
  return (
    <div className="rounded-xl border border-line bg-card px-2.5 py-2">
      <div className="text-[11px] uppercase tracking-wider text-mut">{label}</div>
      <div className="text-[15px] font-semibold">{value}</div>
      {sub && <div className="text-[11.5px] text-mut">{sub}</div>}
    </div>
  );
}

function Turn({ meta }: { meta: Meta | null }) {
  if (!meta) return <div className="py-8 text-center text-mut">Send a message, or click an answer, to see what happened under the hood.</div>;
  const llm = meta.ms?.llm ?? 0, total = meta.ms?.total ?? 0, gp = meta.ms?.guard_preview ?? 0;
  const toolMs = (meta.tools ?? []).reduce((a, t) => a + (t.ms ?? 0), 0);
  const seg = (v: number) => `${total ? Math.max(2, Math.round((v / total) * 100)) : 0}%`;
  return (
    <>
      <H>Guards · preview of what the door enforced</H>
      <div className="rounded-xl border border-line bg-card px-2.5 py-2"><GuardLine guard={meta.guard ?? {}} /></div>
      {meta.guard?.presidio?.masked_user_message && meta.guard.presidio.decision === "mask" && (
        <div className="mt-1.5 rounded-xl border border-warn/40 bg-warn/10 px-2.5 py-2 text-[12px]"><div className="mb-0.5 text-warn">what the model saw</div>{meta.guard.presidio.masked_user_message}</div>
      )}
      {meta.premasked && Object.keys(meta.premasked).length > 0 && (
        <div className="mt-1.5 rounded-xl border border-line bg-card px-2.5 py-2 text-[12px] text-mut">
          the app masked the conversation before every model round ({Object.entries(meta.premasked).map(([k, v]) => `${k}×${v}`).join(", ")}), so tool rounds stay clean too
        </div>
      )}
      <H>Routing</H>
      <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-line bg-card px-2.5 py-2">
        asked <Code>{meta.model}</Code> → answered by <Code>{meta.answered_by || "—"}</Code>{meta.decision && <Badge tone="vio">{meta.decision}</Badge>}
      </div>
      <H>Cost & latency</H>
      <div className="grid grid-cols-2 gap-1.5">
        <Stat label="tokens" value={`${meta.usage?.prompt_tokens ?? 0} / ${meta.usage?.completion_tokens ?? 0}`} sub="in / out" />
        <Stat label="cost" value={fmtUsd(meta.cost)} sub="list price" />
        <Stat label="total" value={fmtMs(total)} sub={`model ${fmtMs(llm)}`} />
        <Stat label="tool calls" value={meta.tools?.length ?? 0} sub={toolMs ? `${fmtMs(toolMs)} in tools` : "none"} />
      </div>
      {total > 0 && (
        <div className="mt-2">
          <div className="flex h-2 overflow-hidden rounded-full bg-line">
            <span className="bg-ok" style={{ width: seg(gp) }} title={`guard preview ${gp} ms`} />
            <span className="bg-vio" style={{ width: seg(llm) }} title={`model ${llm} ms`} />
            <span className="bg-acc" style={{ width: seg(toolMs) }} title={`tools ${toolMs} ms`} />
          </div>
          <div className="mt-1 flex gap-3 text-[11px] text-mut"><span><i className="inline-block h-2 w-2 rounded-full bg-ok" /> guards {fmtMs(gp)}</span><span><i className="inline-block h-2 w-2 rounded-full bg-vio" /> model {fmtMs(llm)}</span><span><i className="inline-block h-2 w-2 rounded-full bg-acc" /> tools {fmtMs(toolMs)}</span></div>
        </div>
      )}
      {(meta.tools ?? []).length > 0 && (
        <>
          <H>Tool trail</H>
          <div className="flex flex-col gap-1.5">
            {meta.tools.map((t, i) => (
              <div key={i} className="rounded-xl border border-line bg-card px-2.5 py-2">
                <div className="flex items-center gap-2 font-mono text-[12px]"><span className="min-w-0 flex-1 truncate text-soft">{t.name}</span><span className="text-mut">{t.ms} ms</span></div>
                <div className="mt-0.5 truncate font-mono text-[11px] text-mut">{JSON.stringify(t.args)}</div>
              </div>
            ))}
          </div>
        </>
      )}
      {meta.error && <><H>Error</H><div className="rounded-xl border border-bad/40 bg-bad/10 px-2.5 py-2 text-[12.5px] text-bad">{meta.error}</div></>}
    </>
  );
}
