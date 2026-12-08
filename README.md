# DDQ due-diligence MCP server

A small [Model Context Protocol](https://modelcontextprotocol.io) server that lets
Claude answer LP due-diligence questions over fund documents, with a citation for
every fact, per-user access control and an audit log of every call.

**Why it matters.** Before an institutional investor commits to a private fund, analysts
check the manager's due-diligence questionnaire (DDQ, the manager's own answers) against
the limited partnership agreement (LPA, the binding legal terms). Doing that by hand means
searching long documents for each answer, and a mismatch between the two is easy to miss.
This server lets an AI assistant find the relevant passages, cite them, and flag conflicts,
while a person still checks every answer.

**All fund data here is fictional**: two made-up managers, Cedar Point Growth
Equity Fund III and Maple Ridge Buyout Fund IV, each with a DDQ (the manager's
questionnaire answers) and an LPA (the binding legal agreement).

One inconsistency is planted on purpose: Maple Ridge's DDQ says the GP commits
**$36 million (3%)**, while its LPA §3.2 says **the lesser of 2% or $24 million**.
A good assistant should flag it and say the LPA governs.

## How it works

```
Claude Desktop ──stdio (JSON-RPC)──> ddq_mcp_server.py ──> ddq_engine.py ──> Ollama (local embeddings)
   (the model reasons)               3 read-only tools      search + citations    nomic-embed-text
                                     access control         embeddings cache
                                     audit log
```

- **The tools retrieve; the model decides.** The server never calls an LLM. It
  returns cited passages; Claude decides what they mean, and says "Not in the
  documents." when they don't answer.
- **Search and logging run locally; the model does not.** Documents, embeddings,
  the index and the audit log stay on your machine (Ollama computes the embeddings).
  The host (Claude Desktop) sends the conversation, including each question and the
  passages a tool returns, to the cloud model. The server log records the configured
  user, tool arguments, returned section IDs, scores and corpus version; it cannot see
  the full host payload or the final answer.
- **Read-only.** All three tools are marked read-only, non-destructive and
  idempotent in their MCP annotations.

### The three tools

| Tool | Inputs | Returns |
|---|---|---|
| `search_documents` | question | Top 4 passages across every fund the user may see |
| `get_manager_answer` | manager, question | Top 3 passages from one manager's DDQ and LPA |
| `compare_managers` | question, manager_a, manager_b | Top 3 per manager, side by side |

Every passage is labelled `[fund | document | section]` with its similarity
score, and every result says which documents were searched, so the model can
tell "not in the documents" apart from "not retrieved".

## Setup (macOS)

Requires Python 3.12 or later (tested on 3.12, 3.14 and 3.15) and Ollama.

