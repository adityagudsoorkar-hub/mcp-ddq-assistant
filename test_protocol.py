"""Protocol test for all three MCP servers.

Starts each server the way Claude Desktop does (a child process over stdio,
with DDQ_USER in its environment), then sends real MCP messages:
initialize, tools/list and tools/call. Checks the tool list, the demo
questions, access refusals and the audit log. No LLM, no API key.

It runs the servers from a temporary COPY of the project, so test calls
never reach the real audit_log.jsonl.

    .venv/bin/python test_protocol.py      (Ollama must be running)
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = Path(__file__).resolve().parent
PY = sys.executable
PROJ = None          # the temporary copy, set in main()
results = []         # (name, passed, detail, known_gap)


def check(name, ok, detail="", known_gap=False):
    results.append((name, bool(ok), detail, known_gap))
    status = "PASS" if ok else ("gap " if known_gap else "FAIL")
    print(f"  {status}  {name}" + (f"  ({detail})" if detail else ""), flush=True)


def copy_project():
    """Copy the code, documents, settings and embedding caches; no audit logs."""
    tmp = Path(tempfile.mkdtemp(prefix="ddq-protocol-test-"))
    for pattern in ("*.py", "*.json", "*.txt"):
        for f in HERE.glob(pattern):
            shutil.copy2(f, tmp / f.name)
    return tmp


def log_lines():
    log = PROJ / "audit_log.jsonl"
    return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []


def text(res):
    return "\n".join(c.text for c in res.content if hasattr(c, "text"))


def first_id(out, ids):
    pos = {i: out.find(i) for i in ids if out.find(i) != -1}
    return min(pos, key=pos.get) if pos else None


async def run(script, user, fn):
    env = {k: v for k, v in os.environ.items() if k != "DDQ_USER"}
    if user:
        env["DDQ_USER"] = user
    params = StdioServerParameters(command=PY, args=[str(PROJ / script)], env=env, cwd="/")
    with open(os.devnull, "w") as quiet:
        async with stdio_client(params, errlog=quiet) as (r, w):
            async with ClientSession(r, w) as s:
                init = await s.initialize()
                await fn(s, init, script)


async def ddq_lead(s, init, script):
    planb = "planb" in script
    check(f"{script}: connects over stdio (protocol {init.protocol_version}, "
          f"server '{init.server_info.name}')", True)
    check(f"{script}: server instructions name the user", "lead-analyst" in (init.instructions or ""))
    tools = (await s.list_tools()).tools
    names = sorted(t.name for t in tools)
    check(f"{script}: tools/list returns the 3 tools",
          names == ["compare_managers", "get_manager_answer", "search_documents"], ", ".join(names))
    check(f"{script}: every tool annotated read-only",
          all(t.annotations and t.annotations.read_only_hint for t in tools))
    check(f"{script}: every tool has a description and an input schema",
          all(t.description and t.input_schema.get("properties") for t in tools))

    n0 = len(log_lines())
    t0 = time.perf_counter()
    out = text(await s.call_tool("get_manager_answer", {
        "manager": "Cedar Point", "question": "What's the management fee after the investment period?"}))
    ms = round((time.perf_counter() - t0) * 1000)
    check(f"{script}: demo Q1 returns Cedar Point's fee passages",
          "Cedar Point" in out and "1.00%" in out, f"{ms} ms round trip")

    out = text(await s.call_tool("compare_managers", {
        "question": "Compare Cedar Point and Maple Ridge on GP commitment.",
        "manager_a": "Cedar Point", "manager_b": "Maple Ridge"}))
    has36 = "36 million" in out or "$36" in out
    has24 = "24 million" in out or "$24" in out
    check(f"{script}: demo Q2 returns both halves of the Maple Ridge DDQ-LPA conflict", has36 and has24,
          f"DDQ $36M {'found' if has36 else 'MISSING'}, LPA $24M {'found' if has24 else 'MISSING'}")

    out = text(await s.call_tool("search_documents", {"question": "What is the fund's ESG policy?"}))
    body = out.split("\n\n", 1)[-1]
    check(f"{script}: demo Q3 (ESG) returns no passage about ESG",
          "ESG" not in body and "sustainab" not in body.lower())

    out = text(await s.call_tool("get_manager_answer", {"manager": "Blue Harbour", "question": "fees"}))
    check(f"{script}: unknown manager refused by name, not guessed", "Unknown manager" in out)

    # Demo step 2b: the model resolves "their" and sends a self-contained call.
    out = text(await s.call_tool("get_manager_answer", {
        "manager": "maple ridge buyout fund iv", "question": "What happens if the lead partner leaves?"}))
    resolved = "Maple Ridge" in out and "Access denied" not in out and "Unknown" not in out
    key_person = "key person" in out.lower()
    check(f"{script}: follow-up 2b call resolves the fund and returns the Key Person clause",
          resolved and key_person,
          "Key Person in results" if key_person else "keyword lookup has no match for 'lead partner'",
          known_gap=planb)

    lines = log_lines()[n0:]
    check(f"{script}: exactly one audit line per tools/call", len(lines) == 5, f"{len(lines)} lines for 5 calls")
    need = {"time", "user", "tool", "args"}
    check(f"{script}: audit lines carry time, user, tool, args",
          bool(lines) and all(need <= set(l) and l["user"] == "lead-analyst" for l in lines))


async def ddq_cedar(s, init, script):
    n0 = len(log_lines())
    out = text(await s.call_tool("get_manager_answer", {
        "manager": "Maple Ridge", "question": "What is the GP commitment?"}))
    check(f"{script} as analyst-cedar: demo Q4, Maple Ridge refused with no figures",
          "Access denied" in out and "36" not in out and "24 million" not in out)
    out = text(await s.call_tool("compare_managers", {
        "question": "GP commitment", "manager_a": "Cedar Point", "manager_b": "Maple Ridge"}))
    check(f"{script} as analyst-cedar: compare answers Cedar Point, refuses Maple Ridge",
          "Access denied" in out and "Cedar Point" in out and "Maple Ridge Buyout Fund IV |" not in out)
    out = text(await s.call_tool("search_documents", {"question": "Maple Ridge GP commitment and key person"}))
    check(f"{script} as analyst-cedar: open search leaks no Maple Ridge text",
          "Maple Ridge Buyout Fund IV |" not in out and "$36" not in out)
    lines = log_lines()[n0:]
    check(f"{script} as analyst-cedar: refusals logged with what was denied",
          any(l.get("denied") for l in lines))


async def ddq_nouser(s, init, script):
    out = text(await s.call_tool("search_documents", {"question": "GP commitment"}))
    check(f"{script} with no DDQ_USER: tools refuse (deny by default)", "Access denied" in out)


async def rfp_writer(s, init, script):
    tools = sorted(t.name for t in (await s.list_tools()).tools)
    check(f"{script}: tools/list returns the 2 tools", tools == ["find_approved_answer", "get_approved_answer"])
    out = text(await s.call_tool("find_approved_answer", {"question": "Who votes the shares held in our portfolio?"}))
    top = first_id(out, [f"OCIO-{n:02d}" for n in range(1, 21)])
    check(f"{script}: find_approved_answer ranks the right answer first", top == "OCIO-12", f"top {top}")
    out = text(await s.call_tool("get_approved_answer", {"answer_id": "ocio-02"}))
    check(f"{script}: lower-case ID accepted; OCIO-02 flagged REVIEW OVERDUE", "OVERDUE" in out)
    lines = [l for l in log_lines() if l.get("server") == "rfp"]
    check(f"{script}: audit lines carry answer hashes and library version",
          bool(lines) and all("answer_sha" in l and "library_version" in l for l in lines))


async def rfp_cedar(s, init, script):
    out = text(await s.call_tool("find_approved_answer", {"question": "fees"}))
    check(f"{script} as analyst-cedar: refused", "Access denied" in out)


async def all_servers():
    for script in ("ddq_mcp_server.py", "ddq_mcp_server_planb.py"):
        print(f"\n{script}", flush=True)
        await run(script, "lead-analyst", ddq_lead)
        await run(script, "analyst-cedar", ddq_cedar)
        await run(script, None, ddq_nouser)
    print("\nrfp_mcp_server.py", flush=True)
    await run("rfp_mcp_server.py", "rfp-writer", rfp_writer)
    await run("rfp_mcp_server.py", "analyst-cedar", rfp_cedar)


def main():
    global PROJ
    PROJ = copy_project()
    try:
        asyncio.run(all_servers())
    finally:
        shutil.rmtree(PROJ, ignore_errors=True)
    counted = [r for r in results if not r[3]]
    failures = [r for r in counted if not r[1]]
    gaps = [r for r in results if r[3] and not r[1]]
    print(f"\n{len(counted) - len(failures)}/{len(counted)} protocol checks passed"
          + (f"; {len(gaps)} known gap(s) not counted." if gaps else "."))
    print("All checks passed." if not failures else f"{len(failures)} check(s) failed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
