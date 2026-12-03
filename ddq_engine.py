"""Search engine over the fund documents.

Loads every fund document, splits it into labelled chunks, embeds them
locally with Ollama (cached on disk), and exposes search(). It never
calls an LLM: it only finds and labels passages.
"""
import hashlib
import json
import math
import sys
from pathlib import Path

import ollama

# Paths are resolved from this file's folder, not the current directory,
# because Claude Desktop launches the MCP server from somewhere else.
HERE = Path(__file__).resolve().parent
CACHE_PATH = HERE / "embeddings_cache.json"
EMBED_MODEL = "nomic-embed-text"

# Every document, with its labels written out explicitly (no guessing).
DOCUMENTS = [
    {"path": "fund_ddq.txt", "manager": "Cedar Point",
     "fund": "Cedar Point Growth Equity Fund III", "doc": "DDQ"},
    {"path": "cedar_point_lpa.txt", "manager": "Cedar Point",
     "fund": "Cedar Point Growth Equity Fund III", "doc": "LPA"},
    {"path": "maple_ridge_ddq.txt", "manager": "Maple Ridge",
     "fund": "Maple Ridge Buyout Fund IV", "doc": "DDQ"},
    {"path": "maple_ridge_lpa.txt", "manager": "Maple Ridge",
     "fund": "Maple Ridge Buyout Fund IV", "doc": "LPA"},
]


def log(msg):
    # Log to stderr: an MCP server's stdout is reserved for JSON-RPC
    # messages, so a stray print() there would break the connection.
    print(msg, file=sys.stderr)


def is_section(first_line):
    # DDQ sections start "1. FUND OVERVIEW"; LPA sections "SECTION 3.2 ...".
    head = first_line.split(" ")[0]
    return head.rstrip(".").isdigit() or first_line.startswith("SECTION ")


def load_chunks():
    """Split each document on blank lines; keep only real sections."""
    chunks = []
    for meta in DOCUMENTS:
        text = (HERE / meta["path"]).read_text()
        for block in text.split("\n\n"):
            block = block.strip()
            if not block:
                continue
            first_line = block.splitlines()[0]
            if not is_section(first_line):
                continue  # skip title lines like "SAMPLE DOCUMENT ..."
            chunks.append({
                "id": chunk_key(block)[:12],
                "manager": meta["manager"],
                "fund": meta["fund"],
                "doc": meta["doc"],
                "section": first_line.title(),
                "text": block,
            })
    return chunks


def chunk_key(text):
    # A fingerprint of the model + exact text. If a document is edited,
    # only the changed chunks get a new key and are re-embedded.
    return hashlib.sha256(f"{EMBED_MODEL}\n{text}".encode()).hexdigest()


def embed(text):
    return ollama.embeddings(model=EMBED_MODEL, prompt=text)["embedding"]


def build_index(chunks):
    """Attach a vector to each chunk, reusing the disk cache where possible."""
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    fresh = {}
    new_count = 0
    for chunk in chunks:
        key = chunk_key(chunk["text"])
        if key not in cache:
            cache[key] = embed(chunk["text"])
            new_count += 1
        chunk["vector"] = cache[key]
        fresh[key] = cache[key]
    # Write back only current chunks, so deleted text doesn't linger.
    if new_count or len(fresh) != len(cache):
        CACHE_PATH.write_text(json.dumps(fresh))
    log(f"ddq_engine: {len(chunks)} chunks indexed ({new_count} newly embedded)")
    return chunks


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb)


INDEX = build_index(load_chunks())
MANAGERS = sorted({c["manager"] for c in INDEX})

# One fingerprint for the whole indexed corpus. It changes whenever any
# document text changes, so each audit-log line says which version it saw.
CORPUS_VERSION = hashlib.sha256(
    "".join(c["id"] for c in INDEX).encode()).hexdigest()[:12]


def coverage(manager):
    """Which documents are indexed for a manager, e.g. ['DDQ', 'LPA'].
    Lets the model tell "not in the corpus" apart from "not retrieved"."""
    docs = []
    for c in INDEX:
        if c["manager"] == manager and c["doc"] not in docs:
            docs.append(c["doc"])
    return docs


def section_count(manager=None):
    return sum(1 for c in INDEX if manager is None or c["manager"] == manager)


def match_manager(name):
    """Map 'maple ridge' or 'Maple Ridge Buyout Fund IV' to 'Maple Ridge'.
    Returns None if no manager matches."""
    name = name.strip().lower()
    for c in INDEX:
        if name in (c["manager"].lower(), c["fund"].lower()) or c["manager"].lower() in name:
            return c["manager"]
    return None


def search(question, top_k=3, fund=None, managers=None):
    """Return the top_k passages most similar in meaning to the question.

    fund: optional manager or fund name to restrict the search to.
    managers: optional list of managers the caller may see; passages from
    any other manager are never scored or returned (access control).
    Each result: {fund, doc, section, text, score}.
    """
    candidates = INDEX
    if fund is not None:
        manager = match_manager(fund)
        if manager is None:
            return []
        candidates = [c for c in INDEX if c["manager"] == manager]
    if managers is not None:
        candidates = [c for c in candidates if c["manager"] in managers]
    if not candidates:
        return []

    qvec = embed(question)
    scored = sorted(
        ((cosine(qvec, c["vector"]), c) for c in candidates),
        key=lambda pair: pair[0],
        reverse=True,
    )
    return [
        {"id": c["id"], "fund": c["fund"], "doc": c["doc"], "section": c["section"],
         "text": c["text"], "score": round(s, 3)}
        for s, c in scored[:top_k]
    ]


if __name__ == "__main__":
    # Quick self-test: run the demo questions and show what comes back.
    tests = [
        ("What's the management fee after the investment period?", "Cedar Point"),
        ("How much of its own money does the GP commit?", "Maple Ridge"),
        ("GP commitment", None),
        ("What is the fund's ESG policy?", None),
    ]
    for question, fund in tests:
        print(f"\nQ: {question}  [fund={fund}]")
        for r in search(question, fund=fund):
            print(f"  {r['score']:.3f}  {r['fund']} | {r['doc']} | {r['section']}")
