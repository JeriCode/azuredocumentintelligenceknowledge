# PDF Manual Knowledge Ingestion

An on-demand Python CLI that uploads a PDF manual to private Azure Blob Storage,
extracts text and figures with Azure AI Document Intelligence, generates Azure OpenAI embeddings,
and replaces that manual's chunks in an Azure AI Search hybrid index. It then attaches the
index to an existing Microsoft Foundry prompt agent as an Azure AI Search tool.

## Prerequisites

- Python 3.11 or newer
- Azure CLI authenticated with `az login` for local development
- Existing Blob Storage, Document Intelligence, Azure AI Search, Azure OpenAI, and
  Microsoft Foundry resources
- A project connection from the Foundry project to Azure AI Search

The local identity or deployed managed identity needs data-plane permissions for each
resource. Typical roles include Storage Blob Data Contributor, Storage Blob Delegator,
Cognitive Services User, Search Index Data Contributor, Search Service Contributor, and
the applicable Foundry project role. Use least privilege appropriate to the environment.
Ingestion creates a one-hour, HTTPS-only, blob-scoped read SAS using a user-delegation key
for Document Intelligence; the SAS is not stored in Search citations.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

Fill in `.env` using the settings documented in `.env.example`. Both CLI commands
automatically load `.env` from the current working directory, so run them from the project
root. Existing shell variables take precedence, and no parent directories are searched.
The file is optional when settings are supplied through your shell or environment manager.
The CLI uses `DefaultAzureCredential`; it does not accept account keys, SAS tokens, or API keys.

## Ingest

```powershell
manual-ingestion ingest C:\manuals\operator-manual.pdf
```

Re-ingesting the same filename uses the same document identity. Current chunks are upserted
and stale chunk IDs are deleted, preventing outdated duplicate results.

## Manual figures and chat integration

Ingestion requests Document Intelligence's `figures` output and downloads its detected figure
crops as PNGs. Images remain in the private source container under
`<document-id>/figures/<image-content-sha256>.png`. Content-addressed names keep existing
references valid while updated manuals are indexed. Download or upload failures fail ingestion
rather than silently omitting images.

Each detected figure gets a searchable chunk containing its caption and text from its source
pages. Its embedding is based on that text, not image pixels. Figures without captions use a
generic label and any available page text; this does not add visual understanding or
AI-generated image descriptions. Figure detection is service-dependent and may not capture
every illustration in a PDF.

Search chunks now include a retrievable `images` array. Text-only chunks have an empty array;
figure chunks have the following shape:

```json
{
  "images": [
    {
      "figure_id": "4.1",
      "caption": "Control panel diagram",
      "page_numbers": [4],
      "image_url": "https://<account>.blob.core.windows.net/manuals/<document-id>/figures/<sha256>.png"
    }
  ]
}
```

Re-run `ingest` for existing manuals to add the `images` Search field and populate figure
chunks. The ingestion summary reports `figures_indexed`; `chunks_indexed` includes both text
and figure chunks. Re-ingestion removes stale figure chunks and references, but retains old
PNG blobs so existing citations do not break. Blob retention/cleanup is a separate operation.

This repository does not include a chat application or an image-serving API. To display these
figures in your custom chat app:

1. Retrieve the relevant Search chunks with `images` selected and pass their figure IDs,
   captions, and page numbers to the agent alongside the grounding text. Do not assume the
   built-in Foundry Search tool exposes every custom Search field.
2. Let the response refer to retrieved figure IDs, and map only those IDs to the corresponding
   image references in your backend. Do not accept arbitrary model-supplied image URLs.
3. After authorizing access to the manual, serve the PNG through an authenticated backend
   endpoint using managed identity, or issue a short-lived, read-only, blob-scoped SAS at
   response time. Validate the storage account, container, and document prefix.
4. Render the authorized images with captions and source-page citations in your chat UI.
   Markdown image syntax works only if your renderer supports it and can access the image.

The indexed `image_url` is a permanent **private** reference, not a browser-ready public link.
Never make the container public or persist SAS tokens in Search. No deployed agent
instructions, tools, or chat rendering are changed by this feature.

Figure extraction uses the
[Document Intelligence layout model](https://learn.microsoft.com/azure/ai-services/document-intelligence/prebuilt/layout?view=doc-intel-4.0.0).

## Validate

```powershell
manual-ingestion validate --query "How do I calibrate the device?" --query "What PPE is required?"
```

Validation confirms the Foundry agent endpoint is configured and executes representative
hybrid text/vector queries against Azure AI Search. The command exits nonzero when a query
returns no matches or when the agent/search connection is incompatible.
Output includes each match's `images` metadata, allowing you to inspect figure retrieval.

## Container

Create `.env`, then run the on-demand service with an explicit command and mounted PDF path:

```powershell
docker compose run --rm manual-ingestion ingest /workspace/manual.pdf
```

## Development

```powershell
python -m ruff check src tests
python -m pytest
```

Azure SDK clients live only in `src/manual_ingestion/adapters`. The ingestion service depends
on protocols, allowing each pipeline stage to be tested independently without Azure access.