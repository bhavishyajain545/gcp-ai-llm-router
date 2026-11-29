import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { applyEvent, chatStream, deleteConversation, getConversations, getMessages, getModels, getServers, getSession, getTools, newConversation } from "./api";
import { ChatPane } from "./components/ChatPane";
import { Inspector, type Tab } from "./components/Inspector";
import { Login } from "./components/Login";
import { Sidebar } from "./components/Sidebar";
import type { Conversation, Message, Server, Session, ToolsInfo } from "./types";

type Theme = "dark" | "light";
function readTheme(): Theme {
  try { return localStorage.getItem("theme") === "light" ? "light" : "dark"; } catch { return "dark"; }
}

export default function App() {
  const [session, setSession] = useState<Session | undefined>(undefined);
  const [theme, setTheme] = useState<Theme>(readTheme);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try { localStorage.setItem("theme", theme); } catch { /* private mode */ }
  }, [theme]);
  useEffect(() => { getSession().then(setSession).catch(() => setSession({ user: null, llm_url: "", mcp_url: "" })); }, []);

  if (session === undefined) return <div className="grid h-full place-items-center bg-bg text-mut">loading…</div>;
  if (!session.user) return <Login llmUrl={session.llm_url} mcpUrl={session.mcp_url} />;
  return <Shell session={session} theme={theme} onTheme={() => setTheme(theme === "dark" ? "light" : "dark")} />;
}

function Shell({ session, theme, onTheme }: { session: Session; theme: Theme; onTheme: () => void }) {
  const user = session.user!;
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [cid, setCid] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [models, setModels] = useState<string[]>(["auto"]);
  const [door, setDoor] = useState(session.llm_url);
  const [model, setModel] = useState("auto");
  const [tools, setTools] = useState(true);
  const [servers, setServers] = useState<Server[]>([]);
  const [toolsInfo, setToolsInfo] = useState<ToolsInfo[]>([]);
  const [toolsLoading, setToolsLoading] = useState(false);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<Tab>("connections");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const cidRef = useRef(cid);
  cidRef.current = cid;

  const refreshConvs = useCallback(() => getConversations().then(setConvs).catch(() => {}), []);
  const refreshServers = useCallback(() => {
    setToolsLoading(true);
    getServers().then(setServers).catch(() => {});
    getTools().then(setToolsInfo).catch(() => setToolsInfo([])).finally(() => setToolsLoading(false));
  }, []);

  useEffect(() => {
    refreshConvs();
    refreshServers();
    getModels().then((d) => { setModels(d.models); setDoor(d.door); }).catch(() => {});
  }, [refreshConvs, refreshServers]);

  const open = useCallback(async (id: string) => {
    setCid(id);
    setSelectedId(null);
    try {
      const ms = await getMessages(id);
      if (cidRef.current === id) {
        setMessages(ms);
        const last = [...ms].reverse().find((m) => m.role === "assistant" && m.meta);
        if (last) setSelectedId(last.id);
      }
    } catch { setMessages([]); }
  }, []);

  useEffect(() => {
    if (cid === null && convs.length) void open(convs[0].id);
  }, [convs, cid, open]);

  async function onNew() {
    const r = await newConversation();
    await refreshConvs();
    setMessages([]);
    setCid(r.id);
    setSelectedId(null);
  }
  async function onDelete(id: string) {
    await deleteConversation(id);
    if (cid === id) { setCid(null); setMessages([]); }
    const rest = convs.filter((c) => c.id !== id);
    setConvs(rest);
    if (cid === id && rest.length) void open(rest[0].id);
  }

  async function send(text?: string) {
    const t = (text ?? draft).trim();
    if (!t || busy) return;
    setBusy(true);
    setDraft("");
    let id = cid;
    if (!id) { id = (await newConversation()).id; setCid(id); }
    const userMsg: Message = { id: `u-${Date.now()}`, role: "user", content: t, steps: [], live: false };
    const botId = `a-${Date.now()}`;
    setMessages((ms) => [...ms, userMsg, { id: botId, role: "assistant", content: "", steps: [], live: true }]);
    setSelectedId(botId);
    const patch = (fn: (m: Message) => Message) => setMessages((ms) => ms.map((m) => (m.id === botId ? fn(m) : m)));
    try {
      for await (const ev of chatStream({ conversation_id: id, message: t, model, tools })) {
        patch((m) => applyEvent(m, ev));
        if (ev.type === "answer") setTab("turn");
      }
    } catch (err) {
      patch((m) => ({ ...m, live: false, steps: [...m.steps.filter((s) => s.kind !== "status"), { kind: "error", status: 0, message: (err as Error).message }] }));
    } finally {
      patch((m) => ({ ...m, live: false }));
      setBusy(false);
      void refreshConvs();
    }
  }

  const conv = convs.find((c) => c.id === cid);
  const selectedMeta = useMemo(() => messages.find((m) => m.id === selectedId)?.meta ?? null, [messages, selectedId]);

  return (
    <div className="grid h-full grid-cols-[270px_minmax(0,1fr)_360px] bg-bg">
      <Sidebar user={user} convs={convs} cid={cid} busy={busy} theme={theme} onNew={onNew} onOpen={(id) => void open(id)} onDelete={(id) => void onDelete(id)} onTheme={onTheme} />
      <ChatPane conv={conv} messages={messages} me={user.name} busy={busy} llmUrl={door} mcpUrl={session.mcp_url} selectedId={selectedId}
        onSelect={(id) => { setSelectedId(id); setTab("turn"); }} draft={draft} onDraft={setDraft} onSend={(t) => void send(t)}
        models={models} model={model} onModel={setModel} tools={tools} onTools={setTools} />
      <Inspector tab={tab} onTab={setTab} servers={servers} tools={toolsInfo} toolsLoading={toolsLoading} onServersChanged={refreshServers}
        models={models} door={door} mcpUrl={session.mcp_url} meta={selectedMeta} />
    </div>
  );
}
