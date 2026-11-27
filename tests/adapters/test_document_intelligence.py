from pathlib import Path
from types import SimpleNamespace

import pytest
from azure.ai.documentintelligence.models import AnalyzeOutputOption

from manual_ingestion.adapters.document_intelligence import AzureDocumentIntelligence


class PollerStub:
    details = {"operation_id": "analysis-1"}

    def result(self) -> SimpleNamespace:
        return SimpleNamespace(
            model_id="prebuilt-layout",
            figures=[],
            paragraphs=[
                SimpleNamespace(
                    content="Service Manual",
                    role="title",
                    bounding_regions=[SimpleNamespace(page_number=1)],
                ),
                SimpleNamespace(
                    content="Disconnect power before service.",
                    role=None,
                    bounding_regions=[SimpleNamespace(page_number=4)],
                ),
            ],
        )


class ClientStub:
    def begin_analyze_document(self, **kwargs: object) -> PollerStub:
        assert kwargs["model_id"] == "prebuilt-layout"
        assert kwargs["content_type"] == "application/json"
        assert kwargs["output"] == [AnalyzeOutputOption.FIGURES]
        request = kwargs["body"]
        assert request.url_source == "https://example/manual.pdf?read-only-sas"
        return PollerStub()


def test_extract_maps_title_pages_and_source(tmp_path: Path) -> None:
    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.7")

    document = AzureDocumentIntelligence(ClientStub()).extract(
        pdf,
        "document-1",
        "https://example/manual.pdf",
        "https://example/manual.pdf?read-only-sas",
    )

    assert document.title == "Service Manual"
    assert document.paragraphs[1].page_number == 4
    assert document.source_url == "https://example/manual.pdf"
    assert document.figures == ()


class FigurePollerStub(PollerStub):
    def result(self) -> SimpleNamespace:
        result = super().result()
        result.figures = [
            SimpleNamespace(
                id="4.1",
                caption=SimpleNamespace(content=" Wiring diagram "),
                bounding_regions=[SimpleNamespace(page_number=4)],
            )
        ]
        return result


class FigureClientStub(ClientStub):
    def begin_analyze_document(self, **kwargs: object) -> FigurePollerStub:
        super().begin_analyze_document(**kwargs)
        return FigurePollerStub()

    def get_analyze_result_figure(self, **kwargs: str) -> list[bytes]:
        assert kwargs == {
            "model_id": "prebuilt-layout",
            "result_id": "analysis-1",
            "figure_id": "4.1",
        }
        return [b"\x89PNG\r\n\x1a\n", b"figure-content"]


def test_extract_downloads_figures_and_preserves_captions_and_pages() -> None:
    document = AzureDocumentIntelligence(FigureClientStub()).extract(
        Path("manual.pdf"),
        "manual-1",
        "https://example/manual.pdf",
        "https://example/manual.pdf?read-only-sas",
    )

    figure = document.figures[0]
    assert figure.figure_id == "4.1"
    assert figure.caption == "Wiring diagram"
    assert figure.page_numbers == (4,)
    assert figure.image_bytes == b"\x89PNG\r\n\x1a\nfigure-content"


def test_extract_rejects_invalid_figure_image() -> None:
    class InvalidClient(FigureClientStub):
        def get_analyze_result_figure(self, **kwargs: str) -> list[bytes]:
            return [b"not an image"]

    with pytest.raises(ValueError, match="invalid PNG"):
        AzureDocumentIntelligence(InvalidClient()).extract(
            Path("manual.pdf"),
            "manual-1",
            "https://example/manual.pdf",
            "https://example/manual.pdf?read-only-sas",
        )


def test_extract_supports_figure_only_documents_without_captions() -> None:
    class FigureOnlyPoller(FigurePollerStub):
        def result(self) -> SimpleNamespace:
            result = super().result()
            result.paragraphs = []
            result.figures[0].caption = None
            return result

    class FigureOnlyClient(FigureClientStub):
        def begin_analyze_document(self, **kwargs: object) -> FigureOnlyPoller:
            return FigureOnlyPoller()

    document = AzureDocumentIntelligence(FigureOnlyClient()).extract(
        Path("manual.pdf"),
        "manual-1",
        "https://example/manual.pdf",
        "https://example/manual.pdf?read-only-sas",
    )
    assert document.paragraphs == ()
    assert document.figures[0].caption == ""


def test_extract_propagates_figure_download_failure() -> None:
    class FailingClient(FigureClientStub):
        def get_analyze_result_figure(self, **kwargs: str) -> list[bytes]:
            raise RuntimeError("Figure download failed")

    with pytest.raises(RuntimeError, match="Figure download failed"):
        AzureDocumentIntelligence(FailingClient()).extract(
            Path("manual.pdf"),
            "manual-1",
            "https://example/manual.pdf",
            "https://example/manual.pdf?read-only-sas",
        )
