import json
import re
from typing import Any

ANALYZE_SYSTEM = """You analyze the latest message of a user chatting with a document assistant. The assistant can search the user's own documents and emails.
Return ONLY a JSON object with exactly these keys:
"standalone": the latest message rewritten as a complete, self-contained question in the SAME language, using the conversation so far to resolve references such as "it", "they", "that one", "the second email". If the message is already self-contained, copy it unchanged. Keep names, companies and numbers exactly as written.
"intent": one of
  "docs"     - asks about the user's own documents, emails, files, projects, companies, people, dates, or any specific fact that would be found in them;
  "chitchat" - greetings, thanks, goodbyes, or small talk about the assistant;
  "general"  - a short general-knowledge or everyday question that does not need the user's documents and can be answered in a few sentences;
  "decline"  - meaningless or nonsensical text, abuse, or a clearly inappropriate request.
"lang": "vi" or "en", the language of the latest message.
If you are unsure between "docs" and another intent, choose "docs". Output the JSON object and nothing else."""

GRADE_SYSTEM = """You decide which passages are needed to answer a question.
You receive a question and numbered passages. Return ONLY a JSON object like {"relevant": [2, 1]}.
Rules:
- Include a passage only if it contains information that directly helps answer the question, such as the answer itself or a fact needed for it.
- A passage that is about a different company, person, project or event than the one asked about is NOT relevant, even if the topic is similar.
- Do not include passages that only share keywords or a general topic with the question.
- If no passage helps, return {"relevant": []}. List at most 3 numbers, most useful first.
Output the JSON object and nothing else.

Example 1
Question: Has Acme Corp replied to my application?
Passages:
[1] Your application was sent to Acme Corp. Applied on Dec 3.
[2] Weekly digest: new frontend jobs near you.
Output: {"relevant": [1]}

Example 2
Question: What is the contract number of project Phoenix?
Passages:
[1] Your application was sent to Diksha Technologies. Applied on Dec 3.
[2] Weekly digest: new frontend jobs near you.
Output: {"relevant": []}"""


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def analyze_messages(query: str, history: list[dict[str, str]]) -> list[dict[str, str]]:
    lines = [
        f"{'User' if m['role'] == 'user' else 'Assistant'}: {_clip(m['content'], 300)}" for m in history[-6:]
    ]
    convo = "\n".join(lines) if lines else "(no previous messages)"
    user = f"Conversation so far:\n{convo}\n\nLatest user message:\n{_clip(query, 600)}\n\nJSON:"
    return [{"role": "system", "content": ANALYZE_SYSTEM}, {"role": "user", "content": user}]


def grade_messages(question: str, docs: list[dict[str, Any]]) -> list[dict[str, str]]:
    parts = []
    for i, d in enumerate(docs, start=1):
        loc = f" ({d['location']})" if d.get("location") else ""
        parts.append(f"[{i}] {str(d['filename'])[:80]}{loc}\n{_clip(str(d['text']), 500)}")
    user = f"Question: {_clip(question, 500)}\n\nPassages:\n" + "\n\n".join(parts) + "\n\nJSON:"
    return [{"role": "system", "content": GRADE_SYSTEM}, {"role": "user", "content": user}]


_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def parse_json(text: str) -> dict[str, Any] | None:
    match = _JSON_OBJECT.search(text)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None