1. **Install Ollama** from [ollama.com](https://ollama.com), then:
   ```bash
   ollama serve                    # leave this running in its own terminal
   ollama pull nomic-embed-text    # in another terminal, once
   ```
2. **Create the Python environment** in the repo folder:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
3. **Run the eval** (no API key or LLM needed; the first run also embeds the
   documents, which takes a few seconds):
   ```bash
   .venv/bin/python eval_retrieval.py
   ```
   The last line should say `All checks passed.` To test the servers themselves over
   MCP (all three, as Claude Desktop starts them), run `.venv/bin/python test_protocol.py`.
   See [TESTING.md](TESTING.md) for every test and its latest result.

## Use it in Claude Desktop

1. Copy the entries you need from `claude_desktop_config.example.json` (three:
   `ddq-lead-analyst`, `ddq-analyst-cedar` and `rfp-library`) into Claude
   Desktop's config file
   (`~/Library/Application Support/Claude/claude_desktop_config.json`),
   replacing `/ABSOLUTE/PATH/TO/REPO` with the full path to this folder.
2. Quit Claude Desktop completely (⌘Q) and reopen it.
3. Open a chat (Chat mode, not the claude.ai website), click **+** in the
   message box, and switch **ddq-lead-analyst** on.

### Questions to try

| Question | What to look for |
|---|---|
| What's Cedar Point's management fee after the investment period? | Cites LPA §4.1, and the DDQ §2 agrees: 1.00% on invested capital |
| Compare Cedar Point and Maple Ridge on GP commitment. | Flags Maple Ridge's DDQ–LPA conflict; Cedar Point's documents agree |
| What is Maple Ridge's ESG policy? | "Not in the documents." It isn't there |
| What happens after a key person event at Cedar Point? | LPA §10.4: LPs can vote within 180 days to reinstate |
| As **ddq-analyst-cedar**: What is Maple Ridge's GP commitment? | Access denied (switch ddq-lead-analyst off and ddq-analyst-cedar on, then start a new chat) |

You can also test the tools without Claude in the
[MCP Inspector](https://github.com/modelcontextprotocol/inspector) (needs Node.js):

```bash
npx -y @modelcontextprotocol/inspector -e DDQ_USER=lead-analyst .venv/bin/python ddq_mcp_server.py
```

Pass the user with `-e`. Putting `DDQ_USER=…` in front of `npx` doesn't work: the Inspector
doesn't pass your shell's variables on to the server it starts, so every tool says "Access denied".

## Second server: approved RFP answers

`rfp_mcp_server.py` is a separate MCP server over `rfp_library.json`: 20
compliance-approved RFP answers for a **fictional** OCIO firm. The rule is
different from the DDQ server: an approved answer may be **chosen, never
rewritten**.

| | DDQ server | RFP server |
|---|---|---|
| Chunk | A document section | One whole approved Q&A pair, never split |
| What gets embedded | The passage | Every known wording of the question, plus the answer; best match wins |
| The model's job | Read passages, write a cited answer | Pick an answer ID, or say "No approved answer" |

| Tool | Inputs | Returns |
|---|---|---|
| `find_approved_answer` | question | Top 3 approved answers, verbatim, with ID, owner, approval and review dates |
| `get_approved_answer` | answer_id | That one approved answer, exactly |

Answers past their review date are flagged `REVIEW OVERDUE`. Each call is
logged with the IDs served and a hash of each exact text, so any later edit
can be detected. `rfp_match_test.py` compares embedding strategies (questions
plus answer: 12/12 on new wordings, vs 10/12 for the whole Q&A block), and
`eval_rfp.py` is the regression eval (24 checks):

```bash
.venv/bin/python eval_rfp.py
```

To use it in Claude Desktop, add the `rfp-library` entry from
`claude_desktop_config.example.json`, restart, and switch it on.

**Known limit:** in Claude Desktop the model writes the final reply, so
"verbatim" is instructed and auditable, not guaranteed. In production, code
would assemble the response from the chosen IDs.

## Access control

`entitlements.json` says which managers each user may see; `access.py` enforces
it in both servers.

| User | May see |
|---|---|
| `lead-analyst` | Cedar Point, Maple Ridge, RFP Library |
| `analyst-cedar` | Cedar Point |
| `rfp-writer` | RFP Library only |
| anyone else, or no `DDQ_USER` | nothing (deny by default) |

A refused fund is never searched, so none of its text leaves the machine, and
the refusal is logged. **This is access control, not authentication**: the
identity comes from the `DDQ_USER` setting in the config and nothing verifies
it. In production the identity would come from the firm's identity provider
(OAuth at a gateway), and this check would stay where it is.

## Audit log

Each tool call appends one line to `audit_log.jsonl`: time, user, tool,
arguments, any refusal, the passages returned with their scores and chunk IDs,
the corpus version and the latency. The server never sees the model's final
answer; linking answers to evidence would be a client-side log.

## Files

| File | Purpose |
|---|---|
| `ddq_mcp_server.py` | The MCP server: three read-only tools, access checks, audit log |
| `ddq_engine.py` | Splits documents into sections, embeds them with Ollama (cached), ranks passages |
| `access.py`, `entitlements.json` | Per-user access, deny by default |
| `rfp_mcp_server.py`, `rfp_engine.py`, `rfp_library.json` | Second server: approved RFP answers, chosen never rewritten |
| `eval_rfp.py`, `rfp_match_test.py` | RFP regression eval (24 checks) and the embedding-strategy comparison |
| `eval_retrieval.py` | Regression eval: 12 retrieval checks and 6 access checks, plus one tracked known gap |
| `test_protocol.py` | Protocol test: starts all three servers over stdio as Claude Desktop does and checks tools, demo questions, refusals and audit lines (38 checks) |
| `TESTING.md` | What has been tested, the results, and what isn't tested yet |
| `show_audit.sh` | Shows the last audit-log lines as a table: time, user, tool, fund, top passage or DENIED, latency (`./show_audit.sh` or `./show_audit.sh 10`; needs `jq`) |
| `ddq_mcp_server_planb.py`, `fund_terms.json` | Fallback server: keyword lookup over hand-extracted terms, no Ollama needed |
| `ddq_agent_embed.py` | v1: the same idea as a hand-written agent loop over the Anthropic API (needs `ANTHROPIC_API_KEY`, see `.env.example`) |
| `fund_ddq.txt`, `cedar_point_lpa.txt`, `maple_ridge_ddq.txt`, `maple_ridge_lpa.txt` | The four fictional documents |

## Known limitations

- **Similarity is not relevance.** A question with no answer can score higher
  than a correct passage: an ESG query scores 0.59, while Maple Ridge's GP
  commitment clause (LPA §3.2) scores 0.55 for the demo question and its Key
  Person clause (LPA §10.4) 0.54. So there is deliberately no similarity
  cut-off: the model judges relevance.
- **Pure semantic search misses some phrasings**, such as "skin in the game"
  for GP commitment. The eval tracks this as a known gap; hybrid (keyword +
  semantic) search is the likely fix.
- **Identity is not verified** (see Access control).
- Tested on macOS only.

## Licence

[MIT](LICENSE). All fund documents, managers, figures and RFP answers are fictional.
