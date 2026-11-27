from __future__ import annotations

from pathlib import Path
from typing import Any

from azure.ai.documentintelligence.models import AnalyzeDocumentRequest, AnalyzeOutputOption

from manual_ingestion.models import ExtractedDocument, ExtractedFigure, ExtractedParagraph


class AzureDocumentIntelligence:
    def __init__(self, client: Any) -> None:
        self._client = client

    def extract(
        self,
        path: Path,
        document_id: str,
        source_url: str,
        analysis_url: str,
    ) -> ExtractedDocument:
        poller = self._client.begin_analyze_document(
            model_id="prebuilt-layout",
            body=AnalyzeDocumentRequest(url_source=analysis_url),
            content_type="application/json",
            output=[AnalyzeOutputOption.FIGURES],
        )
        result = poller.result()
        paragraphs: list[ExtractedParagraph] = []
        title = path.stem

        for paragraph in result.paragraphs or []:
            text = (paragraph.content or "").strip()
            if not text:
                continue
            role = str(paragraph.role) if paragraph.role else None
            if role and "." in role:
                role = role.rsplit(".", maxsplit=1)[-1]
            page_number = 1
            if paragraph.bounding_regions:
                page_number = paragraph.bounding_regions[0].page_number
            if role == "title":
                title = text
            paragraphs.append(ExtractedParagraph(text=text, page_number=page_number, role=role))

        figures: list[ExtractedFigure] = []
        for figure in result.figures or []:
            page_numbers = tuple(
                sorted({region.page_number for region in figure.bounding_regions or []})
            )
            if not figure.id or not page_numbers:
                raise ValueError("Document Intelligence returned a figure without an ID or pages")
            image_bytes = b"".join(
                self._client.get_analyze_result_figure(
                    model_id=result.model_id,
                    result_id=poller.details["operation_id"],
                    figure_id=figure.id,
                )
            )
            if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError(
                    f"Document Intelligence returned invalid PNG data for {figure.id!r}"
                )
            figures.append(
                ExtractedFigure(
                    figure_id=figure.id,
                    caption=figure.caption.content.strip() if figure.caption else "",
                    page_numbers=page_numbers,
                    image_bytes=image_bytes,
                )
            )

        if not paragraphs and not figures:
            raise ValueError("Document Intelligence returned no paragraphs or figures for the PDF")

        return ExtractedDocument(
            document_id=document_id,
            title=title,
            source_name=path.name,
            source_url=source_url,
            paragraphs=tuple(paragraphs),
            figures=tuple(figures),
        )
