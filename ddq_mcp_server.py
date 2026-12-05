"""MCP server for LP due diligence across fund DDQs and LPAs.

Exposes three READ-ONLY tools over stdio. The tools only retrieve and
cite passages; they never call an LLM. The client's model (e.g. Claude
in Claude Desktop) does all the reasoning.

Run:  DDQ_USER=lead-analyst .venv/bin/python ddq_mcp_server.py
      (Ollama must be running; without a permitted DDQ_USER every tool
      refuses: see access.py and entitlements.json)
"""
import json
import time
from datetime import datetime, timezone

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

import access
import ddq_engine

AUDIT_LOG = ddq_engine.HERE / "audit_log.jsonl"

# Who this server instance acts for, and which managers they may see.
# Set once at start-up from DDQ_USER (Claude Desktop's config). Deny by
# default: no user, or an unknown one, may see nothing.
USER = access.current_user()
ALLOWED = access.allowed_managers(USER, ddq_engine.MANAGERS)

if ALLOWED:
    ACCESS_LINE = (f"Acting for user '{USER}', who may see: {', '.join(ALLOWED)}. "
                   "Documents indexed: "
                   + "; ".join(f"{m}: {', '.join(ddq_engine.coverage(m))}" for m in ALLOWED)
                   + ". ")
else:
    ACCESS_LINE = ("No permitted user is configured, so every tool will refuse "
                   "with 'Access denied'. Say so; never answer from memory. ")

mcp = MCPServer(
    name="ddq-due-diligence",
    instructions=(
        "Tools for LP manager due diligence over fictional fund DDQs and LPAs. "
        + ACCESS_LINE +
        "If a tool says 'Access denied', tell the user plainly they lack access. "
        "Answer only from passages the tools return, cite fund, document and "
        "section for every fact, and if the passages do not answer the "
        "question, say 'Not in the documents.' If a fund's DDQ and LPA "
        "disagree, point it out: the LPA is the binding legal document. "
        "Label every sentence: facts from the documents end with their "
        "citation [fund | document | section]; conclusions you work out from "
        "cited facts start with 'Inference:'; anything from outside the "
        "documents goes in a final section headed 'General knowledge (not "
        "from the documents)', or is left out. Never mix general knowledge "
        "into a cited sentence."
    ),
)

# Every tool is read-only: it cannot change or delete anything, and asking
# it the same thing twice gives the same answer. Clients can show this.
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                            idempotentHint=True, openWorldHint=False)


def audit(tool, args, results, k, started, denied=None):
    """Append one line per tool call: when, who, which tool, what was asked,
    and which passages were returned (the data that left this machine),
    with their scores, the k used, the corpus version and the latency.
    Refused requests are logged too, with what was denied.

    The server never sees the model's final answer: that stays in the
    client. Linking answers to this evidence is a client-side log."""
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "user": USER,
        "tool": tool,
        "args": args,
        "denied": denied or [],
        "k": k,
        "returned": [f"{r['fund']} | {r['doc']} | {r['section']}" for r in results],
        "scores": [r["score"] for r in results],
        "chunk_ids": [r["id"] for r in results],
        "corpus_version": ddq_engine.CORPUS_VERSION,
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }
    with AUDIT_LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def scope_note(k, manager=None):
    """Say exactly what was searched, so the model can tell "not in these
    documents" from "ranked below the cut-off"."""
    managers = ALLOWED if manager is None else [manager]
    docs = "; ".join(f"{m}: {', '.join(ddq_engine.coverage(m))}" for m in managers)
    if manager is not None:
        docs += " only"
    total = sum(ddq_engine.section_count(m) for m in managers)
    note = f"(Top {k} of {total} sections. Documents searched: {docs}.)"
    hidden = [m for m in ddq_engine.MANAGERS if m not in ALLOWED]
    if manager is None and hidden:
        note += (f"\n(Not searched, no access for user '{USER}': {', '.join(hidden)}. "
                 "If the question is about them, say the user lacks access.)")
    return note


# Appended to every tool result that carries evidence: models follow a rule
# placed next to the passages more reliably than one read at startup.
REMINDER = ("\n\n---\nWhen answering: end every fact with its citation; start "
            "conclusions you work out from cited facts with 'Inference:'; put "
            "anything not from these passages under 'General knowledge (not from "
            "the documents)', or leave it out.")


