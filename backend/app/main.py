import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import auth, chat, documents, health, integrations, users
from app.core.domain import load_domain
from app.core.logging import setup_logging
from app.core.settings import get_settings
from app.db.bootstrap import init_db
from app.ingest.embeddings import Embedder
from app.integrations.gmail_sync import GmailSyncService
from app.rag.graph import RAGService
from app.rag.llm_client import LLMClient
from app.rag.vectorstore import VectorStore
from app.services import Services

from app.rag.stats import corpus_stats

settings = get_settings()
setup_logging(settings.log_level)
logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET phải dài tối thiểu 32 ký tự (openssl rand -hex 32)")

    domain = load_domain(settings.domain_config_path)
    embedder = Embedder(settings.embedding_model, settings.embedding_max_seq_length)
    store = VectorStore(settings.qdrant_url, settings.qdrant_collection, settings.embedding_dim)
    llm = LLMClient(settings.llm_base_url, settings.llm_model, settings.llm_api_key)

    await init_db(settings)
    await store.ensure_collection()

    app.state.services = Services(
        settings=settings,
        domain=domain,
        embedder=embedder,
        store=store,
        llm=llm,
        rag=RAGService(domain, embedder, store, llm, stats_provider=corpus_stats),
    )
    gmail_sync = GmailSyncService(settings, domain, embedder, store)
    app.state.gmail_sync = gmail_sync

    # Tải sẵn embedding model ở nền để lần upload/chat đầu không bị chờ
    async def warmup() -> None:
        try:
            await asyncio.to_thread(embedder.load)
        except Exception:  # noqa: BLE001
            logger.exception("Embedding warm-up failed")

    warm_task = asyncio.create_task(warmup())
    scheduler_task = asyncio.create_task(gmail_sync.scheduler_loop())
    logger.info("Backend started (domain=%s)", domain.name)
    yield
    warm_task.cancel()
    scheduler_task.cancel()


app = FastAPI(title="AI Agent Backend", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - start) * 1000
    if request.url.path != "/health":
        logger.info("%s %s -> %s (%.0f ms)", request.method, request.url.path, response.status_code, ms)
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Lỗi máy chủ nội bộ"}, status_code=500)


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(documents.router)
app.include_router(chat.router)
app.include_router(integrations.router)