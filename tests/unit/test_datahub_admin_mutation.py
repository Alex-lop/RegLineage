from __future__ import annotations

import unittest
from types import SimpleNamespace

from reglineage.analytics.models import ProcessingMode
from reglineage.config import Settings
from scripts.datahub_admin_mutation import MutationError, mutate_email_governance


class _Metadata:
    def __init__(self) -> None:
        self.modes = (ProcessingMode.ALLOW_TOKENIZED,)
        self.version = 1

    def get_field_passport(self, asset_urn, field_path):
        return SimpleNamespace(
            allowed_processing_modes=self.modes,
            metadata_snapshot_hash=f"hash-{self.version}",
        )


class _Seeder:
    def __init__(self, metadata: _Metadata) -> None:
        self.metadata = metadata
        self.calls = []

    def _emit_field_property_assignments(self, passports, overrides):
        self.calls.append((passports, overrides))
        self.metadata.modes = next(iter(overrides.values()))
        self.metadata.version += 1


class DataHubAdminMutationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings(
            datahub_gms_url="http://127.0.0.1:8080",
            datahub_gms_token="must-not-print",
            datahub_mode="live",
            live_demo_mutations_enabled=True,
        )

    def test_deny_and_restore_touch_only_the_email_field(self) -> None:
        metadata = _Metadata()
        seeder = _Seeder(metadata)

        denied = mutate_email_governance(
            "deny", settings=self.settings, seeder=seeder, metadata=metadata
        )
        restored = mutate_email_governance(
            "restore", settings=self.settings, seeder=seeder, metadata=metadata
        )

        self.assertEqual(denied["status"], "DENIED")
        self.assertEqual(restored["status"], "RESTORED")
        self.assertTrue(all(len(call[0]) == 1 for call in seeder.calls))
        self.assertEqual(
            {next(iter(call[1])) for call in seeder.calls},
            {(denied["target"].removesuffix("#email"), "email")},
        )
        self.assertNotIn("must-not-print", str(denied) + str(restored))

    def test_live_loopback_and_explicit_mutation_flag_are_required(self) -> None:
        unsafe = (
            Settings(datahub_mode="synthetic", live_demo_mutations_enabled=True),
            Settings(
                datahub_gms_url="https://datahub.example",
                datahub_mode="live",
                live_demo_mutations_enabled=True,
            ),
            Settings(datahub_mode="live", live_demo_mutations_enabled=False),
        )
        for settings in unsafe:
            with self.subTest(settings=settings), self.assertRaises(MutationError):
                mutate_email_governance("deny", settings=settings)


if __name__ == "__main__":
    unittest.main()
