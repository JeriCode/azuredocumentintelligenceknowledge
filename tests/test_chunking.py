from manual_ingestion.chunking import chunk_document
from manual_ingestion.models import ExtractedDocument, ExtractedParagraph, FigureReference


def _document() -> ExtractedDocument:
    return ExtractedDocument(
        document_id="manual-1",
        title="Operator Manual",
        source_name="manual.pdf",
        source_url="https://example/manual.pdf",
        paragraphs=(
            ExtractedParagraph("Safety", 1, "sectionHeading"),
            ExtractedParagraph("Wear eye protection before operation.", 1),
            ExtractedParagraph("Disconnect power before maintenance.", 2),
            ExtractedParagraph("Calibration", 3, "sectionHeading"),
            ExtractedParagraph("Use the calibration menu to set zero.", 3),
        ),
    )


def test_chunk_document_preserves_source_metadata() -> None:
    chunks = chunk_document(_document(), max_characters=60, overlap_characters=10)

    assert len(chunks) >= 2
    assert chunks[0].section_path == ("Safety",)
    assert chunks[0].page_start == 1
    assert chunks[0].source_url == "https://example/manual.pdf"
    assert chunks[-1].section_path == ("Calibration",)


def test_chunk_ids_are_stable() -> None:
    first = chunk_document(_document(), max_characters=60, overlap_characters=10)
    second = chunk_document(_document(), max_characters=60, overlap_characters=10)

    assert [chunk.chunk_id for chunk in first] == [chunk.chunk_id for chunk in second]


def test_figure_chunks_preserve_image_references_and_page_context() -> None:
    image = FigureReference("3.1", "Calibration controls", (3,), "https://example/figure.png")
    chunks = chunk_document(_document(), max_characters=200, overlap_characters=0, figures=(image,))
    figure_chunk = chunks[-1]

    assert figure_chunk.images == (image,)
    assert "Calibration controls" in figure_chunk.content
    assert "Use the calibration menu" in figure_chunk.content
    assert "Wear eye protection" not in figure_chunk.content
    assert figure_chunk.page_start == figure_chunk.page_end == 3
    assert figure_chunk.with_vector([0.1, 0.2]).images == (image,)
    assert all(not chunk.images for chunk in chunks[:-1])


def test_figure_without_caption_or_text_remains_searchable() -> None:
    document = ExtractedDocument("manual-1", "Manual", "manual.pdf", "https://example/manual", ())
    image = FigureReference("1.1", "", (1,), "https://example/figure.png")
    chunks = chunk_document(document, max_characters=200, overlap_characters=0, figures=(image,))
    assert len(chunks) == 1
    assert chunks[0].content == "Figure 1.1 from Manual"
    assert chunks[0].images == (image,)
