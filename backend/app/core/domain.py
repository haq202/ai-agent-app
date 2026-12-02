from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class DomainConfig:
    name: str
    system_prompt: dict[str, str]
    direct_prompt: dict[str, str]
    fallback_message: dict[str, str]
    greeting_patterns: list[str]
    top_k: int
    min_score: float
    max_context_chars: int
    chunk_size: int
    chunk_overlap: int
    temperature: float
    max_tokens: int
    history_messages: int

    def pick(self, mapping: dict[str, str], lang: str) -> str:
        return mapping.get(lang) or mapping.get("en") or next(iter(mapping.values()))


def load_domain(path: str) -> DomainConfig:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Domain config not found: {path}")
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    retrieval = raw.get("retrieval", {})
    chunking = raw.get("chunking", {})
    generation = raw.get("generation", {})
    return DomainConfig(
        name=raw.get("name", "AI Agent"),
        system_prompt=raw["system_prompt"],
        direct_prompt=raw["direct_prompt"],
        fallback_message=raw["fallback_message"],
        greeting_patterns=list(raw.get("greeting_patterns", [])),
        top_k=int(retrieval.get("top_k", 5)),
        min_score=float(retrieval.get("min_score", 0.45)),
        max_context_chars=int(retrieval.get("max_context_chars", 6000)),
        chunk_size=int(chunking.get("size", 1000)),
        chunk_overlap=int(chunking.get("overlap", 150)),
        temperature=float(generation.get("temperature", 0.2)),
        max_tokens=int(generation.get("max_tokens", 768)),
        history_messages=int(raw.get("history_messages", 6)),
    )