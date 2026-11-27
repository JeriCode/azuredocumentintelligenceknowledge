from dataclasses import replace
from unittest.mock import Mock

from manual_ingestion.adapters.search_index import AzureSearchIndex
from manual_ingestion.models import FigureReference, SearchChunk


class IndexClientStub:
    def create_or_update_index(self, index: object) -> None:
        return None


class SearchClientStub:
    def __init__(self) -> None:
        self.uploaded: list[dict] = []
        self.deleted: list[dict] = []

    def search(self, **kwargs: object) -> list[dict]:
        return [{"id": "current"}, {"id": "stale"}]

    def merge_or_upload_documents(self, documents: list[dict]) -> None:
        self.uploaded = documents

    def delete_documents(self, documents: list[dict]) -> None:
        self.deleted = documents


def test_replace_document_upserts_current_and_deletes_stale() -> None:
    client = SearchClientStub()
    adapter = AzureSearchIndex(IndexClientStub(), client, "manuals", 2)
    chunk = SearchChunk(
        chunk_id="current",
        document_id="manual-1",
        title="Manual",
        content="Content",
        section_path=("Safety",),
        page_start=1,
        page_end=1,
        source_url="https://example/manual.pdf",
        ordinal=0,
        content_vector=(0.1, 0.2),
    )

    removed = adapter.replace_document("manual-1", [chunk])

    assert removed == 1
    assert client.uploaded[0]["id"] == "current"
    assert client.deleted == [{"id": "stale"}]
    assert client.uploaded[0]["images"] == []

    image = FigureReference("1.1", "Controls", (1,), "https://example/figure.png")
    adapter.replace_document("manual-1", [replace(chunk, images=(image,))])
    assert client.uploaded[0]["images"] == [
        {
            "figure_id": "1.1",
            "caption": "Controls",
            "page_numbers": [1],
            "image_url": "https://example/figure.png",
        }
    ]


def test_index_schema_and_hybrid_results_include_retrievable_images() -> None:
    index_client = Mock()
    search_client = Mock()
    search_client.search.return_value = [
        {
            "id": "figure-chunk",
            "images": [
                {
                    "figure_id": "1.1",
                    "image_url": "https://example/figure.png",
                }
            ],
        }
    ]
    adapter = AzureSearchIndex(index_client, search_client, "manuals", 2)

    adapter.ensure_index()
    index = index_client.create_or_update_index.call_args.args[0]
    images = next(field for field in index.fields if field.name == "images")
    assert images.type == "Collection(Edm.ComplexType)"
    assert {field.name for field in images.fields} == {
        "figure_id",
        "caption",
        "page_numbers",
        "image_url",
    }

    matches = adapter.hybrid_search("controls diagram", [0.1, 0.2])
    assert "images" in search_client.search.call_args.kwargs["select"]
    assert matches[0]["images"][0]["figure_id"] == "1.1"
