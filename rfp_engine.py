"""Matching engine for an approved RFP answer library.

Different from ddq_engine.py in three ways:
  1. Chunk = one whole approved Q&A pair. Nothing is split, so an answer
     always comes back complete.
  2. What gets embedded = every known wording of the question (main plus
     alternates) AND the answer. A new question is scored against all of
     them and the entry's best score wins. Tested in rfp_match_test.py:
     12/12 right with a 0.10 average gap, vs 10/12 and 0.06 for embedding
     the whole Q&A block.
  3. It returns approved answers to be copied word for word, never text to
     be summarised.

It never calls an LLM. Embeddings come from the same local Ollama model.
"""
import hashlib
import json
import math
import sys
from datetime import date
from pathlib import Path

import ollama

HERE = Path(__file__).resolve().parent
LIBRARY_PATH = HERE / "rfp_library.json"
CACHE_PATH = HERE / "rfp_embeddings_cache.json"
EMBED_MODEL = "nomic-embed-text"
LIBRARY_NAME = "RFP Library"   # the name used in entitlements.json

REQUIRED = ("id", "category", "question", "alt_questions", "answer",
            "owner", "approved_on", "review_by")


def log(msg):
    # stdout is the MCP JSON-RPC channel: log to stderr only.
    print(msg, file=sys.stderr)


def key(text):
    return hashlib.sha256(f"{EMBED_MODEL}\n{text}".encode()).hexdigest()


def embed(text):
    return ollama.embeddings(model=EMBED_MODEL, prompt=text)["embedding"]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def load_library():
    """Load and check the library: every entry complete, IDs unique."""
    data = json.loads(LIBRARY_PATH.read_text())
    entries = data["entries"]
    ids = [e.get("id") for e in entries]
    if len(set(ids)) != len(ids):
        raise ValueError("rfp_library.json: duplicate answer IDs")
    for e in entries:
        missing = [f for f in REQUIRED if not e.get(f) and f != "alt_questions"]
        if missing:
            raise ValueError(f"rfp_library.json: {e.get('id')} is missing {missing}")
    return data, entries


def build_index(entries):
    """Give each entry one vector per question wording plus one for its
    answer, reusing the disk cache for text that hasn't changed."""
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    fresh, new = {}, 0
    for e in entries:
        e["match_texts"] = [e["question"], *e.get("alt_questions", []), e["answer"]]
        e["vectors"] = []
        for text in e["match_texts"]:
            k = key(text)
            if k not in cache:
                cache[k] = embed(text)
                new += 1
            fresh[k] = cache[k]
            e["vectors"].append(cache[k])
    if new or len(fresh) != len(cache):
        CACHE_PATH.write_text(json.dumps(fresh))
    log(f"rfp_engine: {len(entries)} approved answers indexed ({new} texts newly embedded)")
    return entries


LIBRARY, ENTRIES = load_library()
INDEX = build_index(ENTRIES)
BY_ID = {e["id"]: e for e in INDEX}

# Fingerprint of the approved text (IDs, questions, answers, dates). It
# changes whenever compliance changes anything, and each audit line
# records it, so you can prove which approved version was served.
LIBRARY_VERSION = hashlib.sha256(json.dumps(
    [{f: e[f] for f in REQUIRED} for e in INDEX], sort_keys=True).encode()).hexdigest()[:12]


def overdue(entry, today=None):
    """True if the answer is past its review date and needs re-approval."""
    return date.fromisoformat(entry["review_by"]) < (today or date.today())


def match(question, top_k=3):
    """Return the top_k approved entries for a new question.

    Each entry's score is its best match across its question wordings and
    its answer; matched_on says which text won. No cut-off: similarity is
    not relevance, so a person (or the model) decides whether any of them
    truly answers the question.
    """
    qv = embed(question)
    scored = []
    for e in INDEX:
        sims = [cosine(qv, v) for v in e["vectors"]]
        best = max(range(len(sims)), key=sims.__getitem__)
        matched_on = ("answer" if best == len(sims) - 1
                      else "question" if best == 0 else "alternate question")
        scored.append((sims[best], matched_on, e["match_texts"][best], e))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [
        {"id": e["id"], "category": e["category"], "question": e["question"],
         "answer": e["answer"], "owner": e["owner"],
         "approved_on": e["approved_on"], "review_by": e["review_by"],
         "overdue": overdue(e), "score": round(s, 3),
         "matched_on": on, "matched_text": text}
        for s, on, text, e in scored[:top_k]
    ]


if __name__ == "__main__":
    for q in ["How do you make sure there is cash to pay pensions in a crash?",
              "Who votes the shares in our portfolio?",
              "What is your policy on cryptocurrency?"]:
        print(f"\nQ: {q}")
        for r in match(q):
            flag = "  REVIEW OVERDUE" if r["overdue"] else ""
            print(f"  {r['score']:.3f}  {r['id']}  {r['category']}  (on {r['matched_on']}){flag}")
