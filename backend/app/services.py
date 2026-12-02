from dataclasses import dataclass

from app.core.domain import DomainConfig
from app.core.settings import Settings
from app.ingest.embeddings import Embedder
from app.rag.graph import RAGService
from app.rag.llm_client import LLMClient
from app.rag.vectorstore import VectorStore


@dataclass
class Services:
    settings: Settings
    domain: DomainConfig
    embedder: Embedder
    store: VectorStore
    llm: LLMClient
    rag: RAGService