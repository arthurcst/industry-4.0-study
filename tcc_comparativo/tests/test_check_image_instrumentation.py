import unittest
from unittest.mock import Mock
from scripts.check_image_instrumentation import check_image, FILES


class ImageInstrumentationTest(unittest.TestCase):
    def test_generator_checks_ledger(self):
        self.assertIn('utils/run_ledger.py', FILES['tcc_comparativo-sensor-generator:latest'])

    def test_stale_image_rejected(self):
        run = Mock(return_value=Mock(stdout='oldhash\n'))
        with self.assertRaises(ValueError):
            check_image('test-image', ['utils/observation_marker.py'], run)
        self.assertIn('--network', run.call_args.args[0])

    def test_missing_file_rejected(self):
        run = Mock(side_effect=RuntimeError('missing file'))
        with self.assertRaises(RuntimeError):
            check_image('test-image', ['utils/observation_marker.py'], run)


if __name__ == '__main__':
    unittest.main()
