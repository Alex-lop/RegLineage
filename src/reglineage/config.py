"""Environment-safe configuration for the deterministic spine."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class Settings:
    project_root: Path = PROJECT_ROOT
    datahub_gms_url: str = "http://localhost:8080"
    datahub_gms_token: str | None = None
    datahub_frontend_url: str = "http://localhost:9002"
    datahub_mode: str = "synthetic"
    duckdb_path: Path | None = None
    live_demo_mutations_enabled: bool = False
    taxi_root: Path = Path("var/taxi-runtime")
    taxi_cache_dir: Path | None = None
    taxi_stage_path: Path | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            datahub_gms_url=os.getenv("DATAHUB_GMS_URL", "http://localhost:8080"),
            datahub_gms_token=os.getenv("DATAHUB_GMS_TOKEN"),
            datahub_frontend_url=os.getenv(
                "DATAHUB_FRONTEND_URL", "http://localhost:9002"
            ).rstrip("/"),
            datahub_mode=os.getenv("REGLINEAGE_DATAHUB_MODE", "synthetic").lower(),
            duckdb_path=(
                Path(value)
                if (value := os.getenv("REGLINEAGE_DUCKDB_PATH"))
                else None
            ),
            live_demo_mutations_enabled=os.getenv(
                "REGLINEAGE_LIVE_DEMO_MUTATIONS_ENABLED", "false"
            ).lower()
            == "true",
            taxi_root=Path(os.getenv("REGLINEAGE_TAXI_ROOT", "var/taxi-runtime")),
            taxi_cache_dir=(
                Path(value)
                if (value := os.getenv("REGLINEAGE_TAXI_CACHE_DIR"))
                else None
            ),
            taxi_stage_path=(
                Path(value)
                if (value := os.getenv("REGLINEAGE_TAXI_STAGE_PATH"))
                else None
            ),
        )

    @property
    def live_datahub(self) -> bool:
        return self.datahub_mode == "live"

    @property
    def loopback_gms(self) -> bool:
        return urlparse(self.datahub_gms_url).hostname in {
            "127.0.0.1",
            "::1",
            "localhost",
        }

    def resolve_project_path(self, relative_path: str) -> Path:
        candidate = (self.project_root / relative_path).resolve()
        if not candidate.is_relative_to(self.project_root.resolve()):
            raise ValueError(f"Path escapes project root: {relative_path}")
        return candidate
