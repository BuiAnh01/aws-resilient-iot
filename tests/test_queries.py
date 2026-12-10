import unittest
from cloud.queries import TelemetryQueries, make_pk


class MockDynamoTable:
    def __init__(self, items=None):
        self.items = items or []

    def _extract_conditions(self, expr):
        target_pk = None
        seq_range = None
        
        def walk(node):
            nonlocal target_pk, seq_range
            d = node.get_expression()
            op = d.get("operator")
            vals = d.get("values", ())
            if op == "=":
                target_pk = vals[1]
            elif op == "BETWEEN":
                seq_range = (vals[1], vals[2])
            elif op == "AND":
                for child in vals:
                    walk(child)

        walk(expr)
        return target_pk, seq_range

    def query(self, **kwargs):
        pk, seq_range = self._extract_conditions(kwargs["KeyConditionExpression"])
        scan_forward = kwargs.get("ScanIndexForward", True)
        limit = kwargs.get("Limit")
        start_key = kwargs.get("ExclusiveStartKey")

        matched = [it for it in self.items if it["pk"] == pk]

        if seq_range:
            s_val, e_val = seq_range
            matched = [it for it in matched if s_val <= it["seq"] <= e_val]

        matched.sort(key=lambda x: x["seq"], reverse=not scan_forward)

        if start_key:
            start_seq = start_key["seq"]
            idx = next((i for i, it in enumerate(matched) if it["seq"] == start_seq), -1)
            matched = matched[idx + 1 :] if idx != -1 else []

        last_evaluated = None
        if limit is not None and len(matched) > limit:
            last_evaluated = {"pk": pk, "seq": matched[limit - 1]["seq"]}
            matched = matched[:limit]

        return {"Items": matched, "LastEvaluatedKey": last_evaluated}

    def get_item(self, **kwargs):
        key = kwargs["Key"]
        for it in self.items:
            if it["pk"] == key["pk"] and it["seq"] == key["seq"]:
                return {"Item": it}
        return {}


class TestTelemetryQueries(unittest.TestCase):
    def setUp(self):
        self.env = "dev"
        self.device_id = "esp32-01"
        self.pk = make_pk(self.env, self.device_id)
        self.sample_data = [
            {"pk": self.pk, "seq": i, "temperature_c": 25.0 + i, "humidity_pct": 60.0}
            for i in range(1, 21)
        ]
        self.mock_table = MockDynamoTable(self.sample_data)
        self.queries = TelemetryQueries(self.mock_table)

    def test_get_latest_samples(self):
        items, last_key = self.queries.get_latest_samples(self.env, self.device_id, limit=5)
        self.assertEqual(len(items), 5)
        self.assertEqual(items[0]["seq"], 20)
        self.assertEqual(items[-1]["seq"], 16)
        self.assertEqual(last_key, {"pk": self.pk, "seq": 16})

    def test_get_sample_range(self):
        items, _ = self.queries.get_sample_range(self.env, self.device_id, start_seq=5, end_seq=10)
        self.assertEqual(len(items), 6)
        self.assertEqual([it["seq"] for it in items], [5, 6, 7, 8, 9, 10])

    def test_get_sample_range_invalid(self):
        with self.assertRaises(ValueError):
            self.queries.get_sample_range(self.env, self.device_id, start_seq=10, end_seq=5)

    def test_get_sample_point_lookup(self):
        item = self.queries.get_sample(self.env, self.device_id, seq=7)
        self.assertIsNotNone(item)
        self.assertEqual(item["seq"], 7)

        missing = self.queries.get_sample(self.env, self.device_id, seq=999)
        self.assertIsNone(missing)


if __name__ == "__main__":
    unittest.main()
