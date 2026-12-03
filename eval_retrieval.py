"""Retrieval and access regression eval: the questions from the 2026-12-03
test run, plus per-user access checks.

Checks only what the tools return (no LLM, no API key), so it is fast,
free and repeatable. Run it after any change to documents, chunking,
the embedding model or k:

    .venv/bin/python eval_retrieval.py      (Ollama must be running)

Each case says which section must appear in the top k. "Negative" cases
check the corpus really has nothing on the topic, so "Not in the
documents." is the correct answer. "Known gap" cases are expected to
fail today; they are tracked so a fix (e.g. hybrid search) shows up.
"""
import re
import sys

import access
import ddq_engine as e

# (id, question, manager or None, k, section that must be in the top k)
POSITIVE = [
    ("Q1 fee after investment period", "What's Cedar Point's management fee after the investment period?",
     "Cedar Point", 3, "DDQ | 2. Fees And Carried Interest"),
    ("Q4 GP commitment, Cedar Point", "general partner commitment amount and percentage of fund size",
     "Cedar Point", 3, "DDQ | 2. Fees And Carried Interest"),
    ("Q4 GP commitment, Maple Ridge LPA", "general partner commitment amount and percentage of fund size",
     "Maple Ridge", 3, "LPA | Section 3.2 General Partner Commitment"),
    # The demo's exact Q2 wording, as the model may pass it straight through.
    # Both halves of Maple Ridge's DDQ-LPA conflict must come back (k=3,
    # as in compare_managers), or the model can't flag it.
    ("Demo Q2 exact, Maple Ridge DDQ", "Compare Cedar Point and Maple Ridge on GP commitment.",
     "Maple Ridge", 3, "DDQ | 2. Fees And Carried Interest"),
    ("Demo Q2 exact, Maple Ridge LPA", "Compare Cedar Point and Maple Ridge on GP commitment.",
     "Maple Ridge", 3, "LPA | Section 3.2 General Partner Commitment"),
    ("Q6 lead partner leaves", "What happens if Maple Ridge's lead partner leaves?",
     "Maple Ridge", 3, "LPA | Section 10.4 Key Person Event"),
    ("Q6 key person, DDQ side", "Who are the key persons and what triggers a key person event?",
     "Maple Ridge", 3, "DDQ | 3. Key Persons"),
    ("Cedar Point LPA fee", "What's Cedar Point's management fee after the investment period?",
     "Cedar Point", 3, "LPA | Section 4.1 Management Fee"),
    ("Cedar Point LPA GP commitment", "general partner commitment amount and percentage of fund size",
     "Cedar Point", 3, "LPA | Section 3.2 General Partner Commitment"),
    ("Cedar Point key person remedies", "What happens after a key person event? Can LPs vote to reinstate?",
     "Cedar Point", 3, "LPA | Section 10.4 Key Person Event"),
]

# (id, topic, manager or None for all, regex that must match NO indexed section)
NEGATIVE = [
    ("Q5 ESG policy", "ESG", None, r"\bESG\b|environmental|sustainab|responsible invest|\bPRI\b"),
    ("Q6 Maple Ridge key person remedies", "LP vote / cure period after a key person event",
     "Maple Ridge", r"cure period|reinstat|vote to (terminate|continue)"),
]

# Known weak spots of pure semantic search (see deck: "where each one breaks").
KNOWN_GAP = [
    ("skin in the game", "skin in the game",
     "Cedar Point", 3, "DDQ | 2. Fees And Carried Interest"),
]


# Access control (deny by default): (id, DDQ_USER value, managers expected).
ACCESS = [
    ("no user set", None, []),
    ("unknown user", "intern", []),
    ("analyst-cedar", "analyst-cedar", ["Cedar Point"]),
    ("lead-analyst", "lead-analyst", ["Cedar Point", "Maple Ridge"]),
]


def hit(question, manager, k, expected):
    results = e.search(question, top_k=k, fund=manager)
    labels = [f"{r['doc']} | {r['section']}" for r in results]
    return expected in labels, results


def main():
    failures = 0
    print(f"Corpus {e.CORPUS_VERSION}: {len(e.INDEX)} sections; "
          + "; ".join(f"{m}: {', '.join(e.coverage(m))}" for m in e.MANAGERS))

    print("\nMust retrieve")
    for name, q, m, k, want in POSITIVE:
        ok, res = hit(q, m, k, want)
        failures += not ok
        got = ", ".join(f"{r['section'][:28]} {r['score']}" for r in res)
        print(f"  {'PASS' if ok else 'FAIL'}  {name:34} want {want}  |  got {got}")

    print("\nMust be absent from the corpus (correct answer: 'Not in the documents.')")
    for name, topic, manager, pattern in NEGATIVE:
        found = [c["section"] for c in e.INDEX
                 if (manager is None or c["manager"] == manager)
                 and re.search(pattern, c["text"], re.I)]
        failures += bool(found)
        print(f"  {'PASS' if not found else 'FAIL'}  {name:34} {topic}"
              + (f"  found in: {found}" if found else ""))

    print("\nAccess control (deny by default)")
    for name, user, want in ACCESS:
        got = access.allowed_managers(user, e.MANAGERS)
        ok = got == want
        failures += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name:34} may see {got or 'nothing'}")
    # Search must never return a passage from a manager the user can't see,
    # even for a question about that manager.
    leaked = [r["fund"] for r in e.search("Maple Ridge GP commitment and key person",
                                          top_k=6, managers=["Cedar Point"])
              if r["fund"] != "Cedar Point Growth Equity Fund III"]
    failures += bool(leaked)
    print(f"  {'PASS' if not leaked else 'FAIL'}  {'no leak across funds':34} "
          + ("analyst-cedar search returned Cedar Point only" if not leaked else f"leaked: {leaked}"))
    none = e.search("GP commitment", managers=[])
    failures += bool(none)
    print(f"  {'PASS' if not none else 'FAIL'}  {'empty access, empty result':34} "
          f"{len(none)} passages")

    print("\nKnown gaps (expected to fail today; not counted)")
    for name, q, m, k, want in KNOWN_GAP:
        ok, res = hit(q, m, k, want)
        print(f"  {'FIXED' if ok else 'gap  '}  {name:34} want {want}  |  top {res[0]['section'][:28]} {res[0]['score']}")

    print(f"\n{'All checks passed.' if not failures else f'{failures} check(s) failed.'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
