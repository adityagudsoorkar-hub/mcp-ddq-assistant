"""MCP server for an approved RFP answer library (fictional OCIO firm).

A SEPARATE server from ddq_mcp_server.py, so the DDQ demo's tools are
untouched; it plugs into the same client as a second entry.

Two READ-ONLY tools:
  find_approved_answer  new question -> top 3 approved answers, verbatim
  get_approved_answer   answer ID    -> that one approved text, exactly

The rule: approved answers may be CHOSEN, never rewritten. The model picks
an ID (or says there is no approved answer); the text comes from the
library. Same access control (entitlements.json, deny by default) and the
same audit log as the DDQ server.

Run:  DDQ_USER=rfp-writer .venv/bin/python rfp_mcp_server.py
"""
import hashlib
import json
import time
from datetime import datetime, timezone

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

import access
import rfp_engine as rfp

AUDIT_LOG = rfp.HERE / "audit_log.jsonl"
NO_MATCH = "No approved answer: route this question to the subject-matter expert and compliance."

USER = access.current_user()
ALLOWED = bool(access.allowed_managers(USER, [rfp.LIBRARY_NAME]))

if ALLOWED:
    ACCESS_LINE = (f"Acting for user '{USER}', who may use the {rfp.LIBRARY_NAME} "
                   f"({len(rfp.INDEX)} approved answers, version {rfp.LIBRARY_VERSION}). ")
else:
    ACCESS_LINE = ("No permitted user is configured, so every tool will refuse with "
                   "'Access denied'. Say so; never write an answer yourself. ")

mcp = MCPServer(
    name="rfp-approved-answers",
    instructions=(
        "Tools for answering RFP and DDQ questions from a library of "
        "compliance-approved answers (a fictional OCIO firm). " + ACCESS_LINE +
        "Approved answers may be chosen, never rewritten. For each question: call "
        "find_approved_answer, decide which candidate truly answers it, then call "
        "get_approved_answer with that ID and reproduce the returned text exactly, "
        "word for word, with its ID. Never edit, shorten, merge or add to an approved "
        f"answer. If no candidate answers the question, reply: '{NO_MATCH}' "
        "If an answer is marked REVIEW OVERDUE, show it but say it must be re-approved "
        "before it is sent. If a tool says 'Access denied', tell the user plainly."
    ),
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                            idempotentHint=True, openWorldHint=False)


def denial():
    if not USER:
        return ("Access denied: no user is configured for this server (DDQ_USER is "
                "not set). Tell the user you cannot access the approved answer library.")
    return (f"Access denied: user '{USER}' is not entitled to the {rfp.LIBRARY_NAME}. "
            "Tell the user plainly; do not write an answer yourself.")


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def audit(tool, args, returned, started, denied=False, scores=None):
    """One line per call: who, what, which approved answers were served
    (IDs plus a hash of each exact text, so any later edit is provable),
    the library version and the latency."""
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "server": "rfp",
        "user": USER,
        "tool": tool,
        "args": args,
        "denied": ["RFP Library"] if denied else [],
        "returned": [r["id"] for r in returned],
        "answer_sha": [sha(r["answer"]) for r in returned],
        "scores": scores or [],
        "library_version": rfp.LIBRARY_VERSION,
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }
    with AUDIT_LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def label(r):
    flag = "  ** REVIEW OVERDUE: re-approve before sending **" if rfp.overdue(r) else ""
    return (f"[{r['id']} | {r['category']} | approved {r['approved_on']} | "
            f"review by {r['review_by']} | owner {r['owner']}]{flag}")


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def find_approved_answer(question: str) -> str:
    """Find compliance-approved answers for an RFP or DDQ question. The
    question can be worded differently from the library: it is matched by
    meaning against every way each approved question has been asked, and
    against the answer itself.

    Returns the top 3 candidates, each with its ID and approval details.
    Ranking is by similarity, NOT by whether a candidate answers the
    question: decide that yourself. If one does, call get_approved_answer
    with its ID. If none does, say "No approved answer: route this question
    to the subject-matter expert and compliance." Never write your own
    answer or combine candidates.
    """
    started = time.perf_counter()
    if not ALLOWED:
        audit("find_approved_answer", {"question": question}, [], started, denied=True)
        return denial()
    results = rfp.match(question, top_k=3)
    audit("find_approved_answer", {"question": question}, results, started,
          scores=[r["score"] for r in results])
    blocks = [
        f"{label(r)} (similarity {r['score']}, best match on its {r['matched_on']})\n"
        f"Library question: {r['question']}\n"
        f"Approved answer:\n<<<\n{r['answer']}\n>>>"
        for r in results
    ]
    return (f"(Top 3 of {len(rfp.INDEX)} approved answers, library version "
            f"{rfp.LIBRARY_VERSION}.)\n\n" + "\n\n".join(blocks))


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def get_approved_answer(answer_id: str) -> str:
    """Return ONE approved answer, exactly as compliance approved it, by its
    ID (e.g. "OCIO-07"). Use this after choosing a candidate from
    find_approved_answer. Reproduce the text between <<< and >>> word for
    word, with its ID. Do not edit, shorten or add to it.
    """
    started = time.perf_counter()
    if not ALLOWED:
        audit("get_approved_answer", {"answer_id": answer_id}, [], started, denied=True)
        return denial()
    entry = rfp.BY_ID.get(answer_id.strip().upper())
    if entry is None:
        audit("get_approved_answer", {"answer_id": answer_id}, [], started)
        return (f"Unknown answer ID '{answer_id}'. IDs run from "
                f"{min(rfp.BY_ID)} to {max(rfp.BY_ID)}.")
    audit("get_approved_answer", {"answer_id": answer_id}, [entry], started)
    return f"{label(entry)}\n<<<\n{entry['answer']}\n>>>"


if __name__ == "__main__":
    mcp.run(transport="stdio")
