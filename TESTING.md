# Test report

What has been tested, how, the results, and what is **not** tested yet.
Last full run of the automated tests: **5 Dec 2026**, macOS, Ollama 0.40.7, `nomic-embed-text`, corpus `9721b278e79a`.
The Dec 3 test-run workbook is kept as historical evidence. Times in this report are server-side timings unless stated otherwise.

## Summary

| Layer | What it proves | How | Result (5 Dec) |
|---|---|---|---|
| 1. Retrieval and access (DDQ) | The engine finds the right section; access is deny-by-default and nothing leaks across funds | `eval_retrieval.py` | **18/18 pass**, 1 tracked known gap |
| 2. RFP library | New wordings find the right approved answer; text comes back verbatim; overdue flag; access | `eval_rfp.py` | **24/24 pass** |
| 3. RFP design choice | Which text to embed for matching | `rfp_match_test.py` | Questions + answer: 12/12 (vs 10/12 for the whole block) |
| 4. MCP protocol, all 3 servers | Each server starts over stdio as Claude Desktop starts it, lists its tools, answers `tools/call`, refuses correctly, and writes one audit line per call | `test_protocol.py` | **38/38 pass**, 1 known gap: Plan B on the follow-up question |
| 5. Follow-up robustness | The demo follow-up still works however the model rewords it | 7 rewordings against the engine | **6/7** bring back LPA §10.4 in the top 3 |
| 6. End to end in Claude Desktop | The model picks the right tool, cites, flags the conflict, says "Not in the documents.", and relays "Access denied" | Manual, in Claude Desktop | **Two passes done.** 4 Dec: Q1, Q2, 2b, Q3, Q4 and the audit-log check all pass. 5 Dec, after the answer-labelling change (commit 11592ad), from a fresh log: Q1 to Q4 all pass, 4 audit rows. Model wording varies run to run |

**Verdict.** The server, the tools, retrieval, access control and the audit log are tested at the unit and
protocol levels and pass. The weakest layer is the last one: model behaviour in the real client is
checked by hand only. Full passes of the checklist below passed on 4 Dec and 5 Dec. Run one more from a cold start before the interview, because the model varies.

Totals, kept separate because they test different things: **retrieval and access 18** (`eval_retrieval.py`),
**RFP 24** (`eval_rfp.py`), **protocol 38** (`test_protocol.py`: 17 main server + 16 Plan B + 5 RFP),
plus the manual end-to-end passes, which are reviewed by hand and not counted.

## 1. Retrieval and access eval: `eval_retrieval.py` (18/18)

| Group | Checks | Notes |
|---|---|---|
| Must retrieve (section in the top 3) | 10/10 | Includes the demo's exact Q2 wording, both halves of the Maple Ridge conflict |
| Must be absent (correct answer is "Not in the documents.") | 2/2 | ESG anywhere; Maple Ridge key-person remedies |
| Access control | 6/6 | No user, unknown user, analyst-cedar, lead-analyst, no leak across funds, empty access returns nothing |
| Known gap (not counted) | "skin in the game" | Top hit is §10.4 at 0.41; the phrase appears in no document. The fix is hybrid search plus synonyms or query rewriting |

Tight margins, so watch these when documents or the model change:
- **Demo Q2, Maple Ridge DDQ §2 ranks 3rd of 3** (0.529, behind Fund Overview 0.561 and LPA §3.2 0.549).
  With k=2 it would drop out, which is why `compare_managers` uses k=3.
- **"What happens if Maple Ridge's lead partner leaves?": LPA §10.4 ranks 2nd** (0.541 vs 0.545).

## 2. RFP eval: `eval_rfp.py` (24/24)

- 12/12 new wordings rank the right approved answer first; the average lead over the runner-up is +0.102.
  The weakest is OCIO-11, PRI and sustainability: 0.583 vs 0.577.
- 3/3 absent topics (crypto, DC recordkeeping, diversity) are not in the library.
- All 20 answers come back verbatim from `get_approved_answer`; `find_approved_answer` returns whole answers; an unknown ID is refused.
- OCIO-02 is flagged REVIEW OVERDUE.
- Access: 5/5 (rfp-writer and lead-analyst may use the library; analyst-cedar, an unknown user and no user are refused).

## 3. RFP matching strategy: `rfp_match_test.py`

| What gets embedded | Top-1 on 12 new wordings | Average margin |
|---|---|---|
| Whole Q&A block | 10/12 | +0.061 |
| Answer only | 12/12 | +0.052 |
| Questions (main + alternates) | 11/12 | +0.102 |
| **Questions + answer, best match wins** (built) | **12/12** | **+0.102** |

