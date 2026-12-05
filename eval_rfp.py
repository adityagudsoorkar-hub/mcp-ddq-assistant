"""Regression eval for the approved RFP answer library and its MCP server.

No LLM, no API key: checks only what the tools return. Run after any
change to rfp_library.json, the engine or the embedding model:

    .venv/bin/python eval_rfp.py      (Ollama must be running)
"""
import os
import re
import sys

os.environ["DDQ_USER"] = "rfp-writer"   # the server reads this at import
import access                            # noqa: E402
import rfp_engine as rfp                 # noqa: E402
import rfp_mcp_server as server          # noqa: E402

server.audit = lambda *a, **k: None      # keep eval calls out of the audit log

# New wordings, none of them in the library. The right ID must rank first.
PARAPHRASES = [
    ("What steps do you take to ensure there is enough cash to pay pensions when markets fall?", "OCIO-07"),
    ("Please explain your criteria for hiring third-party asset managers.", "OCIO-09"),
    ("When would you replace one of the underlying managers?", "OCIO-10"),
    ("Is your organization a signatory to PRI, and how do you consider sustainability?", "OCIO-11"),
    ("Who votes the shares held in our portfolio?", "OCIO-12"),
    ("Explain how you get paid and whether you receive revenue from managers.", "OCIO-13"),
    ("Is the firm independently owned?", "OCIO-03"),
    ("How much money do you oversee for outsourced clients?", "OCIO-02"),
    ("Can we cancel the mandate, and with how much notice?", "OCIO-18"),
    ("Are your returns verified against an industry standard?", "OCIO-16"),
    ("How do you protect against ransomware and data breaches?", "OCIO-19"),
    ("Will you act as a fiduciary for our plan?", "OCIO-17"),
]

# Topics the library must NOT cover, so "No approved answer" is correct.
ABSENT = [
    ("Cryptocurrency", r"crypto|bitcoin|digital asset"),
    ("DC recordkeeping", r"record-?keep|defined contribution"),
    ("Diversity statistics", r"diversity|equity and inclusion|\bDEI\b"),
]

ACCESS = [("rfp-writer", True), ("lead-analyst", True),
          ("analyst-cedar", False), ("intern", False), (None, False)]


def main():
    failures = 0
    print(f"Library {rfp.LIBRARY_VERSION}: {len(rfp.INDEX)} approved answers")

    print("\nNew wording must find the right approved answer (top 1)")
    gaps = []
    for q, want in PARAPHRASES:
        res = rfp.match(q, top_k=3)
        ok = res[0]["id"] == want
        failures += not ok
        gaps.append(res[0]["score"] - res[1]["score"] if ok else 0)
        print(f"  {'PASS' if ok else 'FAIL'}  want {want}  got {res[0]['id']} {res[0]['score']}"
              f"  (next {res[1]['id']} {res[1]['score']})  {q[:55]}")
    print(f"  average lead over the runner-up: {sum(gaps)/len(gaps):+.3f}")

    print("\nMust be absent from the library (correct answer: 'No approved answer')")
    for topic, pattern in ABSENT:
        found = [e["id"] for e in rfp.INDEX
                 if re.search(pattern, " ".join(e["match_texts"]), re.I)]
        failures += bool(found)
        print(f"  {'PASS' if not found else 'FAIL'}  {topic}" + (f"  found in {found}" if found else ""))

    print("\nThe tools return approved text exactly")
    for e in rfp.INDEX:
        out = server.get_approved_answer(e["id"])
        if f"<<<\n{e['answer']}\n>>>" not in out:
            failures += 1
            print(f"  FAIL  {e['id']} text differs")
    out = server.find_approved_answer(PARAPHRASES[0][0])
    complete = f"<<<\n{rfp.BY_ID['OCIO-07']['answer']}\n>>>" in out
    failures += not complete
    print(f"  {'PASS' if complete else 'FAIL'}  get_approved_answer: all {len(rfp.INDEX)} answers verbatim"
          if complete else "  FAIL  find_approved_answer cut an answer short")
    print(f"  {'PASS' if complete else 'FAIL'}  find_approved_answer returns whole answers, not fragments")
    unknown = "Unknown answer ID" in server.get_approved_answer("OCIO-99")
    failures += not unknown
    print(f"  {'PASS' if unknown else 'FAIL'}  unknown ID is refused, not guessed")

    print("\nReview dates")
    stale = sorted(e["id"] for e in rfp.INDEX if rfp.overdue(e))
    ok = "OCIO-02" in stale and "OVERDUE" in server.get_approved_answer("OCIO-02")
    failures += not ok
    print(f"  {'PASS' if ok else 'FAIL'}  overdue answers flagged: {', '.join(stale) or 'none'}")

    print("\nAccess control (deny by default)")
    for user, want in ACCESS:
        got = bool(access.allowed_managers(user, [rfp.LIBRARY_NAME]))
        ok = got == want
        failures += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {str(user):14} {'may use' if got else 'refused'}")

    print(f"\n{'All checks passed.' if not failures else f'{failures} check(s) failed.'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
