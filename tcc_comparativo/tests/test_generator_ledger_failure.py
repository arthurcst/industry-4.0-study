import importlib
import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sensors'))
factory = MagicMock()
with patch.dict(sys.modules, {'factory_sensors': factory, 'clock_context': MagicMock(CLOCK_ID='test-clock'), 'faker': MagicMock(), 'rich': MagicMock(), 'rich.live': MagicMock(), 'rich.table': MagicMock()}):
    generator = importlib.import_module('sensor_data_generator')


class GeneratorLedgerFailureTest(unittest.TestCase):
    def test_write_error_stops_generation_and_fails_without_footer(self):
        real_ledger = generator.RunLedger
        class BrokenLedger(real_ledger):
            def write(self, record):
                if record['type'] == 'event':
                    self.failed = True
                    raise OSError('simulated disk failure')
                super().write(record)

        sensor = {'sensor_id': 's', 'production_line_id': 'p', 'location': 'm',
                  'metric': 'v', 'unit': 'u', 'range': [0, 1], 'frequency': 0}
        mqtt = MagicMock()
        metrics = {'total': 0, 'confirmadas_broker': 0, 'por_maquina': {}, 'conexoes_mqtt': {}, 'threads': 0,
                   'erros_publicacao': 0, 'erros_threads': 0}
        with tempfile.TemporaryDirectory() as directory, \
             patch.dict(os.environ, {'EXPERIMENT_METRICS_DIR': directory}), \
             patch('builtins.print'), \
             patch.object(generator, 'RunLedger', BrokenLedger), \
             patch.object(generator, 'generate_sensor_data', AsyncMock(return_value={'id': 'event-1'})), \
             patch.object(generator.client, 'Client', return_value=mqtt), \
             patch.object(generator, 'get_sensors_by_location', return_value={'m': [sensor]}), \
             patch.object(generator, 'start_live_dashboard'), \
             patch.object(generator, 'ACTIVE_ASSET_COUNT', 1), \
             patch.object(generator, 'EXECUTION_TIME', 1), \
             patch.object(generator, 'metrics', metrics), \
             patch.object(generator, 'TOPIC', 'test'):
            self.assertEqual(generator.main(), 1)
            self.assertTrue(generator.ledger_stop.is_set())
            self.assertEqual(metrics['erros_threads'], 1)
            mqtt.publish.assert_not_called()
            lines = (Path(directory) / 'generation_ledger_v1.jsonl').read_bytes().splitlines()
            self.assertEqual([json.loads(line)['type'] for line in lines], ['header'])

    def test_thread_failures_invalidate_run(self):
        sensor = {'location': 'm', 'metric': 'v', 'frequency': 0}
        for failure in ('client', 'connect', 'loop_start', 'new_event_loop', 'publish', 'loop_stop', 'disconnect'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                mqtt = MagicMock()
                mqtt.publish.return_value = (0, 1)
                client_factory = MagicMock(return_value=mqtt)
                if failure == 'client':
                    client_factory.side_effect = OSError('client failure')
                elif failure != 'new_event_loop':
                    getattr(mqtt, failure).side_effect = OSError(failure + ' failure')
                metrics = {'total': 0, 'confirmadas_broker': 0, 'por_maquina': {}, 'conexoes_mqtt': {}, 'threads': 0,
                           'erros_publicacao': 0, 'erros_threads': 0}
                with patch.dict(os.environ, {'EXPERIMENT_METRICS_DIR': directory}), \
                     patch('builtins.print'), \
                     patch.object(generator.asyncio, 'new_event_loop', side_effect=OSError('loop failure') if failure == 'new_event_loop' else None, wraps=generator.asyncio.new_event_loop), \
                     patch.object(generator.client, 'Client', client_factory), \
                     patch.object(generator, 'get_sensors_by_location', return_value={'m': [sensor]}), \
                     patch.object(generator, 'generate_sensor_data', AsyncMock(return_value={'id': 'event-1'})), \
                     patch.object(generator, 'sensor_randomness', return_value=(None, None, 0)), \
                     patch.object(generator, 'start_live_dashboard'), \
                     patch.object(generator, 'ACTIVE_ASSET_COUNT', 1), \
                     patch.object(generator, 'EXECUTION_TIME', 0.01), \
                     patch.object(generator, 'PUBACK_WAIT_SECONDS', 0.1), \
                     patch.object(generator, 'metrics', metrics), \
                     patch.object(generator, 'TOPIC', 'test'):
                    self.assertEqual(generator.main(), 1)
                    self.assertTrue(generator.ledger_stop.is_set())
                    self.assertEqual(metrics['erros_threads'], 1)
                    lines = (Path(directory) / 'generation_ledger_v1.jsonl').read_bytes().splitlines()
                    self.assertNotIn('footer', [json.loads(line)['type'] for line in lines])
                    if failure in ('loop_stop', 'disconnect'):
                        self.assertGreater(mqtt.publish.call_count, 0)
                    if failure == 'loop_stop':
                        mqtt.disconnect.assert_called_once()

    def test_missing_puback_invalidates_run(self):
        sensor = {'location': 'm', 'metric': 'v', 'frequency': 0}
        for puback in (True, False):
            with self.subTest(puback=puback), tempfile.TemporaryDirectory() as directory:
                mqtt = MagicMock()
                def publish(*args, **kwargs):
                    if puback:
                        mqtt.on_publish(mqtt, None, 1)
                    return (0, 1)
                mqtt.publish.side_effect = publish
                metrics = {'total': 0, 'confirmadas_broker': 0, 'por_maquina': {}, 'conexoes_mqtt': {},
                           'threads': 0, 'erros_publicacao': 0, 'erros_threads': 0}
                with patch.dict(os.environ, {'EXPERIMENT_METRICS_DIR': directory}), \
                     patch('builtins.print'), \
                     patch.object(generator.client, 'Client', return_value=mqtt), \
                     patch.object(generator, 'get_sensors_by_location', return_value={'m': [sensor]}), \
                     patch.object(generator, 'generate_sensor_data', AsyncMock(return_value={'id': 'event-1'})), \
                     patch.object(generator, 'sensor_randomness', return_value=(None, None, 0)), \
                     patch.object(generator, 'start_live_dashboard'), \
                     patch.object(generator, 'ACTIVE_ASSET_COUNT', 1), \
                     patch.object(generator, 'EXECUTION_TIME', 0.01), \
                     patch.object(generator, 'PUBACK_WAIT_SECONDS', 0.1), \
                     patch.object(generator, 'metrics', metrics), \
                     patch.object(generator, 'TOPIC', 'test'):
                    self.assertEqual(generator.main(), 0 if puback else 1)
                    self.assertGreater(metrics['total'], 0)
                    self.assertEqual(metrics['confirmadas_broker'], metrics['total'] if puback else 0)
                    self.assertEqual((metrics['erros_publicacao'], metrics['erros_threads']), (0, 0))

    def test_other_sensor_is_cancelled_and_awaited_before_error_returns(self):
        async def scenario():
            started = asyncio.Event()
            cleanup_complete = asyncio.Event()
            async def sensor(sensor, end_time, mqtt):
                if sensor == 'active':
                    try:
                        started.set()
                        await asyncio.Event().wait()
                    finally:
                        await asyncio.sleep(0)
                        cleanup_complete.set()
                else:
                    await started.wait()
                    raise ValueError('original failure')
            with patch.object(generator, 'sensor_task', sensor):
                with self.assertRaisesRegex(ValueError, 'original failure'):
                    await generator.run_sensor_tasks(['active', 'failing'], 0, None)
            self.assertTrue(cleanup_complete.is_set())
        asyncio.run(scenario())
