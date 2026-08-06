# Repository inventory

Inventory date: 2026-07-17.

## Readiness verdict

The repository began Phase 0 as an evaluation-only corpus. It had no application code, Python
project, DataHub configuration, executable tests, or lineage fixtures. Phase 0 adds only planning,
probe code, and capability tests.

## Pre-existing repository artifacts

```text
.
├── .cursor/
│   └── settings.json
├── LICENSE
├── README.md
└── evaluation/
    ├── README.md
    ├── SHA256SUMS
    ├── workflow.html
    ├── expected/
    │   ├── expected_findings.json
    │   └── review_worksheet.md
    ├── policies/
    │   ├── policy_a_compliant.md
    │   ├── policy_a_compliant.pdf
    │   ├── policy_b_missing_drop.md
    │   ├── policy_b_missing_drop.pdf
    │   ├── policy_c_outdated_process.md
    │   └── policy_c_outdated_process.pdf
    └── sources/
        └── cppa_delete_act_regulations_effective_2026-01-01.pdf
```

`evaluation/workflow.html` was an untracked user-created artifact when Phase 0 began; it was not
created or modified by Phase 0.

## Python and package management

- No `pyproject.toml`, requirements file, lockfile, `.python-version`, or Python source existed.
- Available interpreters: Python 3.13.3 and 3.14.3.
- Python 3.11 and 3.12 are not installed.
- `uv` was available on the original developer workstation.
- The `datahub` executable uses Python 3.13.
- DataHub warns that Python versions above 3.11 are not actively tested.
- No repository package manager has been selected.

## Installed global packages

These are environment packages, not repository dependencies:

- `acryl-datahub==1.6.0.6`
- `datahub-agent-context==1.6.0.14`
- `datahub-analytics-agent==0.3.4`
- `langgraph==1.2.9`
- `fastapi==0.139.0`
- `typer==0.24.1`
- `SQLAlchemy==2.0.50`
- `alembic==1.18.5`

The repository must not rely on these packages without later creating an isolated, pinned
environment.

## DataHub environment

- Deployment: local DataHub quickstart.
- GMS: `http://localhost:8080`.
- UI: `http://localhost:9002`.
- Server image: `acryldata/datahub-gms:v1.5.0.6`.
- Server commit: `d0fce948555c06b3083479d40e8fa270d156c71f`.
- Server type: `quickstart`, environment: `core`.
- Client/SDK: `1.6.0.6`, which is newer than the server.
- Metadata-service authentication: disabled.
- No `DATAHUB_*`, `REGLINEAGE_*`, or `MCP_*` environment variables were present.
- No DataHub recipe, Docker file, Compose file, or endpoint configuration exists in the repository.

The quickstart Compose file is external at
The developer-local DataHub quickstart Compose file is machine-owned and must not be committed.

## MCP and agent packages

- No MCP configuration exists in the repository.
- Cursor exposes a `user-datahub` MCP server, but it required authentication and the authentication
  attempt timed out.
- MCP tool inventory beyond `mcp_auth` could not be retrieved.
- `datahub-agent-context` is installed globally but is not configured by this project.
- Analytics Agent is installed globally but is neither a repository dependency nor required for the
  vertical slice.

## Evaluation and documentation

- Root concept: `README.md`.
- Evaluation overview: `evaluation/README.md`.
- PDF integrity manifest: `evaluation/SHA256SUMS`.
- Machine-readable draft answer key: `evaluation/expected/expected_findings.json`.
- Counsel worksheet: `evaluation/expected/review_worksheet.md`.
- All three policies are present in Markdown and PDF forms under `evaluation/policies/`.
- No DataHub lineage fixture existed.
- No prompt-injection fixture existed.
- No executable tests existed.

## Repository hygiene observations

- `.gitignore` is absent.
- `README.md` contains a stray merge marker at its final line.
- At Phase 0 start, user changes already existed in `README.md`, `evaluation/README.md`, and
  `evaluation/workflow.html`; Phase 0 does not modify them.
- No `.env` or other repository secret-bearing file was found.

Do not read or commit future `.env`, token, credential, quickstart database, or Docker volume files.

## Missing implementation prerequisites

- An isolated supported Python environment.
- A minimal project dependency declaration.
- Stable source/evidence extraction implementation.
- Synthetic DataHub seed manifest.
- Prompt-injection fixture.
- Human-reviewed benchmark approval if the answer key will be called legal ground truth.

These are not blockers to a synthetic technical demonstration when clearly labeled, but they are
required before treating the benchmark or authorization model as production-ready.
