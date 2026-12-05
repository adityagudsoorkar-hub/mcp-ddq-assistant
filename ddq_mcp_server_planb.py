"""PLAN B: the same three READ-ONLY tools, over a small JSON of fund terms.

No embeddings, no Ollama, no ddq_engine import: if the main server fails
on demo day, point Claude Desktop at this file instead. Questions are
matched to topics by keywords, so it only answers what the JSON covers.

Run:  DDQ_USER=lead-analyst .venv/bin/python ddq_mcp_server_planb.py
      (same per-user access rules as the main server: see access.py)
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

import access

HERE = Path(__file__).resolve().parent
DATA = json.loads((HERE / "fund_terms.json").read_text())
TOPICS = DATA["topics"]
MANAGERS = DATA["managers"]
AUDIT_LOG = HERE / "audit_log.jsonl"

# Same deny-by-default access control as the main server.
USER = access.current_user()
ALLOWED = access.allowed_managers(USER, list(MANAGERS))
if ALLOWED:
    ACCESS_LINE = f"Acting for user '{USER}', who may see: {', '.join(ALLOWED)}. "
else:
    ACCESS_LINE = ("No permitted user is configured, so every tool will refuse "
                   "with 'Access denied'. Say so; never answer from memory. ")

NOT_FOUND = ("No matching terms in the fund data. "
             "Reply 'Not in the documents.' rather than guessing.")

mcp = MCPServer(
    name="ddq-due-diligence",
    instructions=(
        "Tools for LP manager due diligence over fictional fund DDQs and LPAs "
        "(Plan B: structured fund terms). "
        + ACCESS_LINE +
        "If a tool says 'Access denied', tell the user plainly they lack access. "
        "Answer only from what the tools return, cite fund, document and "
        "section for every fact, and if nothing relevant comes back, say "
        "'Not in the documents.' If a fund's DDQ and LPA disagree, point it "
        "out: the LPA is the binding legal document. "
        "Label every sentence: facts from the documents end with their "
        "citation [fund | document | section]; conclusions you work out from "
        "cited facts start with 'Inference:'; anything from outside the "
        "documents goes in a final section headed 'General knowledge (not "
        "from the documents)', or is left out. Never mix general knowledge "
        "into a cited sentence."
    ),
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                            idempotentHint=True, openWorldHint=False)


def match_topics(question, limit=2):
    """Score each topic by how many of its keywords appear in the question
    (whole words, plural allowed). Return the best `limit` topics with
    at least one hit."""
    q = question.lower()
    scored = []
    for topic, info in TOPICS.items():
        hits = sum(1 for kw in info["keywords"]
                   if re.search(r"\b" + re.escape(kw) + r"s?\b", q))
        if hits:
            scored.append((hits, topic))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [topic for _, topic in scored[:limit]]


def match_manager(name):
    """Map 'maple ridge' or 'Maple Ridge Buyout Fund IV' to 'Maple Ridge'."""
    name = name.strip().lower()
    for manager, info in MANAGERS.items():
        if name in (manager.lower(), info["fund"].lower()) or manager.lower() in name:
            return manager
    return None


def lookup(manager, topics):
    """All cited entries a manager has for the given topics."""
    info = MANAGERS[manager]
    return [
        {"fund": info["fund"], "doc": e["doc"], "section": e["section"],
         "topic": TOPICS[t]["label"], "text": e["text"]}
        for t in topics
        for e in info["terms"].get(t, [])
    ]


# Appended to every tool result that carries evidence: models follow a rule
# placed next to the passages more reliably than one read at startup.
REMINDER = ("\n\n---\nWhen answering: end every fact with its citation; start "
            "conclusions you work out from cited facts with 'Inference:'; put "
            "anything not from these passages under 'General knowledge (not from "
            "the documents)', or leave it out.")


def with_reminder(text, has_evidence):
    return text + REMINDER if has_evidence else text


def format_entries(entries):
    if not entries:
        return NOT_FOUND
    return "\n\n".join(
        f"[{e['fund']} | {e['doc']} | {e['section']}] (topic: {e['topic']})\n{e['text']}"
        for e in entries
    )


def audit(tool, args, entries, denied=None):
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "server": "plan_b",
        "user": USER,
        "tool": tool,
        "args": args,
        "denied": denied or [],
        "returned": [f"{e['fund']} | {e['doc']} | {e['section']}" for e in entries],
    }
    with AUDIT_LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def unknown_manager(name):
    return f"Unknown manager '{name}'. Managers you can access: {', '.join(ALLOWED) or 'none'}."


def check_manager(name):
    """Resolve a manager name and check this user may see it.
    Returns (manager, None) if allowed, or (None, message) if not."""
    if not ALLOWED:
        return None, access.denial(USER)
    resolved = match_manager(name)
    if resolved is None:
        return None, unknown_manager(name)
    if resolved not in ALLOWED:
        return None, access.denial(USER, resolved)
    return resolved, None


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def search_documents(question: str) -> str:
    """Search ALL managers' fund terms (from their DDQs and LPAs) for a
    question. Use this when no specific manager is named.

    Returns matching terms, each labelled [fund | document | section].
    If nothing matches, say "Not in the documents." rather than guessing.
    """
    if not ALLOWED:
        audit("search_documents", {"question": question}, [], denied=["all"])
        return access.denial(USER)
    topics = match_topics(question)
    entries = [e for m in ALLOWED for e in lookup(m, topics)]
    audit("search_documents", {"question": question}, entries)
    hidden = [m for m in MANAGERS if m not in ALLOWED]
    note = (f"(Not searched, no access for user '{USER}': {', '.join(hidden)}. "
            "If the question is about them, say the user lacks access.)\n\n") if hidden else ""
    return with_reminder(note + format_entries(entries), bool(entries))


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def get_manager_answer(manager: str, question: str) -> str:
    """Find what ONE manager's documents (its DDQ and, where available, its
    LPA) say about a question. `manager` can be a short name like
    "Cedar Point" or the full fund name.

    Returns that manager's matching terms, each labelled
    [fund | document | section]. Cite the section in your answer. If
    nothing matches, reply "Not in the documents." If the DDQ and LPA
    disagree, flag it: the LPA is legally binding.
    """
    resolved, refusal = check_manager(manager)
    if refusal:
        audit("get_manager_answer", {"manager": manager, "question": question},
              [], denied=[manager])
        return refusal
    entries = lookup(resolved, match_topics(question))
    audit("get_manager_answer", {"manager": manager, "question": question}, entries)
    return with_reminder(format_entries(entries), bool(entries))


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def compare_managers(question: str, manager_a: str, manager_b: str) -> str:
    """Compare two managers on the same question, e.g. fees, carry, GP
    commitment or key-person terms. Returns each manager's matching terms
    side by side.

    Each entry is labelled [fund | document | section]. Build the
    comparison only from these entries, cite each side, and say
    "Not in the documents." for any side with no match.
    """
    topics = match_topics(question)
    sides, all_entries, denied = [], [], []
    for name in (manager_a, manager_b):
        resolved, refusal = check_manager(name)
        if refusal:
            denied.append(name)
            sides.append(f"=== {name} ===\n{refusal}")
            continue
        entries = lookup(resolved, topics)
        all_entries += entries
        sides.append(f"=== {resolved} ===\n{format_entries(entries)}")
    audit("compare_managers",
          {"question": question, "manager_a": manager_a, "manager_b": manager_b},
          all_entries, denied=denied)
    return with_reminder("\n\n".join(sides), bool(all_entries))


if __name__ == "__main__":
    mcp.run(transport="stdio")
