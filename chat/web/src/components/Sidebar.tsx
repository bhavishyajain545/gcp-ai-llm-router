import clsx from "clsx";
import { LogOut, MessageSquare, Moon, Plus, Sun, Trash2 } from "lucide-react";
import type { Conversation, User } from "../types";
import { Badge } from "./ui";

type Props = {
  user: User; convs: Conversation[]; cid: string | null; busy: boolean; theme: "dark" | "light";
  onNew: () => void; onOpen: (id: string) => void; onDelete: (id: string) => void; onTheme: () => void;
};

function group(c: Conversation): string {
  const d = new Date(c.updated_at.replace(" ", "T"));
  const now = new Date();
  const day = 86400000;
  const diff = (new Date(now.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / day;
  if (diff <= 0) return "Today";
  if (diff === 1) return "Yesterday";
  if (diff < 7) return "This week";
  return "Earlier";
}

export function Sidebar({ user, convs, cid, busy, theme, onNew, onOpen, onDelete, onTheme }: Props) {
  const groups = new Map<string, Conversation[]>();
  for (const c of convs) groups.set(group(c), [...(groups.get(group(c)) ?? []), c]);
  const initials = user.name.slice(0, 2).toUpperCase();
  return (
    <aside className="flex min-h-0 flex-col border-r border-line bg-side">
      <div className="flex items-center gap-2.5 border-b border-line px-4 py-3.5">
        <span className="pulse inline-block h-2.5 w-2.5 rounded-full bg-ok" />
        <b className="text-[16px]">ops-chat</b>
        <span className="ml-auto text-[11.5px] text-mut">AI platform · P2</span>
      </div>
      <button className="newbtn mx-3 mt-3 mb-1.5 flex items-center gap-2 rounded-xl border border-line bg-user px-3 py-2.5 text-left font-semibold hover:brightness-110 disabled:opacity-50"
        onClick={onNew} disabled={busy}>
        <Plus className="h-4 w-4" /> New conversation
      </button>
      <nav className="flex-1 overflow-y-auto px-2 py-1">
        {convs.length === 0 && <div className="px-3 py-6 text-center text-[12.5px] text-mut">No conversations yet.</div>}
        {[...groups.entries()].map(([g, list]) => (
          <div key={g}>
            <div className="px-3 pt-3 pb-1 text-[11px] font-medium uppercase tracking-wider text-mut">{g}</div>
            {list.map((c) => (
              <div key={c.id} role="button" tabIndex={0} onClick={() => onOpen(c.id)} onKeyDown={(e) => e.key === "Enter" && onOpen(c.id)}
                className={clsx("conv group flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 text-[13.5px] text-soft hover:bg-user/60", c.id === cid && "on bg-user text-fg")}>
                <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-70" />
                <span className="min-w-0 flex-1 truncate">{c.title}</span>
                {c.model !== "auto" && <span className="hidden text-[10.5px] text-mut group-hover:hidden lg:inline">{c.model.replace("gemini-", "")}</span>}
                <button className="hidden rounded p-0.5 text-mut hover:text-bad group-hover:inline-flex" title="delete" aria-label="delete conversation"
                  onClick={(e) => { e.stopPropagation(); onDelete(c.id); }}>
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        ))}
      </nav>
      <div className="border-t border-line px-3 py-3">
        <div className="flex items-center gap-2.5">
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-user text-[12px] font-bold">{initials}</span>
          <div className="min-w-0 flex-1 leading-tight">
            <div className="truncate text-[13.5px] font-semibold">{user.name}</div>
            <div className="mt-0.5 flex flex-wrap gap-1">{user.roles.map((r) => <Badge key={r} tone={r === "mcp-admin" ? "vio" : "acc"}>{r}</Badge>)}</div>
          </div>
          <button className="rounded-lg p-1.5 text-mut hover:bg-user hover:text-fg" onClick={onTheme} title="toggle theme" aria-label="toggle theme">
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
          <a href="/logout" className="rounded-lg p-1.5 text-mut hover:bg-user hover:text-fg" title="sign out" aria-label="sign out"><LogOut className="h-4 w-4" /></a>
        </div>
      </div>
    </aside>
  );
}
