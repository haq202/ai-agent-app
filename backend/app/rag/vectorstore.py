import uuid
from typing import Any

from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models as qm


class VectorStore:
    def __init__(self, url: str, collection: str, dim: int) -> None:
        self.client = AsyncQdrantClient(url=url)
        self.collection = collection
        self.dim = dim

    async def ensure_collection(self) -> None:
        if await self.client.collection_exists(self.collection):
            return
        await self.client.create_collection(
            collection_name=self.collection,
            vectors_config=qm.VectorParams(size=self.dim, distance=qm.Distance.COSINE),
        )
        for field in ("allowed_roles", "doc_id"):
            await self.client.create_payload_index(
                collection_name=self.collection,
                field_name=field,
                field_schema=qm.PayloadSchemaType.KEYWORD,
            )

    async def ping(self) -> None:
        await self.client.get_collections()

    async def upsert_chunks(
        self,
        doc_id: str,
        filename: str,
        allowed_roles: list[str],
        chunks: list[dict[str, Any]],  # {"text","location","chunk_index"}
        vectors: list[list[float]],
        extra: dict[str, Any] | None = None,
    ) -> None:
        points = [
            qm.PointStruct(
                id=str(uuid.uuid4()),
                vector=vec,
                payload={
                    "doc_id": doc_id,
                    "filename": filename,
                    "allowed_roles": allowed_roles,
                    "chunk_index": c["chunk_index"],
                    "location": c["location"],
                    "text": c["text"],
                    **(extra or {}),
                },
            )
            for c, vec in zip(chunks, vectors)
        ]
        batch = 128
        for i in range(0, len(points), batch):
            await self.client.upsert(self.collection, points=points[i : i + batch], wait=True)

    async def search(self, vector: list[float], role: str, top_k: int) -> list[dict[str, Any]]:
        flt = qm.Filter(
            must=[qm.FieldCondition(key="allowed_roles", match=qm.MatchAny(any=[role]))]
        )
        result = await self.client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=flt,
            limit=top_k,
            with_payload=True,
        )
        return [{"score": p.score, **(p.payload or {})} for p in result.points]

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