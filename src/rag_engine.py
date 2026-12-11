"""RAG Engine: Guardrail -> Router -> Retrieval -> LLM generation.

- Embedding: sentence-transformers (local, free)
- LLM: Anthropic Claude
"""
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import anthropic
import chromadb
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

from src.config import (
    ANSWER_MAX_TOKENS,
    ANSWER_THINKING,
    CHROMA_DIR,
    CONFIDENCE_THRESHOLD,
    EMBED_MODEL_NAME,
    JUDGMENT_LAW_LIMIT,
    JUDGMENT_MAX_DISTANCE,
    JUDGMENT_TOP_K,
    LLM_MODEL,
)
from src.guardrail import check_scope
from src.judgments import cited_law_sources
from src.router import route

load_dotenv(Path(__file__).parent.parent / ".env")

_embed_model = None


def get_embed_model() -> SentenceTransformer:
    global _embed_model
    if _embed_model is None:
        print("[load] embedding model...")
        _embed_model = SentenceTransformer(EMBED_MODEL_NAME)
    return _embed_model


@dataclass
class RetrievedChunk:
    content: str
    source: str
    distance: float
    collection: str
    metadata: dict = field(default_factory=dict)


@dataclass
class RAGResult:
    answer: str
    query_type: Literal["A", "B", "out_of_scope", "no_law"]
    chunks: list[RetrievedChunk] = field(default_factory=list)
    guardrail_passed: bool = True


