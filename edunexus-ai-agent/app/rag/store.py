from typing import Any, Awaitable, Callable
from uuid import uuid4

from elasticsearch import AsyncElasticsearch, NotFoundError

Embedder = Callable[[list[str]], Awaitable[list[list[float]]]]


class RagStore:
    def __init__(
        self,
        client: AsyncElasticsearch | None,
        index: str,
        embedder: Embedder | None,
    ) -> None:
        """初始化当前对象及其依赖资源。"""
        self.client = client
        self.index = index
        self.embedder = embedder

    @property
    def available(self) -> bool:
        """管理知识库向量的写入和检索逻辑。"""
        return self.client is not None and self.embedder is not None

    async def add(self, messages: list[str]) -> None:
        """管理知识库向量的写入和检索逻辑。"""
        if not self.available:
            raise RuntimeError("Elasticsearch 或 embedding 模型未配置")
        vectors = await self.embedder(messages)
        for message, vector in zip(messages, vectors, strict=True):
            await self.client.index(
                index=self.index,
                id=uuid4().hex,
                document={"content": message, "embedding": vector},
                refresh=False,
            )
        await self.client.indices.refresh(index=self.index)

    async def search(self, question: str, top_k: int = 4) -> list[dict[str, Any]]:
        """管理知识库向量的写入和检索逻辑。"""
        if not self.available:
            return []
        vector = (await self.embedder([question]))[0]
        try:
            response = await self.client.search(
                index=self.index,
                knn={
                    "field": "embedding",
                    "query_vector": vector,
                    "k": top_k,
                    "num_candidates": max(top_k * 10, 20),
                },
                source=["content", "source"],
            )
        except NotFoundError:
            return []
        return [
            {"score": hit.get("_score"), **hit.get("_source", {})}
            for hit in response["hits"]["hits"]
        ]
