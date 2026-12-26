"""Offline temperature tests. All sources and times are simulated."""
from dataclasses import FrozenInstanceError, replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import telemetry
import temperature_light as lights


STAMP = 1234567890000


def card(name='Card A', temp=61):
    return telemetry.Card(name, None, None, None, temp)


def sample(*cards, temp=45.5, stamp=STAMP, provider='ARGUS'):
    return telemetry.Sample(stamp, None, None, None, cards, temp, 'Test', provider)


class TemperatureLights(unittest.TestCase):
    def setUp(self):
        self.now = 0.
        self.enterContext(patch.object(lights, 'monotonic', lambda: self.now))
        self.enterContext(patch.object(lights, 'sleep', self.advance))
        self.enterContext(patch.object(telemetry, 'time', SimpleNamespace(time=lambda: STAMP/1000)))
        self.factory = self.enterContext(patch.object(lights.standalone, 'source'))
        self.source = self.factory.return_value

    def advance(self, seconds):
        self.now += seconds

    def discover(self, *cards, temp=45.5):
        self.source.read.side_effect = None
        self.source.read.return_value = sample(*cards, temp=temp)
        return lights.list_targets()

    def test_ramp_and_limits(self):
        for temp, expected in ((5, '#22CCFF'), (40, '#22CCFF'), (60, '#FFCE32'),
                               (80, '#FF4038'), (150, '#FF4038')):
            self.assertEqual(lights.color_for(temp), expected)
        self.assertEqual(lights.color_for(66.25, 50, 82.5), '#FFCE32')
        self.assertEqual(len({lights.color_for(i) for i in range(40, 81)}), 41)
        for invalid in (None, '60', True, 151, -1, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                lights.color_for(invalid)
            with self.assertRaises(ValueError):
                lights.color_for(45, 0, invalid)
        target = self.discover(card())[0]
        self.factory.reset_mock()
        for low, high in ((40, 40), (50, 40), (False, 10), (50, 160)):
            with self.assertRaises(RuntimeError):
                lights.Sampler(target, low, high)
        self.factory.assert_not_called()

    def test_starting_and_separate_readers(self):
        self.source.read.side_effect = [ValueError('initializing'), sample(), sample(card(temp=None)),
                                        sample(card())]
        cpu, gpu = lights.list_targets()
        self.assertFalse(cpu.reason or gpu.reason)
        self.assertEqual(gpu.title, 'GPU 0 · Card A')
        with self.assertRaises(FrozenInstanceError):
            cpu.name = 'Other'
        self.source.close.assert_called_once()
        readers = [Mock(), Mock()]
        self.factory.side_effect = readers
        readers[0].read.side_effect = [sample(temp=40), sample(temp=60)]
        readers[1].read.side_effect = [ValueError(), sample(), sample(card(temp=None)), sample(card(temp=85))]
        a, b = lights.Sampler(cpu), lights.Sampler(gpu)
        self.assertEqual(a.read(), '#22CCFF')
        for _ in range(3):
            self.assertIsNone(b.read())
            self.assertIsNone(b.temperature)
            self.advance(1)
        self.assertEqual(b.read(), '#FF4038')
        self.assertEqual(b.temperature, 85.)
        b.close()
        b.close()
        readers[1].close.assert_called_once()
        readers[0].close.assert_not_called()
        self.assertEqual(a.read(), '#FFCE32')
        self.assertEqual(a.temperature, 60.)
        a.close()
        readers[0].close.assert_called_once()

    def test_unavailable_and_ambiguous(self):
        rows = self.discover(card('Card 1'), card('card 1'), card('Card 2', None),
                             card('bad/path'), card('Serial: 9012'), card('Good'), temp=None)
        self.assertTrue(all(t.reason for t in rows[:-1]))
        self.assertNotIn('9012', repr(rows))
        self.assertNotIn('bad/path', repr(rows))
        self.assertFalse(rows[-1].reason)
        self.factory.reset_mock()
        for disabled in rows[:-1]:
            with self.assertRaises(RuntimeError):
                lights.Sampler(disabled)
        self.factory.assert_not_called()

    def test_missing_initial_read_has_deadline(self):
        self.source.read.side_effect = ValueError('provider not ready')
        with self.assertRaises(RuntimeError):
            lights.list_targets()
        self.source.close.assert_called_once()
        self.assertLessEqual(self.now, 4.25)
        self.assertLess(self.source.read.call_count, 20)
        target = self.discover(card())[1]
        self.source.reset_mock()
        self.source.read.return_value = sample()
        sampler = lights.Sampler(target)
        self.assertIsNone(sampler.read())
        self.advance(4.5)
        with self.assertRaises(RuntimeError):
            sampler.read()
        self.source.close.assert_called_once()
        self.assertIsNone(sampler.temperature)

    def test_gpu_loss_or_identity_change_never_switches_sensor(self):
        target = self.discover(card(), card('Card B', 33))[1]
        for invalid in (sample(), sample(card('Card B'), card()),
                        sample(card(), card('Card A', 12)), sample(card(), provider='Windows'),
                        sample(card(temp=None)), sample(card(temp=True)),
                        sample(card(temp=float('nan'))), sample(card(temp=500)),
                        sample(card(), stamp=STAMP-1), sample(card(), stamp=STAMP+1),
                        sample(card(), stamp=STAMP-4001), ValueError('lost'), OSError('private')):
            src = Mock()
            src.read.side_effect = [sample(card()), invalid, sample(card('Card B'))]
            self.factory.return_value = src
            sampler = lights.Sampler(target)
            self.assertEqual(sampler.read(), lights.color_for(61))
            with self.assertRaises(RuntimeError) as exc:
                sampler.read()
            self.assertNotIn('private', str(exc.exception))
            self.assertIsNone(sampler.temperature)
            with self.assertRaises(RuntimeError):
                sampler.read()
            self.assertEqual(src.read.call_count, 2)
            src.close.assert_called_once()

    def test_cpu_source_change_missing_and_expiration(self):
        target = self.discover(card())[0]
        for broken in (sample(temp=None), sample(temp=0), sample(temp=False), sample(temp=151),
                       replace(sample(), cpu_source='Other'), sample(stamp=STAMP-4001)):
            self.source.read.side_effect = [sample(), broken]
            sampler = lights.Sampler(target)
            self.assertEqual(sampler.read(), lights.color_for(45.5))
            with self.assertRaises(RuntimeError):
                sampler.read()
            self.assertIsNone(sampler.temperature)

    def test_freshness_boundary_and_failed_creation(self):
        self.source.read.return_value = sample(card(), stamp=STAMP-4000)
        self.assertFalse(lights.list_targets()[1].reason)
        self.source.read.return_value = sample(card(), stamp=STAMP-4001)
        with self.assertRaises(RuntimeError):
            lights.list_targets()
        self.source.read.return_value = sample(None)
        with self.assertRaises(RuntimeError):
            lights.list_targets()
        self.assertEqual(self.source.close.call_count, 3)
        self.factory.side_effect = OSError('private')
        with self.assertRaises(RuntimeError) as exc:
            lights.list_targets()
        self.assertNotIn('private', str(exc.exception))


if __name__ == '__main__':
    unittest.main()