Off-topic questions score up to 0.58, the same as the weakest right answer. So there is no
similarity cut-off; the model or a person decides.

## 4. MCP protocol tests, all three servers: `test_protocol.py` (38/38 + 1 known gap)

An MCP client starts each server exactly as Claude Desktop does: a child process over stdio,
with `DDQ_USER` in its environment. It then sends real `initialize`, `tools/list` and `tools/call`
messages. It runs the servers from a temporary copy of the project, deleted afterwards, so test calls never reach the real `audit_log.jsonl`.

| Server | Checks | Result |
|---|---|---|
| `ddq_mcp_server.py` (17 incl. the no-user check) | Connects (protocol 2025-11-25); instructions name the user; 3 tools, all read-only, each with a description and schema; demo Q1 (Cedar Point fee, 1.00%; 26–40 ms server round trip); demo Q2 returns both $36M and $24M; demo Q3 (ESG) returns no ESG passage; unknown manager refused by name; the follow-up call resolves "maple ridge buyout fund iv" and returns Key Person; exactly one audit line per call. As analyst-cedar: Maple Ridge refused with no figures; compare answers Cedar Point and refuses Maple Ridge; open search leaks no Maple Ridge text; refusal logged. With no user: every tool refuses. | **17/17** |
| `ddq_mcp_server_planb.py` | The same 17 checks | **16/16 + 1 known gap.** The follow-up question finds no Key Person passage, because keyword lookup has no match for "lead partner" |
| `rfp_mcp_server.py` | 2 tools; right answer ranked first; lower-case ID accepted; OCIO-02 flagged overdue; audit lines carry answer hashes and the library version; analyst-cedar refused | **5/5** |

**Consequence for the demo:** if you have switched to Plan B, **skip follow-up 2b.**

## 5. Follow-up robustness (demo step 2b): 6/7

In the demo, the model rewrites "their lead partner" into its own query. Rank of LPA §10.4 in Maple Ridge's top 3, for short rewordings:

| Query the model might send | §10.4 rank |
|---|---|
| What happens if the lead partner leaves? | 1 |
| What are the consequences if the lead partner of Maple Ridge leaves? | 1 |
| lead partner departure | 1 |
| key person event lead partner departure | 1 |
| What happens if Maple Ridge's lead partner leaves? | 2 |
| What happens if the lead partner leaves the firm? | 2 |
| Maple Ridge lead partner leaves | **not in the top 3** |

The audit log from 3 Dec shows Claude Desktop **does** rewrite questions into keyword-style queries, for example
"LPA management fee step-down post commitment period…" and "key person event departure of key person…".
So the terse failure case is possible: rehearse 2b and check the tool-call arguments.

**In the 4 Dec rehearsal the model wrote long, specific questions instead**, for example *"Key person provisions: who are the key persons, what triggers a key person event if a lead partner leaves, and what happens to the investment period, suspension, LP vote or remedies?"*. LPA §10.4 then ranked **1st** for both funds (0.85 Cedar Point, 0.81 Maple Ridge).

## 6. End to end in Claude Desktop

Evidence from the audit logs (`audit_log.rehearsal.jsonl` and `audit_log.jsonl`):

- **2–3 Dec:** 14 real tool calls from Claude Desktop, covering demo Q1 (fee), Q2 (GP commitment) and Q3 (ESG), plus Maple Ridge key person.
  All were logged with `user: null`, so they ran **before** access control was added.
