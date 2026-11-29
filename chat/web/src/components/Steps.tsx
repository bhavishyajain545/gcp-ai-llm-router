import clsx from "clsx";
import { AlertTriangle, ChevronRight, Plug, Route, ShieldCheck, Wrench } from "lucide-react";
import type { Guard, Step } from "../types";
import { Badge, Spinner, toneOf } from "./ui";

export function GuardLine({ guard }: { guard: Guard }) {
  const p = guard.presidio ?? {}, n = guard.nemo ?? {};
  const pii = Object.entries(p.pii ?? {});
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <span className="text-mut">Presidio</span><Badge tone={toneOf(p.decision)}>{p.decision ?? "?"}</Badge>
      {pii.length > 0 && <span className="text-mut">masked {pii.map(([k, v]) => `${k}×${v}`).join(", ")}</span>}
      <span className="mx-0.5 text-line">·</span>
      <span className="text-mut">NeMo</span><Badge tone={toneOf(n.decision)}>{n.decision ?? "?"}</Badge>
      {n.reason && n.decision !== "pass" && <span className="text-mut">{n.reason}</span>}
    </span>
  );
}

export function ToolCard({ step }: { step: Extract<Step, { kind: "tool" }> }) {
  const pending = step.result === undefined;
  return (
    <details className="tool group my-1 rounded-lg border border-line bg-side open:bg-card" open={!pending && (step.result?.length ?? 0) < 400}>
      <summary className="flex cursor-pointer items-center gap-2 px-2.5 py-1.5 font-mono text-[12.5px] text-soft marker:content-none">
        <ChevronRight className="h-3.5 w-3.5 shrink-0 text-mut transition-transform group-open:rotate-90" />
        <Wrench className="h-3.5 w-3.5 shrink-0 text-acc" />
        <span className="min-w-0 flex-1 truncate"><b className="font-semibold">{step.name}</b>({JSON.stringify(step.args)})</span>
        {pending ? <Spinner /> : <span className="shrink-0 text-mut">{step.ms} ms</span>}
      </summary>
      <pre className="m-0 max-h-[240px] overflow-auto border-t border-line px-2.5 py-2 text-[12px] whitespace-pre-wrap text-soft">{pending ? "running…" : step.result}</pre>
    </details>
  );
}

export function Steps({ steps }: { steps: Step[] }) {
  if (!steps.length) return null;
  return (
    <div className="steps mb-2 flex flex-col gap-1.5 text-[12.5px]">
      {steps.map((s, i) => {
        switch (s.kind) {
          case "guard":
            return <Line key={i} icon={<ShieldCheck className="h-3.5 w-3.5" />} tone={s.guard.nemo?.decision === "reject" ? "bad" : s.guard.presidio?.decision === "mask" ? "warn" : "ok"}><GuardLine guard={s.guard} /></Line>;
          case "tools":
            return <Line key={i} icon={<Plug className="h-3.5 w-3.5" />} tone={s.error ? "bad" : "acc"}><span className="text-mut"><b className="font-semibold text-fg">{s.server}</b>: {s.count} tools{s.error ? ` · ${s.error}` : ""}</span></Line>;
          case "status":
            return <Line key={i} icon={<Spinner />} tone="mut"><span className="text-mut">{s.text}</span></Line>;
          case "routing":
            return <Line key={i} icon={<Route className="h-3.5 w-3.5" />} tone="vio"><span className="text-mut">routed to <b className="font-semibold text-fg">{s.answered_by}</b>{s.decision && <> · decision <Badge tone="vio">{s.decision}</Badge></>} · {s.tokens} tokens</span></Line>;
          case "tool":
            return <ToolCard key={i} step={s} />;
          case "error":
            return <Line key={i} icon={<AlertTriangle className="h-3.5 w-3.5" />} tone="bad"><span className="text-bad">{s.status ? `${s.status}: ` : ""}{s.message}</span></Line>;
        }
      })}
    </div>
  );
}

function Line({ icon, tone, children }: { icon: React.ReactNode; tone: "ok" | "warn" | "bad" | "vio" | "acc" | "mut"; children: React.ReactNode }) {
  const c = { ok: "text-ok", warn: "text-warn", bad: "text-bad", vio: "text-vio", acc: "text-acc", mut: "text-mut" }[tone];
  return (
    <div className="step rise flex items-start gap-2">
      <span className={clsx("mt-0.5 grid w-4 shrink-0 place-items-center", c)}>{icon}</span>
      <span className="min-w-0 flex-1">{children}</span>
    </div>
  );
}
