# Phase 1A environment decision

## Selected runtime

- Python: `3.11.15`
- Package manager: `uv`
- Project environment: `.venv`
- Lockfile: `uv.lock`
- Test framework: standard-library `unittest`

The project requires `>=3.11,<3.12` and includes `.python-version` with `3.11`.

## Pinned dependencies

- `acryl-datahub==1.5.0.6`
- `pypdf==6.14.2`

No FastAPI, Typer, SQLAlchemy, Alembic, LangGraph, MCP, Analytics Agent, database server, embedding,
or model SDK is a project dependency.

## DataHub compatibility decision

- Server image: `acryldata/datahub-gms:v1.5.0.6`
- Server commit: `d0fce948555c06b3083479d40e8fa270d156c71f`
- Project client: `acryl-datahub==1.5.0.6`

Phase 1A replaces the Phase 0 client/server mismatch with a matching client and server. The global
DataHub CLI remains 1.6.0.6 but is not used by application code or tests.

## API stability boundary

The `datahub.sdk` high-level API reports itself as experimental. All imports from `datahub.sdk`,
all entity construction, lineage queries, and mutation calls are isolated in:

`src/reglineage/datahub/sdk_gateway.py`

The application depends only on the local `DataHubGateway` protocol and immutable domain records.
Low-level `MetadataChangeProposalWrapper`, generated aspect classes, and
`DatahubRestEmitter` are also confined to the adapter.

Revisit the adapter when DataHub promotes or changes the high-level SDK. No other module should
require modification.

## Installation

```shell
uv sync --locked
```

Verify:

```shell
uv run python -c \
  'import sys, datahub, pypdf; print(sys.version.split()[0], datahub.__version__, pypdf.__version__)'
```

Expected:

```text
3.11.15 1.5.0.6 6.14.2
```
