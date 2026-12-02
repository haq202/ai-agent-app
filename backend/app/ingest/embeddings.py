import asyncio
import logging
import threading

logger = logging.getLogger(__name__)


class Embedder:
    def __init__(self, model_name: str, max_seq_length: int = 512) -> None:
        self._model_name = model_name
        self._max_seq_length = max_seq_length
        self._model = None
        self._lock = threading.Lock()

    def load(self):
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                logger.info("Loading embedding model %s (lần đầu sẽ tải về, có thể mất vài phút)", self._model_name)
                model = SentenceTransformer(self._model_name, device="cpu")
                model.max_seq_length = self._max_seq_length
                self._model = model
                logger.info("Embedding model ready")
        return self._model

    def embed(self, texts: list[str], batch_size: int = 16) -> list[list[float]]:
        model = self.load()
        vectors = model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return vectors.tolist()

    async def aembed(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self.embed, texts)