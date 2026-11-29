import { ChevronDown, Send, Wrench } from "lucide-react";
import { useEffect, useRef } from "react";
import { Kbd, Spinner, Switch } from "./ui";

type Props = {
  value: string; onChange: (v: string) => void; onSend: () => void; busy: boolean;
  models: string[]; model: string; onModel: (m: string) => void; tools: boolean; onTools: (v: boolean) => void; me: string;
};

export function Composer({ value, onChange, onSend, busy, models, model, onModel, tools, onTools, me }: Props) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = Math.min(el.scrollHeight, 180) + "px";
  }, [value]);
  return (
    <div className="border-t border-line bg-side px-4 py-3">
      <div className="mx-auto max-w-[860px] rounded-2xl border border-line bg-bg shadow-sm focus-within:border-acc/60">
        <textarea id="box" ref={ref} rows={1} value={value} placeholder="Ask about the cluster, the database, the project… or anything"
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); onSend(); } }}
          className="block w-full resize-none bg-transparent px-4 pt-3 pb-1 text-[15px] leading-[1.45] text-fg outline-none placeholder:text-mut" />
        <div className="flex items-center gap-2 px-2.5 pb-2.5">
          <label className="relative inline-flex items-center">
            <select value={model} onChange={(e) => onModel(e.target.value)} aria-label="model"
              className="appearance-none rounded-lg border border-line bg-side py-1.5 pr-7 pl-2.5 text-[12.5px] text-fg outline-none hover:border-acc/60">
              {models.map((m) => <option key={m} value={m}>{m === "auto" ? "auto · semantic router" : m}</option>)}
            </select>
            <ChevronDown className="pointer-events-none absolute right-2 h-3.5 w-3.5 text-mut" />
          </label>
          <label className="inline-flex items-center gap-2 rounded-lg border border-line bg-side px-2.5 py-1.5 text-[12.5px] text-soft">
            <Wrench className="h-3.5 w-3.5 text-acc" /> tools via MCP <Switch size="sm" on={tools} onChange={onTools} label="tools via MCP" />
          </label>
          <button className="send ml-auto inline-flex items-center gap-2 rounded-xl bg-acc px-4 py-2 text-[13.5px] font-semibold text-white hover:brightness-110 disabled:opacity-50"
            onClick={onSend} disabled={busy || !value.trim()} id="send">
            {busy ? <Spinner className="border-white/40 border-t-white" /> : <Send className="h-4 w-4" />} Send
          </button>
        </div>
      </div>
      <div className="mx-auto mt-1.5 max-w-[860px] text-[12px] text-mut">
        <Kbd>Enter</Kbd> to send · <Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> new line · every call: Keycloak JWT → Presidio + NeMo guards → semantic router → Vertex AI; tools run through the MCP gateway as <b className="text-fg">{me}</b>.
      </div>
    </div>
  );
}