def with_reminder(text, has_evidence):
    return text + REMINDER if has_evidence else text


def format_passages(results, k, manager=None):
    """Turn search results into cited text blocks for the model to read."""
    if not results:
        return "No passages found."
    blocks = [
        f"[{r['fund']} | {r['doc']} | {r['section']}] (similarity {r['score']})\n{r['text']}"
        for r in results
    ]
    return scope_note(k, manager) + "\n\n" + "\n\n".join(blocks)


def unknown_manager(name):
    return f"Unknown manager '{name}'. Managers you can access: {', '.join(ALLOWED) or 'none'}."


def check_manager(name):
    """Resolve a manager name and check this user may see it.
    Returns (manager, None) if allowed, or (None, message) if not."""
    if not ALLOWED:
        return None, access.denial(USER)
    resolved = ddq_engine.match_manager(name)
    if resolved is None:
        return None, unknown_manager(name)
    if resolved not in ALLOWED:
        return None, access.denial(USER, resolved)
    return resolved, None


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def search_documents(question: str) -> str:
    """Search ALL fund documents (DDQs and LPAs, every manager) for passages
    relevant to a question. Use this when no specific manager is named, or to
    discover which managers mention a topic.

    Returns the top passages, each labelled [fund | document | section].
    Passages are ranked by similarity of meaning, NOT by whether they answer
    the question: if none of them actually answers it, say "Not in the
    documents." rather than guessing.
    """
    started = time.perf_counter()
    k = 4
    if not ALLOWED:
        audit("search_documents", {"question": question}, [], k, started,
              denied=["all"])
        return access.denial(USER)
    # Only the managers this user may see are searched at all.
    results = ddq_engine.search(question, top_k=k, managers=ALLOWED)
    audit("search_documents", {"question": question}, results, k, started)
    return with_reminder(format_passages(results, k), bool(results))


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def get_manager_answer(manager: str, question: str) -> str:
    """Find what ONE manager's documents (its DDQ and, where available, its
    LPA) say about a question. `manager` can be a short name like
    "Cedar Point" or the full fund name.

    Returns that manager's most relevant passages, each labelled
    [fund | document | section]. Cite the section in your answer. If the
    passages do not answer the question, reply "Not in the documents."
    If the DDQ and LPA disagree, flag it: the LPA is legally binding.
    """
    started = time.perf_counter()
    resolved, refusal = check_manager(manager)
    if refusal:
        audit("get_manager_answer", {"manager": manager, "question": question},
              [], 3, started, denied=[manager])
        return refusal
    k = 3
    results = ddq_engine.search(question, top_k=k, fund=resolved)
    audit("get_manager_answer", {"manager": manager, "question": question},
          results, k, started)
    return with_reminder(format_passages(results, k, resolved), bool(results))


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def compare_managers(question: str, manager_a: str, manager_b: str) -> str:
    """Compare two managers on the same question, e.g. fees, carry, GP
    commitment or key-person terms. Searches each manager's documents
    separately and returns their passages side by side.

    Each passage is labelled [fund | document | section]. Build the
    comparison only from these passages, cite each side, and say
    "Not in the documents." for any side whose passages do not answer.
    """
    started = time.perf_counter()
    # 3 per manager, not 2: with the full demo question ("Compare Cedar
    # Point and Maple Ridge on GP commitment"), Fund Overview ranks first,
    # and k=2 dropped Maple Ridge's DDQ, half of the DDQ-LPA conflict.
    k = 3
    sides = []
    all_results = []
    denied = []
    for name in (manager_a, manager_b):
        resolved, refusal = check_manager(name)
        if refusal:
            denied.append(name)
            sides.append(f"=== {name} ===\n{refusal}")
            continue
        results = ddq_engine.search(question, top_k=k, fund=resolved)
        all_results += results
        sides.append(f"=== {resolved} ===\n{format_passages(results, k, resolved)}")
    audit("compare_managers",
          {"question": question, "manager_a": manager_a, "manager_b": manager_b},
          all_results, f"{k} per manager", started, denied=denied)
    return with_reminder("\n\n".join(sides), bool(all_results))


if __name__ == "__main__":
    mcp.run(transport="stdio")
