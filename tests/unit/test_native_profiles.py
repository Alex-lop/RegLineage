from __future__ import annotations

import json
import unittest

from reglineage.analytics.fixtures import FIXTURE_TIME, INPUT_URNS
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


if __name__ == "__main__":
    unittest.main()
