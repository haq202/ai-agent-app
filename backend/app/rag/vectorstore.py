import logging
import uuid
from typing import Any

from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models as qm

logger = logging.getLogger(__name__)

_INDEXES = (
    ("allowed_roles", qm.PayloadSchemaType.KEYWORD),
    ("doc_id", qm.PayloadSchemaType.KEYWORD),
    ("source", qm.PayloadSchemaType.KEYWORD),
    ("date_ms", qm.PayloadSchemaType.INTEGER),  # cần để sắp xếp và lọc theo thời gian
)


class VectorStore:
    def __init__(self, url: str, collection: str, dim: int) -> None:
        self.client = AsyncQdrantClient(url=url)
        self.collection = collection
        self.dim = dim

    async def ensure_collection(self) -> None:
        if not await self.client.collection_exists(self.collection):
            await self.client.create_collection(
                collection_name=self.collection,
                vectors_config=qm.VectorParams(size=self.dim, distance=qm.Distance.COSINE),
            )
        for field, schema in _INDEXES:  # chạy cả với kho đã có
            try:
                await self.client.create_payload_index(
                    collection_name=self.collection, field_name=field, field_schema=schema
                )
            except Exception:  # noqa: BLE001
                logger.warning("Không tạo được payload index cho %s (có thể đã tồn tại)", field)

    async def ping(self) -> None:
        await self.client.get_collections()

    async def upsert_chunks(
        self,
        doc_id: str,
        filename: str,
        allowed_roles: list[str],
        chunks: list[dict[str, Any]],  # {"text","location","chunk_index","date_ms"?}
        vectors: list[list[float]],
        extra: dict[str, Any] | None = None,
    ) -> None:
        points = []
        for c, vec in zip(chunks, vectors):
            payload: dict[str, Any] = {
                "doc_id": doc_id,
                "filename": filename,
                "allowed_roles": allowed_roles,
                "chunk_index": c["chunk_index"],
                "location": c["location"],
                "text": c["text"],
                **(extra or {}),
            }
            if c.get("date_ms") is not None:
                payload["date_ms"] = int(c["date_ms"])
            points.append(qm.PointStruct(id=str(uuid.uuid4()), vector=vec, payload=payload))
        batch = 128
        for i in range(0, len(points), batch):
            await self.client.upsert(self.collection, points=points[i : i + batch], wait=True)

    @staticmethod
    def _role_condition(role: str) -> qm.FieldCondition:
        return qm.FieldCondition(key="allowed_roles", match=qm.MatchAny(any=[role]))

    @staticmethod
    def _range_condition(after_ms: int | None, before_ms: int | None) -> qm.FieldCondition:
        return qm.FieldCondition(key="date_ms", range=qm.Range(gte=after_ms, lt=before_ms))

    async def search(
        self,
        vector: list[float],
        role: str,
        top_k: int,
        after_ms: int | None = None,
        before_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        must = [self._role_condition(role)]
        if after_ms is not None or before_ms is not None:
            must.append(self._range_condition(after_ms, before_ms))
        result = await self.client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=qm.Filter(must=must),
            limit=top_k,
            with_payload=True,
        )
        return [{"score": p.score, **(p.payload or {})} for p in result.points]

    async def latest(
        self,
        role: str,
        limit: int,
        after_ms: int | None = None,
        before_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        """Các thư mới nhất (mỗi thread một đoạn), sắp theo thời gian giảm dần. Trả [] nếu chưa có dữ liệu thời gian."""
        must = [
            self._role_condition(role),
            qm.FieldCondition(key="source", match=qm.MatchValue(value="gmail")),
        ]
        if after_ms is not None or before_ms is not None:
            must.append(self._range_condition(after_ms, before_ms))
        try:
            points, _ = await self.client.scroll(
                collection_name=self.collection,
                scroll_filter=qm.Filter(must=must),
                limit=max(limit * 8, 40),
                order_by=qm.OrderBy(key="date_ms", direction=qm.Direction.DESC),
                with_payload=True,
                with_vectors=False,
            )
        except Exception:  # noqa: BLE001
            logger.warning("Truy vấn theo thời gian thất bại (đã có index date_ms chưa?)", exc_info=True)
            return []
        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for p in points:
            payload = p.payload or {}
            doc_id = str(payload.get("doc_id"))
            if doc_id in seen:
                continue
            seen.add(doc_id)
            out.append({"score": 0.0, **payload})  # điểm 0: không phải kết quả tìm theo nghĩa
            if len(out) >= limit:
                break
        return out

    async def delete_document(self, doc_id: str) -> None:
        await self.client.delete(
            collection_name=self.collection,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(
                    must=[qm.FieldCondition(key="doc_id", match=qm.MatchValue(value=doc_id))]
                )
            ),
            wait=True,
        )