import math
import os
from dotenv import load_dotenv
import anthropic
import ollama

load_dotenv()
client = anthropic.Anthropic()

with open("fund_ddq.txt") as f:
    DOC = f.read()
CHUNKS = [c.strip() for c in DOC.split("\n\n") if c.strip()]

# Embed every chunk once, up front. Each embedding is a list of 768
# numbers that captures what the chunk means.
print("Embedding document chunks...")
CHUNK_VECTORS = [
    ollama.embeddings(model="nomic-embed-text", prompt=c)["embedding"]
    for c in CHUNKS
]
print(f"Embedded {len(CHUNKS)} chunks.")

def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb)

TOOLS = [
    {
        "name": "search_document",
        "description": "Search the Cedar Point Fund III DDQ for passages about a topic. Give your question in plain words, e.g. 'how much of its own money does the manager put in'. Returns the most relevant passages.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
]

def run_tool(name, args):
    if name == "search_document":
        qvec = ollama.embeddings(model="nomic-embed-text", prompt=args["query"])["embedding"]
        scored = sorted(
            zip(CHUNKS, [cosine(qvec, v) for v in CHUNK_VECTORS]),
            key=lambda x: x[1],
            reverse=True,
        )
        return "\n---\n".join(c for c, s in scored[:3])
    return "unknown tool"

SYSTEM = (
    "You answer questions about the Cedar Point Growth Equity Fund III. "
    "Use the search_document tool to find the answer in the DDQ. "
    "Answer only from what the tool returns, and always name the section number you found it in. "
    "If the document does not contain the answer, say so."
)

# Ask for the question when the script runs. Pressing Enter without typing
# uses the original test question, which keyword search would struggle with:
# the document never says "manager's own money", it says "general partner commitment".
DEFAULT_QUESTION = "How much of its own money does the manager put into the fund?"
question = input("\nAsk about Cedar Point Fund III (Enter for the default question): ").strip()
if not question:
    question = DEFAULT_QUESTION
    print(f"Using: {question}")

messages = [{"role": "user", "content": question}]

for step in range(5):
    response = client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=500,
        system=SYSTEM,
        tools=TOOLS,
        messages=messages,
    )
    print(f"--- step {step + 1}: Claude stopped because: {response.stop_reason} ---")
    messages.append({"role": "assistant", "content": response.content})

    if response.stop_reason == "end_turn":
        print("".join(b.text for b in response.content if b.type == "text"))
        break

    for block in response.content:
        if block.type == "tool_use":
            result = run_tool(block.name, block.input)
            print(f"tool {block.name} -> {result[:200]}...")
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": block.id, "content": result}
            ]})