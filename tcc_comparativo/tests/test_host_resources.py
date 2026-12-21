import unittest
from scripts.host_resources import parse_meminfo, ready

MEMINFO = "MemTotal: 16000000 kB\nMemAvailable: 4194304 kB\nSwapFree: 2097152 kB\nCommitLimit: 1000 kB\nCommitted_AS: 50000000 kB\n"


class HostResourcesTest(unittest.TestCase):
    def test_headroom_ignores_unenforced_commit_limit(self):
        host = parse_meminfo(MEMINFO)
        self.assertEqual((host['available_mb'], host['swap_free_mb'], host['headroom_mb']), (4096, 2048, 6144))
        self.assertTrue(ready({**host, 'cpu_percent': 50}))
        self.assertFalse(ready({**host, 'cpu_percent': 51}))
        self.assertFalse(ready({**host, 'headroom_mb': 6143, 'cpu_percent': 0}))
        self.assertFalse(ready({**host, 'available_mb': 511, 'cpu_percent': 0}))


if __name__ == '__main__':
    unittest.main()