class RAGEngine:
    def __init__(self):
        self.client = anthropic.Anthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY")
        )
        self.embed_model = get_embed_model()
        self.chroma = chromadb.PersistentClient(path=str(CHROMA_DIR))
        self._laws_col = None
        self._books_col = None
        self._judgments_col = None

    @property
    def judgments_col(self):
        if self._judgments_col is None:
            self._judgments_col = self.chroma.get_or_create_collection(
                "judgments", metadata={"hnsw:space": "cosine"}
            )
        return self._judgments_col

    @property
    def laws_col(self):
        if self._laws_col is None:
            self._laws_col = self.chroma.get_or_create_collection(
                "laws", metadata={"hnsw:space": "cosine"}
            )
        return self._laws_col

    @property
    def books_col(self):
        if self._books_col is None:
            self._books_col = self.chroma.get_or_create_collection(
                "books", metadata={"hnsw:space": "cosine"}
            )
        return self._books_col

    def _embed(self, text: str) -> list[float]:
        return self.embed_model.encode(text).tolist()

    def _llm(
        self, system: str, user: str, *, max_tokens: int, thinking: bool = False
    ) -> str:
        kwargs = {}
        if thinking:
            kwargs["thinking"] = {"type": "adaptive"}
        resp = self.client.messages.create(
            model=LLM_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            **kwargs,
        )
        return "".join(b.text for b in resp.content if b.type == "text")

    # ------------------------------------------------------------------
    # Retrieval
    # ------------------------------------------------------------------
    def _query_col(
        self, col, embedding: list[float], n: int, collection: str
    ) -> list[RetrievedChunk]:
        count = col.count()
        if count == 0:
            return []
        results = col.query(
            query_embeddings=[embedding], n_results=min(n, count)
        )
        chunks = []
        for i, doc in enumerate(results["documents"][0]):
            meta = results["metadatas"][0][i]
            dist = results["distances"][0][i]
            source = meta.get("source", meta.get("law_name", "未知來源"))
            chunks.append(
                RetrievedChunk(
                    content=doc,
                    source=source,
                    distance=dist,
                    collection=collection,
                    metadata=meta,
                )
            )
        return chunks

    def retrieve_type_a(self, embedding: list[float]) -> list[RetrievedChunk]:
        return self._query_col(self.laws_col, embedding, n=5, collection="laws")

    def retrieve_type_b(self, embedding: list[float]) -> list[RetrievedChunk]:
        books = self._query_col(
            self.books_col, embedding, n=5, collection="books"
        )
        laws = self._query_col(
            self.laws_col, embedding, n=2, collection="laws"
        )
        judgments = [
            c
            for c in self._query_col(
                self.judgments_col,
                embedding,
                n=JUDGMENT_TOP_K,
                collection="judgments",
            )
            if c.distance <= JUDGMENT_MAX_DISTANCE
        ]
        cited = self._cited_laws(
            embedding, judgments, have={c.source for c in laws}
        )
        return books + laws + cited + judgments

    def _cited_laws(
        self,
        embedding: list[float],
        judgments: list[RetrievedChunk],
        have: set[str],
    ) -> list[RetrievedChunk]:
        """Articles the retrieved judgments cite that are not yet in context.

        Citations the laws collection lacks (民法, 施行細則 ...) are skipped.
        """
        wanted = [
            s
            for s in cited_law_sources(
                [c.metadata.get("related_laws", "") for c in judgments]
            )
            if s not in have
        ]
        count = self.laws_col.count()
        if not wanted or count == 0:
            return []
        res = self.laws_col.query(
            query_embeddings=[embedding],
            n_results=min(len(wanted), count),
            where={"source": {"$in": wanted}},
        )
        found = {
            meta["source"]: RetrievedChunk(
                content=doc,
                source=meta["source"],
                distance=dist,
                collection="laws",
                metadata=meta,
            )
            for doc, meta, dist in zip(
                res["documents"][0],
                res["metadatas"][0],
                res["distances"][0],
                strict=True,
            )
        }
        return [found[s] for s in wanted if s in found][:JUDGMENT_LAW_LIMIT]

    # ------------------------------------------------------------------
    # LLM generation
    # ------------------------------------------------------------------
    SYSTEM_PROMPT = (
        "你是一位專業的台灣勞動法規顧問，專門協助企業HR人員查詢與理解勞動相關法規。\n"
        "請根據以下提供的法條與參考資料回答問題。\n"
        "回答時請：\n"
        "1. 引用具體條文（如：勞基法第30條）\n"
        "2. 以白話文解說法條含義\n"
        "3. 若資料中找不到答案，請明確說明，不要憑空捏造\n"
        "4. 若參考資料含判決，引用時寫出案號，並依資料註明該判決是確定或"
        "非終局（發回更審）；判決與問題不相關時不要引用\n"
        "回答格式：結論 → 法條依據 → 白話說明"
    )

    def generate_answer(
        self, question: str, chunks: list[RetrievedChunk]
    ) -> str:
        context = "\n\n".join(f"【{c.source}】\n{c.content}" for c in chunks)
        return self._llm(
            self.SYSTEM_PROMPT,
            f"參考資料：\n{context}\n\n使用者問題：{question}",
            max_tokens=ANSWER_MAX_TOKENS,
            thinking=ANSWER_THINKING,
        )

    # ------------------------------------------------------------------
    # Main query entry point
    # ------------------------------------------------------------------
    OUT_OF_SCOPE_MSG = (
        "抱歉，本系統僅提供台灣勞工法律相關問題的查詢服務，"
        "您的問題超出服務範疇。"
    )
    NO_LAW_MSG = (
        "根據現行法規資料庫，目前無明確的法條規定對應您的問題。"
        "建議諮詢專業法律顧問或查閱勞動部最新公告。"
    )

    def query_stream(
        self, question: str, *, forced_type: Literal["A", "B"] | None = None
    ) -> Iterator[dict]:
        """Run the pipeline, yielding per-step events; last is 'result'.

        ``forced_type`` is for callers that already classified the question
        (e.g. a Dialogflow intent): Guardrail and Router are skipped and the
        given A/B retrieval strategy is used directly.
        """
        if forced_type is None:
            yield {"step": "guardrail", "status": "running"}
            if not check_scope(self._llm, question):
                yield {"step": "guardrail", "status": "done", "passed": False}
                yield {
                    "step": "result",
                    "answer": self.OUT_OF_SCOPE_MSG,
                    "query_type": "out_of_scope",
                    "guardrail_passed": False,
                    "chunks": [],
                }
                return
            yield {"step": "guardrail", "status": "done", "passed": True}

            yield {"step": "router", "status": "running"}
            q_type = route(self._llm, question)
            yield {"step": "router", "status": "done", "query_type": q_type}
        else:
            q_type = forced_type

        yield {"step": "retrieve", "status": "running"}
        embedding = self._embed(question)
        if q_type == "A":
            chunks = self.retrieve_type_a(embedding)
            yield {
                "step": "retrieve",
                "status": "done",
                "count": len(chunks),
                "scope": "laws",
            }
            yield {"step": "confidence", "status": "running"}
            if not chunks or chunks[0].distance > CONFIDENCE_THRESHOLD:
                yield {
                    "step": "confidence",
                    "status": "done",
                    "result": "no_law",
                }
                yield {
                    "step": "result",
                    "answer": self.NO_LAW_MSG,
                    "query_type": "no_law",
                    "guardrail_passed": True,
                    "chunks": chunks,
                }
                return
            chunks = [c for c in chunks if c.distance <= CONFIDENCE_THRESHOLD]
            yield {"step": "confidence", "status": "done", "result": "pass"}
        else:
            chunks = self.retrieve_type_b(embedding)
            yield {
                "step": "retrieve",
                "status": "done",
                "count": len(chunks),
                "scope": "books+laws+judgments",
            }
            yield {"step": "confidence", "status": "skipped"}

        yield {"step": "generate", "status": "running"}
        answer = self.generate_answer(question, chunks)
        yield {
            "step": "result",
            "answer": answer,
            "query_type": q_type,
            "guardrail_passed": True,
            "chunks": chunks,
        }

    def query(
        self, question: str, *, forced_type: Literal["A", "B"] | None = None
    ) -> RAGResult:
        result = RAGResult(answer="", query_type="out_of_scope")
        for ev in self.query_stream(question, forced_type=forced_type):
            if ev["step"] == "result":
                result = RAGResult(
                    answer=ev["answer"],
                    query_type=ev["query_type"],
                    chunks=ev.get("chunks", []),
                    guardrail_passed=ev.get("guardrail_passed", True),
                )
        return result
