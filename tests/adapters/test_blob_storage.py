from pathlib import Path
from unittest.mock import Mock

import pytest

from manual_ingestion.adapters import blob_storage
from manual_ingestion.adapters.blob_storage import AzureBlobStorage


class BlobClientStub:
    url = "https://account.blob.core.windows.net/manuals/document-1/manual.pdf"

    def upload_blob(self, *args: object, **kwargs: object) -> None:
        return None


class ServiceClientStub:
    account_name = "account"

    def __init__(self) -> None:
        self.blob_client = BlobClientStub()
        self.delegation_key_args = None

    def get_blob_client(self, **kwargs: str) -> BlobClientStub:
        assert kwargs == {"container": "manuals", "blob": "document-1/manual.pdf"}
        return self.blob_client

    def get_user_delegation_key(self, **kwargs: object) -> object:
        self.delegation_key_args = kwargs
        return "delegation-key"


def test_create_read_url_uses_short_lived_read_only_sas(
    tmp_path: Path,
    monkeypatch,
) -> None:
    service_client = ServiceClientStub()
    sas_args = {}

    def generate_blob_sas(**kwargs: object) -> str:
        sas_args.update(kwargs)
        return "sp=r&sig=redacted"

    monkeypatch.setattr(blob_storage, "generate_blob_sas", generate_blob_sas)
    adapter = AzureBlobStorage(service_client, "manuals")

    read_url = adapter.create_read_url(tmp_path / "manual.pdf", "document-1")

    assert read_url == f"{service_client.blob_client.url}?sp=r&sig=redacted"
    assert sas_args["container_name"] == "manuals"
    assert sas_args["blob_name"] == "document-1/manual.pdf"
    assert sas_args["user_delegation_key"] == "delegation-key"
    assert sas_args["protocol"] == "https"
    permission = sas_args["permission"]
    assert permission.read
    assert not permission.write
    assert not permission.delete
    assert not permission.list
    assert service_client.delegation_key_args is not None
    key_expiry_time = service_client.delegation_key_args["key_expiry_time"]
    key_start_time = service_client.delegation_key_args["key_start_time"]
    assert key_expiry_time > key_start_time


def test_upload_figure_uses_png_content_type_and_content_addressed_private_url() -> None:
    client = Mock()
    client.get_blob_client.return_value.url = "https://account.blob.core.windows.net/manuals/figure"
    adapter = AzureBlobStorage(client, "manuals")
    image = b"\x89PNG\r\n\x1a\nfigure-content"

    url = adapter.upload_figure("document-1", "4.1", image)
    first_name = client.get_blob_client.call_args.kwargs["blob"]
    adapter.upload_figure("document-1", "4.1", image)
    assert client.get_blob_client.call_args.kwargs["blob"] == first_name
    adapter.upload_figure("document-1", "4.1", image + b"-updated")
    assert client.get_blob_client.call_args.kwargs["blob"] != first_name
    assert first_name.startswith("document-1/figures/")
    assert first_name.endswith(".png")
    upload = client.get_blob_client.return_value.upload_blob.call_args
    assert upload.kwargs["content_settings"].content_type == "image/png"
    assert upload.kwargs["metadata"] == {"document_id": "document-1"}
    assert "?" not in url
    client.get_user_delegation_key.assert_not_called()


def test_upload_figure_rejects_invalid_png() -> None:
    client = Mock()
    with pytest.raises(ValueError, match="PNG image"):
        AzureBlobStorage(client, "manuals").upload_figure("manual-1", "1.1", b"")
    client.get_blob_client.assert_not_called()
