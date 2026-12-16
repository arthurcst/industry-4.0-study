import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sensors'))
from factory_sensors import get_sensors_by_location


class SensorIdentityTest(unittest.TestCase):
    def test_each_flow_has_its_own_influx_series_and_minimum_period(self):
        for count in (25, 50, 100):
            flows = [s for group in get_sensors_by_location(active_asset_count=count).values() for s in group]
            keys = {tuple(s[k] for k in ('metric', 'sensor_id', 'location', 'production_line_id', 'unit'))
                    for s in flows}
            self.assertEqual(len(keys), len(flows), count)
            self.assertGreaterEqual(min(s['frequency'] for s in flows), 0.5, count)


if __name__ == '__main__':
    unittest.main()
