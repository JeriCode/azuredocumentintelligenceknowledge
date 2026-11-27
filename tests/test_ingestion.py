from dataclasses import replace
from pathlib import Path

import pytest

from manual_ingestion.ingestion import IngestionError, ManualIngestionService
from manual_ingestion.models import ExtractedDocument, ExtractedFigure, ExtractedParagraph


class BlobStub:
    def upload_pdf(self, path: Path, document_id: str) -> str:
        return f"https://example/{document_id}/{path.name}"

    def create_read_url(self, path: Path, document_id: str) -> str:
        return f"https://example/{document_id}/{path.name}?read-only-sas"

    def upload_figure(self, document_id: str, figure_id: str, image_bytes: bytes) -> str:
        assert image_bytes == b"\x89PNG\r\n\x1a\nfigure-content"
        return f"https://example/{document_id}/figures/image.png"


class ExtractorStub:
    def extract(
        self,
        path: Path,
        document_id: str,
        source_url: str,
        analysis_url: str,
    ) -> ExtractedDocument:
        assert analysis_url.endswith("?read-only-sas")
        return ExtractedDocument(
            document_id=document_id,
            title="Manual",
            source_name=path.name,
            source_url=source_url,
            paragraphs=(ExtractedParagraph("Indexable content", 1),),
        )


class EmbeddingsStub:
    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2] for _ in texts]


class SearchStub:
    def __init__(self) -> None:
        self.chunks = []

    def ensure_index(self) -> None:
        return None

    def replace_document(self, document_id: str, chunks: list) -> int:
        self.chunks = list(chunks)
        return 2

    def hybrid_search(self, query: str, vector: list[float], top: int = 5) -> list[dict]:
        return []


class FoundryStub:
    def __init__(self) -> None:
        self.attached = False

    def ensure_search_tool(self) -> str:
        self.attached = True
        return "2"

    def validate_agent(self) -> None:
        return None


def test_ingest_runs_each_stage(tmp_path: Path) -> None:
    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    search = SearchStub()
    foundry = FoundryStub()
    service = ManualIngestionService(
        BlobStub(),
        ExtractorStub(),
        EmbeddingsStub(),
        search,
        foundry,
        chunk_size=200,
        chunk_overlap=20,
    )

    summary = service.ingest(pdf)

    assert summary.chunks_indexed == 1
    assert summary.stale_chunks_removed == 2
    assert search.chunks[0].content_vector == (0.1, 0.2)
    assert foundry.attached is True
    assert summary.figures_indexed == 0


def test_ingest_rejects_non_pdf(tmp_path: Path) -> None:
    text_file = tmp_path / "manual.txt"
    text_file.write_text("not a PDF")
    service = ManualIngestionService(
        BlobStub(),
        ExtractorStub(),
        EmbeddingsStub(),
        SearchStub(),
        FoundryStub(),
        chunk_size=200,
        chunk_overlap=20,
    )

    with pytest.raises(IngestionError, match=".pdf extension"):
        service.ingest(text_file)


class FigureExtractorStub(ExtractorStub):
    def extract(
        self, path: Path, document_id: str, source_url: str, analysis_url: str
    ) -> ExtractedDocument:
        return replace(
            super().extract(path, document_id, source_url, analysis_url),
            figures=(ExtractedFigure("1.1", "Controls", (1,), b"\x89PNG\r\n\x1a\nfigure-content"),),
        )


def test_ingestion_indexes_private_image_references_and_clears_them_on_reingestion(
    tmp_path: Path,
) -> None:
    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    search = SearchStub()
    service = ManualIngestionService(
        BlobStub(), FigureExtractorStub(), EmbeddingsStub(), search, FoundryStub(), 200, 20
    )
    summary = service.ingest(pdf)
    assert summary.figures_indexed == 1
    assert summary.chunks_indexed == 2
    assert search.chunks[-1].images[0].caption == "Controls"
    assert "?" not in search.chunks[-1].images[0].image_url
    assert search.chunks[-1].content_vector == (0.1, 0.2)

    ManualIngestionService(
        BlobStub(), ExtractorStub(), EmbeddingsStub(), search, FoundryStub(), 200, 20
    ).ingest(pdf)
    assert all(not chunk.images for chunk in search.chunks)


def test_figure_upload_failure_stops_indexing(tmp_path: Path) -> None:
    class FailingBlob(BlobStub):
        def upload_figure(self, document_id: str, figure_id: str, image_bytes: bytes) -> str:
            raise RuntimeError("Figure upload failed")

    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    search = SearchStub()
    service = ManualIngestionService(
        FailingBlob(), FigureExtractorStub(), EmbeddingsStub(), search, FoundryStub(), 200, 20
    )
    with pytest.raises(RuntimeError, match="Figure upload failed"):
        service.ingest(pdf)
    assert not search.chunks
