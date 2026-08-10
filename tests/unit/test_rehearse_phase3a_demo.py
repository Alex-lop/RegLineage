from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import scripts.rehearse_phase3a_demo as rehearsal


class RehearsalArtifactPolicyTest(unittest.TestCase):
    def test_warning_mode_relaxes_only_artifact_drift(self) -> None:
        payloads = {"artifact.json": {"status": "current"}}
        with tempfile.TemporaryDirectory() as directory, patch.object(
            rehearsal, "ARTIFACT_DIR", Path(directory)
        ), patch.object(rehearsal, "ARTIFACT_NAMES", ("artifact.json",)):
            with redirect_stdout(io.StringIO()):
                rehearsal._verify_artifacts(payloads, update=True)
            (Path(directory) / "artifact.json").write_text("stale\n")

            with self.assertRaisesRegex(AssertionError, "artifact drift"):
                rehearsal._verify_artifacts(payloads, update=False)

            stderr = io.StringIO()
            with redirect_stderr(stderr):
                rehearsal._verify_artifacts(
                    payloads, update=False, warn_artifact_drift=True
                )
            self.assertIn("::warning::artifact drift", stderr.getvalue())

            (Path(directory) / "artifact.json").unlink()
            with self.assertRaisesRegex(AssertionError, "missing artifacts"):
                rehearsal._verify_artifacts(
                    payloads, update=False, warn_artifact_drift=True
                )
            with self.assertRaisesRegex(AssertionError, "artifact leakage scan failed"):
                rehearsal._verify_artifacts(
                    {"artifact.json": {"value": "sentinel.raw"}},
                    update=False,
                    warn_artifact_drift=True,
                )


if __name__ == "__main__":
    unittest.main()
