import json
import os
from types import SimpleNamespace

import pytest

from manual_ingestion import cli
from manual_ingestion.models import IngestionSummary


@pytest.fixture(autouse=True)
def isolated_working_directory(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)


def test_ingest_command_prints_summary(monkeypatch, tmp_path, capsys) -> None:
    pdf = tmp_path / "manual.pdf"
    pdf.write_bytes(b"%PDF-1.7")
    ingestion = SimpleNamespace(
        ingest=lambda _: IngestionSummary(
            document_id="document-1",
            source_url="https://example/manual.pdf",
            chunks_indexed=3,
            stale_chunks_removed=1,
        )
    )
    monkeypatch.setattr(cli.AppConfig, "from_env", lambda: object())
    monkeypatch.setattr(
        cli,
        "build_services",
        lambda _: SimpleNamespace(ingestion=ingestion, validation=SimpleNamespace()),
    )

    exit_code = cli.main(["ingest", str(pdf)])

    assert exit_code == 0
    assert '"chunks_indexed": 3' in capsys.readouterr().out


def test_validate_command_prints_compact_citations(monkeypatch, capsys) -> None:
    queries = []
    validation = SimpleNamespace(
        validate=lambda values: (
            queries.append(values)
            or {
                "reset": [
                    {
                        "id": "chunk-1",
                        "title": "Manual",
                        "page_start": 4,
                        "source_url": "https://example/manual.pdf",
                        "content": "Not included in CLI output",
                        "images": [
                            {
                                "figure_id": "4.1",
                                "caption": "Reset button",
                                "page_numbers": [4],
                                "image_url": "https://example/figure.png",
                            }
                        ],
                    }
                ]
            }
        )
    )
    monkeypatch.setattr(cli.AppConfig, "from_env", lambda: object())
    monkeypatch.setattr(
        cli,
        "build_services",
        lambda _: SimpleNamespace(ingestion=SimpleNamespace(), validation=validation),
    )

    exit_code = cli.main(["validate", "--query", "reset"])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert queries == [["reset"]]
    assert '"page_start": 4' in output
    assert '"content"' not in output
    assert json.loads(output)["reset"][0]["images"] == [
        {
            "figure_id": "4.1",
            "caption": "Reset button",
            "page_numbers": [4],
            "image_url": "https://example/figure.png",
        }
    ]


@pytest.mark.parametrize("command", ["ingest", "validate"])
@pytest.mark.parametrize("shell_value", [None, "from-shell"])
def test_commands_load_local_env_without_overriding_shell(
    monkeypatch, tmp_path, command, shell_value
) -> None:
    name = "MANUAL_INGESTION_TEST_VALUE"
    monkeypatch.delenv(name, raising=False)
    if shell_value is not None:
        monkeypatch.setenv(name, shell_value)
    (tmp_path / ".env").write_text(
        f'# Local settings\n{name}="from file"\n', encoding="utf-8-sig"
    )
    configs = []
    monkeypatch.setattr(cli.AppConfig, "from_env", lambda: os.environ[name])

    def build_services(config):
        configs.append(config)
        return SimpleNamespace(
            ingestion=SimpleNamespace(
                ingest=lambda _: IngestionSummary("doc", "https://example/manual.pdf", 1, 0)
            ),
            validation=SimpleNamespace(validate=lambda _: {}),
        )

    monkeypatch.setattr(cli, "build_services", build_services)
    args = ["ingest", "manual.pdf"] if command == "ingest" else ["validate", "--query", "test"]
    assert cli.main(args) == 0
    assert configs == [shell_value if shell_value is not None else "from file"]


def test_missing_local_env_uses_shell_without_searching_parent(monkeypatch, tmp_path) -> None:
    name = "MANUAL_INGESTION_TEST_VALUE"
    parent_only = "MANUAL_INGESTION_PARENT_ONLY"
    monkeypatch.setenv(name, "from-shell")
    monkeypatch.delenv(parent_only, raising=False)
    (tmp_path / ".env").write_text(
        f"{name}=from-parent\n{parent_only}=must-not-load\n", encoding="utf-8"
    )
    child = tmp_path / "child"
    child.mkdir()
    monkeypatch.chdir(child)
    configs = []
    monkeypatch.setattr(cli.AppConfig, "from_env", lambda: os.environ[name])

    def build_services(config):
        configs.append(config)
        return SimpleNamespace(validation=SimpleNamespace(validate=lambda _: {}))

    monkeypatch.setattr(cli, "build_services", build_services)
    assert cli.main(["validate", "--query", "test"]) == 0
    assert configs == ["from-shell"]
    assert parent_only not in os.environ
