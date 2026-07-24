from __future__ import annotations

import unittest
from dataclasses import dataclass
from datetime import date

from reglineage.canonical import canonical_json, canonical_sha256


@dataclass(frozen=True)
class Example:
    schema_version: str
    effective_date: date
    metadata: dict[str, object]
    optional: str | None = None


class CanonicalSerializationTest(unittest.TestCase):
    def test_equal_records_have_equal_hashes(self) -> None:
        left = Example("1.0", date(2026, 1, 1), {"b": 2, "a": 1})
        right = Example("1.0", date(2026, 1, 1), {"a": 1, "b": 2})
        self.assertEqual(canonical_sha256(left), canonical_sha256(right))

    def test_field_change_changes_hash(self) -> None:
        left = Example("1.0", date(2026, 1, 1), {"a": 1})
        right = Example("1.0", date(2026, 1, 1), {"a": 2})
        self.assertNotEqual(canonical_sha256(left), canonical_sha256(right))

    def test_dictionary_insertion_order_does_not_change_json(self) -> None:
        self.assertEqual(
            canonical_json({"outer": {"b": 2, "a": 1}}),
            canonical_json({"outer": {"a": 1, "b": 2}}),
        )

    def test_empty_and_optional_values_are_preserved_consistently(self) -> None:
        value = Example("1.0", date(2026, 1, 1), {}, None)
        self.assertEqual(
            canonical_json(value),
            '{"effective_date":"2026-01-01","metadata":{},'
            '"optional":null,"schema_version":"1.0"}',
        )


if __name__ == "__main__":
    unittest.main()