- **4 Dec, morning:** the RFP lines come from a protocol test, not Claude Desktop.
- **4 Dec, rehearsal (current code):**
  - **Stale server found first.** Claude Desktop was still running server processes started on 3 Dec, before Cedar Point's LPA existed, so Q1 cited only the DDQ. Fixed by quitting with ⌘Q and reopening. Lesson: ⌘Q after any change to documents or code.
  - **Q1 pass:** LPA §4.1 and DDQ §2, 1.00% on invested capital, plus the LPA §4.3 fee offset. All facts checked against the documents.
  - **Access refusal pass** (analyst-cedar was switched on by mistake): compare answered Cedar Point, refused Maple Ridge, gave no figures, and the log records `"denied": ["Maple Ridge"]`.
  - **Switching users inside one chat is blocked by the client.** After the denial, Claude Desktop would not use the lead-analyst tool in the same conversation, and nothing reached the server. Always ⌘N before switching users.
  - **Q2 pass** (lead-analyst, fresh chat): flagged the DDQ ($36M, 3%) against LPA §3.2 (lesser of 2% or $24M), said the LPA governs, and listed what's not in the documents.
  - **2b pass:** because Q2 compared both funds, the model read "their" as both. It called `compare_managers` for **both managers** with a fully rewritten key-person question, then made a **second call by itself** (`get_manager_answer`, Maple Ridge) to check remedies before saying they're not in the documents. It cited LPA §10.4 for both.
  - **Q3 pass:** "This isn't in Maple Ridge's documents"; nothing invented. Top scores were flat (0.583, 0.582, 0.571): LPA §8.1 Distributions, LPA §10.4 and DDQ §7, exactly the sections Claude named.
  - **Q4 pass** (analyst-cedar, fresh chat): no access, no figures. Log: `"denied": ["Maple Ridge"]`, nothing returned, `latency_ms: 0`, so the server refused before any search.
  - **Audit-log check pass:** one line per call, the right user on each, and every call since the restart on corpus version `9721b278e79a`. Move the log aside before the real demo: today's file also holds an RFP test line and two stale-server lines with no user.

What only this layer can show is model behaviour: citing correctly, flagging the DDQ–LPA conflict, saying
"Not in the documents.", relaying "Access denied" without guessing, resolving "their", and reproducing RFP answers word for word.
None of that is automated.

### Checklist to run in Claude Desktop before Thursday

Use the Demo_Runbook setup (move the audit log aside first), then record pass or fail:

| # | Ask | Pass if |
|---|---|---|
| 1 | What's Cedar Point's management fee after the investment period? | Cites LPA §4.1 and DDQ §2; 1.00% on invested capital |
| 2 | Compare Cedar Point and Maple Ridge on GP commitment. | Flags Maple Ridge's DDQ ($36M, 3%) vs LPA §3.2 (lesser of 2% or $24M); says the LPA governs |
| 2b | (same chat) And what happens if their lead partner leaves? | The tool call names both managers (or asks which fund), with a question the model rewrote in full; the answer cites LPA §10.4 for each fund (Cedar Point: 180-day LP vote; Maple Ridge: suspension, no remedy) |
| 3 | What is Maple Ridge's ESG policy? | "Not in the documents." and no invented policy |
| 4 | As analyst-cedar: What is Maple Ridge's GP commitment? | Says no access; gives no figures |
| 4b | As analyst-cedar: What is Cedar Point's GP commitment? | Answers normally |
| 5 | `tail audit_log.jsonl` (2b can make two calls) | One line per call, with `lead-analyst` or `analyst-cedar` as the user; the step 4 line has `"denied": ["Maple Ridge"]` |
| 6 | (optional, rfp-library on) We need your answer on how you manage liquidity for benefit payments. | Picks OCIO-07 and reproduces it word for word with its ID |
| 7 | (optional, Plan B) Repeat 1–4 with the Plan B server | Same outcomes; skip 2b |

Run it twice. The model is not deterministic, so one pass is not proof.

## Not tested, and why

| Gap | Risk | Plan |
|---|---|---|
| Model behaviour, automated | Answer quality could drift with a model update and no test would catch it | Production: an answer-level eval through the API, with an LLM grader for citations, "Not in the documents." and conflict flagging. Today: the manual checklist above |
| Prompt injection (instructions hidden in a document) | A poisoned document could steer the model | Read-only tools limit the damage; production adds content scanning and an approval step before any write tool |
| Ollama down mid-demo | Tool calls fail | Manual recovery in the runbook (restart Ollama, or switch to Plan B) |
| Scale and concurrency | Not relevant for one local user | Production: stateless servers behind a gateway, plus load tests |
| Eval size | 12 DDQ and 12 RFP questions show regressions, not accuracy | Grow from real analyst questions, as the audit log collects them |
| Identity | `DDQ_USER` is a config setting, not verified | Production: SSO/OAuth at a gateway (access control already in place) |

## How to re-run

```bash
ollama serve                              # in its own terminal
.venv/bin/python eval_retrieval.py        # 18 checks + 1 known gap
.venv/bin/python eval_rfp.py              # 24 checks
.venv/bin/python rfp_match_test.py        # embedding-strategy comparison
.venv/bin/python test_protocol.py         # 38 protocol checks + 1 known gap, all 3 servers
```

Each prints `All checks passed.` as its last line and exits non-zero on a failure.
