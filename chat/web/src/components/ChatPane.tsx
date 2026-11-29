import { Sparkles } from "lucide-react";
import { useEffect, useRef } from "react";
import type { Conversation, Message } from "../types";
import { Composer } from "./Composer";
import { MessageView } from "./MessageView";
import { Code } from "./ui";

export const EXAMPLES: { label: string; q: string; hint: string }[] = [
  { label: "pods in demo-apps", hint: "Kubernetes tool", q: "How many pods are running in the demo-apps namespace, and what image do they use?" },
  { label: "top cities (ops-db)", hint: "SQL tool", q: "Which cities have the most customers? Query the operations database." },
  { label: "last commits (GitHub MCP)", hint: "GitHub tool", q: "Show the last 3 commits of bhavishyajain545/gcp-ai-llm-router." },
  { label: "a destructive tool → approval", hint: "CEL policy", q: "Restart the shop-web deployment in demo-apps." },
  { label: "personal data → masked", hint: "Presidio", q: "Draft a short reply to Arjun Nair (arjun.nair1@example.in, +91 94370 48024) telling him his refund is approved." },
  { label: "reasoning → 3.8 Flash", hint: "semantic router", q: "Prove that binary search is O(log n), step by step." },
];

type Props = {
  conv: Conversation | undefined; messages: Message[]; me: string; busy: boolean; llmUrl: string; mcpUrl: string;
  selectedId: string | null; onSelect: (id: string) => void;
  draft: string; onDraft: (v: string) => void; onSend: (text?: string) => void;
  models: string[]; model: string; onModel: (m: string) => void; tools: boolean; onTools: (v: boolean) => void;
};

export function ChatPane(p: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  useEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [p.messages]);
  const onScroll = () => {
    const el = scroller.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };
  return (
    <main className="flex min-h-0 min-w-0 flex-col">
      <header className="flex items-center gap-3 border-b border-line bg-side px-4 py-2.5">
        <div className="min-w-0 flex-1 truncate text-[14px] font-semibold">{p.conv?.title ?? "ops-chat"}</div>
        <div className="hidden items-center gap-2 text-[12px] text-mut xl:flex">door <Code>{p.llmUrl}</Code> · tools <Code>{p.mcpUrl}</Code></div>
      </header>
      <div ref={scroller} onScroll={onScroll} className="flex-1 overflow-y-auto py-5" id="msgs">
        {p.messages.length === 0 ? (
          <Empty onPick={(q) => p.onSend(q)} busy={p.busy} />
        ) : (
          <div className="wrapm mx-auto flex max-w-[860px] flex-col gap-4 px-5">
            {p.messages.map((m) => <MessageView key={m.id} m={m} me={p.me} selected={m.id === p.selectedId} onSelect={() => m.role === "assistant" && p.onSelect(m.id)} />)}
          </div>
        )}
      </div>
      <Composer value={p.draft} onChange={p.onDraft} onSend={() => p.onSend()} busy={p.busy} models={p.models} model={p.model} onModel={p.onModel} tools={p.tools} onTools={p.onTools} me={p.me} />
    </main>
  );
}

function Empty({ onPick, busy }: { onPick: (q: string) => void; busy: boolean }) {
  return (
    <div className="empty rise mx-auto mt-10 max-w-[860px] px-5">
      <div className="mb-2 inline-flex items-center gap-2 rounded-full border border-line bg-card px-3 py-1 text-[12px] text-mut"><Sparkles className="h-3.5 w-3.5 text-vio" /> model <b className="text-fg">auto</b> · guarded · tools under your identity</div>
      <h2 className="m-0 text-[24px] font-semibold tracking-tight">What do you want to know about the platform?</h2>
      <p className="mt-1.5 text-mut">The model gets your MCP tools and calls them as you. Every turn shows its guard verdicts, the routing decision, tokens and cost.</p>
      <div className="ex mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
        {EXAMPLES.map((e) => (
          <button key={e.label} disabled={busy} onClick={() => onPick(e.q)}
            className="group rounded-xl border border-line bg-card px-3.5 py-3 text-left hover:border-acc/60 hover:bg-user/40 disabled:opacity-50">
            <div className="flex items-center justify-between gap-2"><span className="text-[13.5px] font-medium text-soft group-hover:text-fg">{e.label}</span><span className="text-[11px] text-mut">{e.hint}</span></div>
            <div className="mt-1 line-clamp-2 text-[12.5px] text-mut">{e.q}</div>
          </button>
        ))}
      </div>
    </div>
  );
}
