from __future__ import annotations

import json
import unittest

from datahub.metadata.schema_classes import (
    DatasetFieldProfileClass,
    DatasetProfileClass,
)

from reglineage.analytics.fixtures import (
    CUSTOMER_PROFILES_URN,
    FIXTURE_TIME,
    INPUT_URNS,
)
from reglineage.analytics.synthetic_data import (
    build_synthetic_sources,
    source_snapshots,
)
from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder


class _Graph:
    def __init__(self) -> None:
        self.profiles = {}

    def get_latest_timeseries_value(self, urn, _aspect, _filters):
        return self.profiles.get(urn)


class _Client:
    def __init__(self, graph: _Graph) -> None:
        self._graph = graph


class _Emitter:
    def __init__(self, graph: _Graph) -> None:
        self.graph = graph
        self.items = []

    def emit(self, item) -> None:
        self.items.append(item)
        self.graph.profiles[item.entityUrn] = item.aspect


class NativeDatasetProfileTest(unittest.TestCase):
    def test_profiles_are_aggregate_only_and_idempotent_per_utc_day(self) -> None:
        graph = _Graph()
        emitter = _Emitter(graph)
        seeder = SDKAnalyticsDataHubSeeder(
            "unused", client=_Client(graph), emitter=emitter
        )

        seeder._emit_profiles(FIXTURE_TIME)
        seeder._emit_profiles(FIXTURE_TIME)

        self.assertEqual({item.entityUrn for item in emitter.items}, set(INPUT_URNS))
        self.assertEqual(len(emitter.items), 4)
        payload = json.dumps([item.aspect.to_obj() for item in emitter.items])
        self.assertNotIn("sampleValues", payload)
        self.assertNotIn("sentinel.raw.email@example.test", payload)
        self.assertNotIn("123.456", payload)
        self.assertTrue(
            all(item.aspect.rowCount == 55 for item in emitter.items)
        )
        self.assertTrue(
            all(
                profile.nullProportion == 0.0
                for item in emitter.items
                for profile in item.aspect.fieldProfiles
            )
        )

    def test_schema_change_is_not_hidden_by_an_old_content_only_message_id(self) -> None:
        graph = _Graph()
        snapshots = {
            item.asset_urn: item.content_hash
            for item in source_snapshots(build_synthetic_sources())
        }
        for urn in INPUT_URNS:
            graph.profiles[urn] = DatasetProfileClass(
                timestampMillis=int(FIXTURE_TIME.timestamp() * 1000),
                messageId=f"reglineage:{snapshots[urn]}:{FIXTURE_TIME.date()}",
                rowCount=55,
                columnCount=1,
                fieldProfiles=[
                    DatasetFieldProfileClass(
                        fieldPath="email", nullCount=0, nullProportion=0.0
                    )
                ],
            )
        emitter = _Emitter(graph)
        SDKAnalyticsDataHubSeeder(
            "unused", client=_Client(graph), emitter=emitter
        )._emit_profiles(FIXTURE_TIME)

        self.assertEqual(len(emitter.items), 4)
        customer_profile = next(
            item.aspect
            for item in emitter.items
            if item.entityUrn == CUSTOMER_PROFILES_URN
        )
        self.assertIn(
            "analytics_permission",
            {item.fieldPath for item in customer_profile.fieldProfiles},
        )


if __name__ == "__main__":
    unittest.main()
