import ast
import unittest
from pathlib import Path
from unittest.mock import Mock
from types import SimpleNamespace


class BatchMainShutdownTest(unittest.TestCase):
    def test_connect_exception_never_marks_end(self):
        source = Path(__file__).resolve().parents[1] / 'batch_consumer.py'
        module = ast.parse(source.read_text(encoding='utf-8'))
        main = next(node for node in module.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
        mqtt = Mock()
        mqtt.connect.side_effect = RuntimeError('connection failed')
        finish = Mock()
        timer = Mock()
        namespace = {'EXPERIMENT_LABEL': 'test', 'OUTPUT_DIR': '/test', 'THRESHOLD': 1,
                     'FLUSH_INTERVAL': 1, 'threading': SimpleNamespace(Thread=Mock(return_value=timer)),
                     'start_flush_timer': Mock(), 'MQTTConnection': Mock(return_value=mqtt),
                     'on_message': Mock(), 'signal': SimpleNamespace(SIGTERM=1, SIGINT=2, signal=Mock()),
                     'STOP_EVENT': Mock(), 'flush_buffer': Mock(), 'finish_batch': finish,
                     'record_observation_end': Mock()}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[main], type_ignores=[])), str(source), 'exec'), namespace)
        with self.assertRaisesRegex(RuntimeError, 'connection failed'):
            namespace['main']()
        mqtt.stop.assert_called_once()
        timer.join.assert_called_once()
        finish.assert_not_called()


if __name__ == '__main__':
    unittest.main()
