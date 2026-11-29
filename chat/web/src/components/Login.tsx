import { ArrowRight, KeyRound, Route, ShieldCheck, Wrench } from "lucide-react";
import { Code } from "./ui";

export function Login({ llmUrl, mcpUrl }: { llmUrl: string; mcpUrl: string }) {
  return (
    <div className="grid h-full place-items-center bg-bg p-6">
      <div className="rise w-full max-w-[560px] rounded-2xl border border-line bg-card p-8 shadow-xl shadow-black/10">
        <div className="mb-5 flex items-center gap-3">
          <span className="pulse inline-block h-3 w-3 rounded-full bg-ok" />
          <h1 className="m-0 text-2xl font-semibold tracking-tight">ops-chat</h1>
          <span className="ml-auto text-xs text-mut">AI platform · project 2</span>
        </div>
        <p className="m-0 text-[15px] text-soft">One sign-in opens two doors. Your Keycloak token goes with every call, so the gateway knows who asked, which tier answered, and what the tools were allowed to do.</p>
        <ul className="my-5 grid gap-3 p-0 text-[13.5px]">
          <li className="flex items-start gap-3"><Route className="mt-0.5 h-4 w-4 shrink-0 text-vio" /><span><b>LLM door</b> at <Code>{llmUrl}</Code> — model <b>auto</b> is routed to a Gemini tier per prompt.</span></li>
          <li className="flex items-start gap-3"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-ok" /><span><b>Guards</b> — Presidio masks personal data, NeMo Guardrails judges intent, on the way in and out.</span></li>
          <li className="flex items-start gap-3"><Wrench className="mt-0.5 h-4 w-4 shrink-0 text-acc" /><span><b>Tools</b> through the MCP gateway at <Code>{mcpUrl}</Code>, under your role; more servers can be registered.</span></li>
        </ul>
        <a href="/login" className="inline-flex items-center gap-2 rounded-xl bg-acc px-5 py-2.5 font-semibold text-white no-underline hover:brightness-110">
          <KeyRound className="h-4 w-4" /> Sign in with Keycloak <ArrowRight className="h-4 w-4" />
        </a>
        <p className="mt-4 mb-0 text-xs text-mut">Demo users: <b>alice</b> (mcp-admin) · <b>bob</b> (mcp-user). Conversations are kept in Postgres.</p>
      </div>
    </div>
  );
}
