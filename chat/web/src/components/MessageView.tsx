import clsx from "clsx";
import { Bot } from "lucide-react";
import type { Message } from "../types";
import { Markdown } from "./Markdown";
import { Steps } from "./Steps";
import { fmtMs, fmtUsd } from "./ui";

export function MessageView({ m, me, selected, onSelect }: { m: Message; me: string; selected: boolean; onSelect: () => void }) {
  if (m.role === "user") {
    return (
      <div className="m user rise flex gap-3">
        <span className="grid h-[30px] w-[30px] shrink-0 place-items-center rounded-lg bg-[#2a3a66] text-[11px] font-bold text-white">{me.slice(0, 2).toUpperCase()}</span>
        <div className="min-w-0 flex-1 rounded-xl border border-line bg-user px-3.5 py-2.5 whitespace-pre-wrap">{m.content}</div>
      </div>
    );
  }
  const meta = m.meta;
  return (
    <div className={clsx("m bot rise flex gap-3 rounded-xl -mx-2 px-2 py-1 transition-colors", selected && "bg-card/60 ring-1 ring-line")} onClick={onSelect}>
      <span className="grid h-[30px] w-[30px] shrink-0 place-items-center rounded-lg bg-[#1d3a2f] text-ok"><Bot className="h-4 w-4" /></span>
      <div className="min-w-0 flex-1">
        <Steps steps={m.steps} />
        {m.live && !m.content && !m.steps.length && <div className="shimmer h-4 w-48 rounded" />}
        {meta?.error && !m.steps.some((s) => s.kind === "error") ? (
          <div className="rounded-lg border border-bad/40 bg-bad/10 px-3 py-2 text-bad">{meta.error}</div>
        ) : m.content ? (
          <Markdown text={m.content} />
        ) : null}
        {meta && (
          <div className="meta mt-2 flex flex-wrap gap-x-3.5 gap-y-1 text-[12px] text-mut">
            <span>tier <b className="font-semibold text-fg">{meta.answered_by || "—"}</b></span>
            <span>tokens <b className="font-semibold text-fg">{meta.usage?.prompt_tokens ?? 0} in / {meta.usage?.completion_tokens ?? 0} out</b></span>
            <span>cost <b className="font-semibold text-fg">{fmtUsd(meta.cost)}</b></span>
            <span>time <b className="font-semibold text-fg">{fmtMs(meta.ms?.total)}</b> (model {fmtMs(meta.ms?.llm)})</span>
            <span>tool calls <b className="font-semibold text-fg">{meta.tools?.length ?? 0}</b></span>
          </div>
        )}
      </div>
    </div>
  );
}
