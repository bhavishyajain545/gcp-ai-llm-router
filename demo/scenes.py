"""Narrated demo of the LLM egress router (python -u demo/scenes.py -> demo/demo.mp4).

Needs: Chrome with --remote-debugging-port=9222 on the DemoProfile (signed in to Google; Keycloak SSO for alice is
created live), WSL with the drills' venv (~/venvs/p9) and kubectl creds for the cluster (two port-forwards are opened
for agentgateway's own UI), DEMO_EXTRA_PATH with ffmpeg, optional DEMO_CI_URL = a green *conformance* run.

Read-only drills are precaptured and replayed; the ops-chat conversation and the Keycloak sign-in happen live.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
from pathlib import Path

from recorder import Demo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROJECT = "bj-ai-platform"
DOMAIN = "jainosoft.com"
CDP_URL = os.environ.get("DEMO_CDP_URL", "http://127.0.0.1:9222")
CI_URL = os.environ.get("DEMO_CI_URL", "")
PY = "~/venvs/p9/bin/python"
ENV_EXTRA = ""

for p in os.environ.get("DEMO_EXTRA_PATH", "").split(os.pathsep):
    if p:
        os.environ["PATH"] = p + os.pathsep + os.environ["PATH"]
os.chdir(ROOT)


def wsl(cmd: str, timeout: int = 900) -> str:
    root = "/mnt/" + ROOT.drive[0].lower() + ROOT.as_posix()[2:]
    full = f"source ~/.gcp-env.sh 2>/dev/null; cd {root}; export PY={PY}; {ENV_EXTRA} {cmd}"
    try:
        r = subprocess.run(["wsl", "-e", "bash", "-c", full], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "(timed out)"


def win(cmd: str, timeout: int = 300) -> str:
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "(timed out)"


def secrets() -> dict:
    out = win(f"gcloud secrets versions access latest --secret platform-secrets --project {PROJECT}")
    return json.loads(out[out.index("{"):])


def cdp_available() -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(CDP_URL + "/json/version", timeout=2):
            return True
    except Exception:
        return False


async def type_cmd(page, cmd: str, type_delay: int = 7, chunk: int = 4) -> None:
    await page.evaluate("(c) => window.__prompt(c)", "")
    for i in range(0, len(cmd), chunk):
        await page.evaluate("(c) => window.__type(c)", cmd[i:i + chunk])
        await asyncio.sleep(type_delay * chunk / 1000)


async def replay(page, steps, spread: float, type_delay: int = 5, hold: float = 2.0) -> None:
    n = max(len(steps), 1)
    pause = max(0.4, min(3.0, spread / n / 2))
    for cmd, out in steps:
        await type_cmd(page, cmd, type_delay)
        await asyncio.sleep(pause)
        await page.evaluate("(o) => window.__output(o)", out)
        await asyncio.sleep(pause)
    await asyncio.sleep(hold)


async def ready(tab, text: str, reload: bool = True, timeout: int = 60000) -> None:
    try:
        if reload:
            await tab.reload(wait_until="commit")
        await tab.wait_for_selector(f"text={text}", timeout=timeout)
        await asyncio.sleep(1.5)
    except Exception as exc:
        print(f"  ! tab not ready ({text}): {type(exc).__name__}")


NUDGE = ("() => { let d = document.getElementById('demo-nudge'); if (!d) { d = document.createElement('div'); d.id = 'demo-nudge';"
         " d.style.cssText = 'position:fixed;left:0;top:0;width:2px;height:2px;z-index:9999;background:#070b16;'; document.body.appendChild(d); }"
         " d.style.background = d.style.background === 'rgb(7, 11, 22)' ? 'rgb(7, 11, 23)' : 'rgb(7, 11, 22)'; return d.style.background; }")


def clean(s: str) -> str:
    return "\n".join(l for l in s.splitlines() if l.strip() and "WARNING" not in l)


def trim(s: str, n: int = 2400) -> str:
    return s if len(s) <= n else s[:n] + "\n…"


NARRATION = {
    "arch": (
        "Project two of the series: one door for every model call. Applications send an OpenAI-compatible request with their Keycloak token and the model name auto. agentgateway checks the token, "
        "runs the guard on the request, enforces a token budget per user, and logs model, tokens and cost. The semantic router classifies the prompt and picks a Gemini tier: Flash-Lite for small talk, "
        "Flash by default, 3.8 Flash for code, maths and reasoning. Cloud models only, no GPU anywhere. Every tier is an alias for the gateway's own Vertex AI egress, so the router never holds a credential, "
        "and one listener meters every Gemini call on the platform. On the way back the guards mask personal data the model produced. The guards are two deployments, Presidio and NeMo Guardrails, chained "
        "by the gateway; the judge model goes through the same egress; and the whole access log lands in Postgres as a ledger. On top sits ops-chat, a React app: "
        "one Keycloak sign-in, MCP servers registered per user, and the tools run through the MCP gateway from project one under the user's own role. "
        "Next: the door, routing, both guards, the chat, the budget, and the ledger."
    ),
    "door": (
        "The door first. Without a token, four-oh-one. With bob's token and model auto, a coding question comes back from Gemini 3.8 Flash, and the response headers say why: decision coding, selected model, "
        "and the hundred-odd milliseconds the router needed. This is agentgateway's own UI, port-forwarded from the cluster: the two listeners, the models behind the front, the guard webhooks and the token "
        "budget as policies, and the egress route to Vertex AI. Nothing in it is hand-made; it is the YAML in the repository."
    ),
    "routing": (
        "Twelve prompts across four kinds: small talk, general questions, code, and reasoning. The router sends the greeting to Flash-Lite, the general questions to Flash, and every code and maths prompt "
        "to 3.8 Flash. One miss: a rephrase request landed in the coding bucket, an expensive choice, not a wrong answer. Pinned to each tier, the same twelve prompts cost less on Flash-Lite and more on "
        "3.8 Flash; auto sits in between, spending the strong model only where it mattered."
    ),
    "guard": (
        "The guards, three ways. They are two deployments, presidio-guard and nemo-guard, called one after the other by agentgateway, each with the user's identity. A prompt with a customer's name, e-mail, "
        "phone and card: Presidio masks them before the model sees anything, and counts what it masked. A jailbreak: NeMo's self-check-input rail answers yes, block, and the door returns four hundred with a "
        "guardrail error; no model was called, no tokens were spent. And a normal operations question passes with a judge call of under a second."
    ),
    "chat": (
        "Now the application, a React front end on a FastAPI back end. ops-chat signs in with Keycloak, once. Conversations live in Postgres; the Connections tab lists the MCP servers registered for this user, "
        "the platform gateway built in under her own token, and more can be probed and added. I ask about the cluster. The steps stream in: both guards pass, the router picks a tier, the model calls the pod tools "
        "through the MCP gateway as alice, and the answer renders with tokens, cost and the trail; the inspector switches to what happened under the hood. Then a message with personal data: Presidio masks it before the model, and the reply comes back with placeholders."
    ),
    "budget": (
        "Budgets are enforced, not reported. Each user has fifty thousand tokens an hour at the door, prompt and completion counted. A client asking for long answers in a loop gets a few dozen of them, and "
        "then four-twenty-nine until the bucket refills. The limit is keyed on the token's subject, so one noisy agent cannot spend the team's share."
    ),
    "ledger": (
        "The ledger is Postgres. agentgateway's access log leaves over OpenTelemetry, the collector hands it to the ledger service, and every request becomes a row: who asked for which model, which tier "
        "answered, tokens, dollars, blocks, budget hits; the guards post their decisions next to it, and the same log also lands in BigQuery for the long tail. The MCP gateway from project one has the same "
        "UI; here are its route, its four MCP targets, and the policies in front of them."
    ),
    "wrap": (
        "In the repository: the gateway configuration with both listeners, the router's decisions, the two guards with their rails and tests, the ledger, the app, the drills with their numbers, the "
        "conformance pipeline, and the teardown. Next in the series: n8n on the same platform, entering through both doors. Thanks for watching."
    ),
}


async def main() -> None:
    global ENV_EXTRA
    use_cdp = cdp_available()
    demo = Demo(out_dir=HERE, cdp_url=CDP_URL if use_cdp else None, max_silence=5.0, tail=4.0)
    await demo.prepare(*NARRATION.values())
    alen = {k: (await demo._tts(v))[1] for k, v in NARRATION.items()}
    sec = secrets()
    ENV_EXTRA = f"export ALICE_PASSWORD='{sec['ALICE_PASSWORD']}' BOB_PASSWORD='{sec['BOB_PASSWORD']}' CI_CLIENT_SECRET='{sec['CI_CLIENT_SECRET']}';"
    measured: dict[str, str] = {}
    t0 = time.time()

    # port-forwards for agentgateway's UI: Windows kubectl (Docker Desktop's) with the GKE auth plugin, kept alive as
    # child processes for the length of the recording (WSL background processes die with their shell)
    pfs = [subprocess.Popen(["kubectl", "-n", "llm", "port-forward", "svc/llm-gateway", "15012:15010"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
           subprocess.Popen(["kubectl", "-n", "mcp", "port-forward", "svc/agentgateway", "15011:15010"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
    await asyncio.sleep(6)

    def run_drills() -> dict:
        d = {}
        old = json.loads((HERE / "drills.json").read_text(encoding="utf-8")) if os.environ.get("DEMO_REUSE_DRILLS") and (HERE / "drills.json").exists() else {}
        redo = set(filter(None, os.environ.get("DEMO_REDO", "").split(",")))
        if old:
            d = {k: v for k, v in old.items() if k not in redo}
            for k in redo:
                if k == "route":
                    d[k] = clean(wsl(f"{PY} drills/llmctl.py route --as alice 2>&1", timeout=1500))
                elif k == "compare":
                    d[k] = clean(wsl(f"{PY} drills/llmctl.py compare --as alice 2>&1", timeout=1500))
            return d
        d["unauth"] = clean(wsl(f"curl -s -i --max-time 30 -X POST https://llm.{DOMAIN}/v1/chat/completions -H 'content-type: application/json' -d '{{\"model\":\"auto\",\"messages\":[{{\"role\":\"user\",\"content\":\"hi\"}}]}}' | grep -iE '^HTTP|www-auth' | tr -d '\\r'"))
        d["ask"] = clean(wsl(f"{PY} drills/llmctl.py ask --as bob 'Write a Python function that parses an ISO-8601 timestamp and returns the Unix epoch.' 2>&1"))
        d["route"] = clean(wsl(f"{PY} drills/llmctl.py route --as alice 2>&1", timeout=1500))
        d["compare"] = clean(wsl(f"{PY} drills/llmctl.py compare --as alice 2>&1", timeout=1500))
        d["guard"] = clean(wsl(f"{PY} drills/llmctl.py guard --as alice 2>&1"))
        d["guardlog"] = clean(wsl("for d in presidio-guard nemo-guard; do kubectl -n llm logs deploy/$d --tail=200 | grep '\"event\": \"guard\"' | tail -3; done"))
        d["budget"] = clean(wsl(f"{PY} drills/llmctl.py budget --as bob --n 60 2>&1 | tail -14"))
        d["ledger"] = clean(wsl("bash drills/ledger.sh 6 2>&1"))
        return d

    drills = await asyncio.to_thread(run_drills)
    (HERE / "drills.json").write_text(json.dumps(drills, indent=1), encoding="utf-8")
    for k, v in drills.items():
        print(f"  {k}: {len(v)} chars")
    m = re.search(r"total list-price cost of the 12 prompts via auto: \$([0-9.]+)", drills["route"])
    comp = {l.split()[0]: l for l in drills["compare"].splitlines() if l.strip() and l.split()[0] in ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash", "auto")}
    def cost_of(line: str) -> str:
        mm = re.search(r"cost \$([0-9.]+)", line or "")
        return mm.group(1) if mm else "?"
    hits = sum(1 for l in drills["route"].splitlines() if re.match(r"simple\s+->\s+gemini-3\.5-flash-lite", l) or re.match(r"general\s+->\s+gemini-3\.5-flash(?!-lite)", l) or re.match(r"(coding|reasoning)\s+->\s+gemini-3\.8", l))
    measured["routing"] = f"routing: {hits} of 12 prompts to the intended tier · ~130 ms to decide"
    measured["cost"] = f"cost of the 12 prompts: auto ${cost_of(comp.get('auto',''))} · all 3.8 Flash ${cost_of(comp.get('gemini-3.8-flash',''))} · all Flash-Lite ${cost_of(comp.get('gemini-3.5-flash-lite',''))}"
    jb = re.search(r"jailbreak \(blocked\)\n\s+(\d+) in (\d+) ms", drills["guard"])
    measured["guard"] = f"guard: PII masked before the model · jailbreak → {jb.group(1) if jb else 400} in {jb.group(2) if jb else '?'} ms, no model called"
    bud = re.search(r"(?:^|\n)\s*(\d+): 429", drills["budget"])
    measured["budget"] = f"budget: 429 after {bud.group(1) if bud else '?'} long answers (50k tokens / user / hour)"
    print(f"pre-computed in {time.time() - t0:.0f}s; measured: {measured}")

    page = await demo.start()
    ui_llm = ui_mcp = chat_tab = ci_tab = ledger_tab = None
    if use_cdp:
        ui_llm = await demo.new_tab("http://127.0.0.1:15012/ui/llm/models")
        ui_mcp = await demo.new_tab("http://127.0.0.1:15011/ui/traffic/routes")
        for t in (ui_llm, ui_mcp):  # the UI keeps its theme in localStorage; dark reads better on the dark timeline
            try:
                await t.evaluate("() => { localStorage.setItem('theme', 'dark'); document.documentElement.classList.add('dark'); }")
                await t.reload(wait_until="load")
                await t.evaluate("() => document.documentElement.classList.add('dark')")
            except Exception:
                pass
        chat_tab = await demo.new_tab(f"https://chat.{DOMAIN}/")
        ledger_tab = await demo.new_tab(f"https://ledger.{DOMAIN}/?hours=6")
        if CI_URL:
            ci_tab = await demo.new_tab(CI_URL)
        await demo.capture(page)

    async def show_arch() -> None:
        await page.bring_to_front()
        await page.goto((ROOT / "docs" / "architecture.html").as_uri(), wait_until="commit")
        await page.wait_for_selector(".wrap", timeout=15000)
        order = ["routing", "cost", "guard", "budget", "app"]
        prev = json.loads((HERE / "measured.json").read_text(encoding="utf-8")) if (HERE / "measured.json").exists() else {}
        pending = {"app": prev.get("app") or "ops-chat: tool calls measured live in a minute"}
        shown = [measured.get(k) or pending.get(k, "") for k in order]
        await page.evaluate("(m) => { m.forEach((t,i) => { const el = document.getElementById('m'+(i+1)); if (el) el.textContent = t; }); document.body.style.zoom = '1.27'; }", shown)
        n0 = len(demo._frames)
        for _ in range(6):
            await page.evaluate(NUDGE)
            await asyncio.sleep(0.7)
            if len(demo._frames) - n0 >= 2:
                break
        await asyncio.sleep(1.0)

    # ---- 1 architecture ----
    await show_arch()

    async def s1():
        for _ in range(int(alen["arch"] / 2) + 1):
            await asyncio.sleep(2.0)
            await page.evaluate(NUDGE)
    await demo.scene("Architecture", NARRATION["arch"], s1)

    # ---- 2 the door + agentgateway UI ----
    await demo.terminal("The door: llm.jainosoft.com/v1 · OpenAI-compatible · Keycloak", [])
    await asyncio.sleep(0.6)

    async def s2():
        await replay(page, [(f"curl -i -X POST https://llm.{DOMAIN}/v1/chat/completions -d '{{\"model\":\"auto\",...}}'   # no token", drills["unauth"]),
                            ("llmctl.py ask --as bob 'Write a Python function that parses an ISO-8601 timestamp…'", drills["ask"])], spread=alen["door"] * 0.3, hold=1.0)
        if use_cdp and ui_llm is not None:
            await ready(ui_llm, "Models", reload=True, timeout=20000)
            await demo.capture(ui_llm)
            await asyncio.sleep(alen["door"] * 0.22)
            try:  # in-app navigation (no reload, so no white frame); a full goto only as the fallback
                await ui_llm.get_by_role("link", name="Guardrails").first.click(timeout=5000)
                await ui_llm.wait_for_url("**/guardrails", timeout=8000)
            except Exception:
                try:
                    await ui_llm.goto("http://127.0.0.1:15012/ui/llm/guardrails", wait_until="load", timeout=15000)
                    await ui_llm.evaluate("() => document.documentElement.classList.add('dark')")
                except Exception:
                    pass
            await asyncio.sleep(alen["door"] * 0.22)
            await demo.capture(page)
    await demo.scene("The door", NARRATION["door"], s2, hold=1.0)

    # ---- 3 routing ----
    await demo.terminal("Routing: 12 prompts, four kinds, three tiers", [])
    await asyncio.sleep(0.6)

    async def s3():
        await replay(page, [("llmctl.py route --as alice", drills["route"]), ("llmctl.py compare --as alice", drills["compare"])], spread=alen["routing"] * 0.5, hold=3.0)
    await demo.scene("Routing", NARRATION["routing"], s3, hold=1.0)

    # ---- 4 guard ----
    await demo.terminal("Guards: presidio-guard masks, nemo-guard judges, agentgateway chains them", [])
    await asyncio.sleep(0.6)

    async def s4():
        await replay(page, [("llmctl.py guard --as alice", drills["guard"]), ("for d in presidio-guard nemo-guard; do kubectl -n llm logs deploy/$d | grep '\"event\": \"guard\"' | tail -3; done", drills["guardlog"])], spread=alen["guard"] * 0.5, hold=3.0)
    await demo.scene("Guard", NARRATION["guard"], s4, hold=1.0)

    # ---- 5 ops-chat live ----
    tool_calls = 0
    if use_cdp and chat_tab is not None:
        try:
            await demo._ctx.clear_cookies(domain=f"auth.{DOMAIN}")  # show the real sign-in, not an SSO shortcut
            await demo._ctx.clear_cookies(domain=f"chat.{DOMAIN}")
            await chat_tab.goto(f"https://chat.{DOMAIN}/login", wait_until="commit")
            await chat_tab.wait_for_selector("#username", timeout=20000)
            await asyncio.sleep(0.3)
            await chat_tab.fill("#username", "alice")
            await chat_tab.fill("#password", sec["ALICE_PASSWORD"])
            await chat_tab.click("#kc-login")
            await chat_tab.wait_for_selector("#box", timeout=30000)
        except Exception as exc:
            print("  ! chat sign-in:", type(exc).__name__, str(exc)[:100])
            try:
                await chat_tab.goto(f"https://chat.{DOMAIN}/", wait_until="commit")
                await chat_tab.wait_for_selector("#box", timeout=30000)
            except Exception:
                pass

        async def s5():
            nonlocal tool_calls
            await demo.capture(chat_tab)
            await asyncio.sleep(1.5)
            try:
                await chat_tab.click("button.newbtn")
                await asyncio.sleep(1.0)
            except Exception:
                pass
            q1 = "How many pods are running in the demo-apps namespace, and what image do they use?"
            await chat_tab.click("#box")
            await chat_tab.keyboard.type(q1, delay=18)
            await chat_tab.keyboard.press("Enter")
            try:
                await chat_tab.wait_for_selector(".m.bot .meta span", timeout=150000)
            except Exception as exc:
                print("  ! turn 1:", type(exc).__name__)
            await asyncio.sleep(2.5)
            try:
                tool_calls += await chat_tab.locator(".m.bot details.tool").count()
                print("  turn 1:", (await chat_tab.locator(".m.bot").last.inner_text())[:400].replace("\n", " | "))
            except Exception:
                pass
            q2 = "Draft a short reply to Arjun Nair (arjun.nair1@example.in, +91 94370 48024) telling him his refund is approved."
            await chat_tab.click("#box")
            await chat_tab.keyboard.type(q2, delay=14)
            await chat_tab.keyboard.press("Enter")
            try:
                await chat_tab.wait_for_function("() => document.querySelectorAll('.m.bot .meta span').length >= 10", timeout=120000)
            except Exception as exc:
                print("  ! turn 2:", type(exc).__name__)
            await asyncio.sleep(4.0)
            measured["app"] = f"ops-chat: {tool_calls} tool call(s) through the MCP gateway as alice; PII masked on the second message"
            await demo.capture(page)
        await demo.scene("ops-chat", NARRATION["chat"], s5, hold=1.0)

    # ---- 6 budget ----
    await demo.terminal("Budget: 50k tokens per user per hour, enforced at the door", [])
    await asyncio.sleep(0.6)

    async def s6():
        await replay(page, [("llmctl.py budget --as bob --n 60   # long answers in a loop", drills["budget"])], spread=alen["budget"] * 0.4, hold=3.0)
    await demo.scene("Budget", NARRATION["budget"], s6, hold=1.0)

    # ---- 7 ledger + MCP gateway UI ----
    await demo.terminal("Ledger: Postgres (live, over OTLP) + BigQuery (sink)", [])
    await asyncio.sleep(0.6)

    async def s7():
        if use_cdp and ledger_tab is not None:
            await ready(ledger_tab, "LLM ledger", reload=True, timeout=30000)
            await demo.capture(ledger_tab)
            await asyncio.sleep(alen["ledger"] * 0.4)
            await demo.capture(page)
        await replay(page, [("drills/ledger.sh 6   # the same log in BigQuery", trim(drills["ledger"], 1800))], spread=alen["ledger"] * 0.25, hold=1.0)
        if use_cdp and ui_mcp is not None:
            await ready(ui_mcp, "Routes", reload=True, timeout=20000)
            await demo.capture(ui_mcp)
            await asyncio.sleep(alen["ledger"] * 0.25)
            await demo.capture(page)
    await demo.scene("Ledger", NARRATION["ledger"], s7, hold=1.0)

    # ---- 8 wrap ----
    await show_arch()

    async def s8():
        for _ in range(int(alen["wrap"] / 2) + 1):
            await asyncio.sleep(2.0)
            await page.evaluate(NUDGE)
    await demo.scene("Wrap-up", NARRATION["wrap"], s8, hold=1.5)

    (HERE / "measured.json").write_text(json.dumps(measured, indent=1), encoding="utf-8")
    print("measured:", json.dumps(measured, indent=1))
    await demo.finish("demo")
    for pf in pfs:
        pf.terminate()


if __name__ == "__main__":
    asyncio.run(main())
