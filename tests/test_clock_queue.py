"""Tests for clock_queue.py that run anywhere (RPi.GPIO is faked).

Run from the repo root:  python3 -m unittest discover -s tests -v
Needs flask (pip install flask).
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest

# Fake RPi.GPIO before importing the clock.
fake = types.ModuleType('RPi.GPIO')
for name in ('OUT', 'BCM'):
    setattr(fake, name, name)
for name in ('setmode', 'setwarnings', 'setup', 'output', 'cleanup'):
    setattr(fake, name, lambda *a, **k: None)


class FakePWM(object):
    def __init__(self, *a): pass
    def start(self, *a): pass
    def stop(self): pass
    def ChangeDutyCycle(self, *a): pass


fake.PWM = FakePWM
fake.RPI_INFO = {'P1_REVISION': 3}
fake.VERSION = 'fake'
pkg = types.ModuleType('RPi')
pkg.GPIO = fake
sys.modules['RPi'] = pkg
sys.modules['RPi.GPIO'] = fake

# Fake spidev too; it drives the backlight LEDs and only exists on the Pi.
spi = types.ModuleType('spidev')
spi.SpiDev = type('SpiDev', (), {'open': lambda *a: None, 'writebytes': lambda *a: None})
sys.modules['spidev'] = spi

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import clock_queue as c  # noqa: E402


def drain():
    while not c.CommandQueue.empty():
        c.CommandQueue.get_nowait()


class ApiTests(unittest.TestCase):
    def setUp(self):
        drain()
        self.client = c.create_app().test_client()

    def put(self, path):
        return self.client.put(path)

    def test_version(self):
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_dutycycle_ok(self):
        r = self.put('/dutycycle/red/80')
        self.assertEqual((r.status_code, r.get_json()), (200, {'red': 80}))
        self.assertEqual(c.CommandQueue.get_nowait(), ('dutycycle', 'red', 80))

    def test_dutycycle_bad(self):
        self.assertEqual(self.put('/dutycycle/red/101').status_code, 400)
        self.assertEqual(self.put('/dutycycle/pink/5').status_code, 400)
        self.assertTrue(c.CommandQueue.empty())

    def test_delay_accepts_integers_and_floats(self):
        self.assertEqual(self.put('/delay/off/0').status_code, 200)
        self.assertEqual(self.put('/delay/off/0.002').status_code, 200)
        self.assertEqual(self.put('/delay/on/0.01').status_code, 200)

    def test_delay_rejects_bad_values(self):
        for path in ('/delay/on/0', '/delay/on/1', '/delay/off/5',
                     '/delay/off/-1', '/delay/off/nan', '/delay/on/abc',
                     '/delay/both/0.01'):
            self.assertEqual(self.put(path).status_code, 400, path)
        self.assertTrue(c.CommandQueue.empty())

    def test_mode(self):
        self.assertEqual(self.put('/mode/lowpower').status_code, 200)
        self.assertEqual(self.put('/mode/bogus').status_code, 400)

    def test_full_queue_is_503_and_does_not_wedge(self):
        for _ in range(10):
            self.assertEqual(self.put('/mode/normal').status_code, 200)
        self.assertEqual(self.put('/mode/normal').status_code, 503)
        self.assertEqual(self.put('/dutycycle/all/1').status_code, 503)
        # Consumer still works afterwards (the old lock bug would hang here).
        c.applyCommand(c.CommandQueue.get_nowait())
        self.assertEqual(self.put('/mode/normal').status_code, 200)


class CommandTests(unittest.TestCase):
    def setUp(self):
        c.mode = 'normal'
        c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle = 10, 20, 30
        c.on_delay, c.off_delay = 0.01, 0

    def test_lowpower_restores_backlight(self):
        c.applyCommand(('mode', 'lowpower', 0))
        self.assertEqual((c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle), (0, 0, 0))
        c.applyCommand(('dutycycle', 'red', 99))   # ignored in lowpower
        self.assertEqual(c.red_dutycycle, 0)
        c.applyCommand(('mode', 'lowpower', 0))    # repeat must not overwrite the saved values
        c.applyCommand(('mode', 'normal', 0))
        self.assertEqual((c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle), (10, 20, 30))
        self.assertEqual((c.on_delay, c.off_delay), (0.01, 0))

    def test_dutycycle_and_delay(self):
        c.applyCommand(('dutycycle', 'all', 5))
        self.assertEqual((c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle), (5, 5, 5))
        c.applyCommand(('delay', 'off', 0.002))
        self.assertEqual(c.off_delay, 0.002)


class StateTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'state.json')
        self.reset()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def reset(self):
        c.mode = 'normal'
        c.red_dutycycle = c.green_dutycycle = c.blue_dutycycle = 50
        c.saved_dutycycles = (50, 50, 50)
        c.on_delay, c.off_delay = 0.01, 0

    def write(self, obj):
        with open(self.path, 'w') as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))

    def test_round_trip(self):
        c.applyCommand(('dutycycle', 'red', 80))
        c.applyCommand(('dutycycle', 'blue', 5))
        c.applyCommand(('delay', 'off', 0.002))
        c.saveState(self.path)
        self.assertFalse(os.path.exists(self.path + '.tmp'))
        self.reset()
        self.assertTrue(c.loadState(self.path))
        self.assertEqual((c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle), (80, 50, 5))
        self.assertEqual(c.off_delay, 0.002)
        self.assertEqual(c.mode, 'normal')

    def test_lowpower_survives_restart_and_restores_colour(self):
        c.applyCommand(('dutycycle', 'all', 70))
        c.applyCommand(('mode', 'lowpower', 0))
        c.saveState(self.path)
        self.reset()
        c.loadState(self.path)
        self.assertEqual(c.mode, 'lowpower')
        self.assertEqual((c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle), (0, 0, 0))
        c.applyCommand(('mode', 'normal', 0))
        self.assertEqual((c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle), (70, 70, 70))

    def test_missing_file_keeps_defaults(self):
        self.assertFalse(c.loadState(self.path))
        self.assertEqual(c.red_dutycycle, 50)

    def test_corrupt_file_keeps_defaults(self):
        for junk in ('{not json', '', '[1, 2]', '"hi"'):
            self.write(junk)
            self.assertFalse(c.loadState(self.path), junk)
            self.assertEqual((c.red_dutycycle, c.on_delay), (50, 0.01))

    def test_invalid_values_are_ignored_individually(self):
        self.write({'mode': 'turbo', 'red': 101, 'green': 'x', 'blue': True,
                    'on_delay': 5, 'off_delay': 0.003})
        c.loadState(self.path)
        self.assertEqual((c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle), (50, 50, 50))
        self.assertEqual(c.on_delay, 0.01)        # out of range, ignored
        self.assertEqual(c.off_delay, 0.003)      # valid, applied
        self.assertEqual(c.mode, 'normal')        # unknown mode, ignored

    def test_partial_colours_are_all_or_nothing(self):
        self.write({'red': 10, 'green': 20})
        c.loadState(self.path)
        self.assertEqual((c.red_dutycycle, c.green_dutycycle, c.blue_dutycycle), (50, 50, 50))

    def test_save_failure_does_not_raise(self):
        c.saveState(os.path.join(self.dir, 'no', 'such', 'dir', 'state.json'))

    def test_var_thread_saves_after_command(self):
        old = c.STATE_FILE
        c.STATE_FILE = self.path
        try:
            c.exit_event.clear()
            drain()
            c.CommandQueue.put(('dutycycle', 'green', 33))
            t = c.varThread()
            t.start()
            time.sleep(0.4)
            c.exit_event.set()
            t.join(2)
            c.exit_event.clear()
        finally:
            c.STATE_FILE = old
        with open(self.path) as f:
            self.assertEqual(json.load(f)['green'], 33)


class ThreadTests(unittest.TestCase):
    def test_var_thread_stops_and_digits_are_ints(self):
        c.exit_event.clear()
        t = c.varThread()
        t.start()
        time.sleep(0.3)
        self.assertIsInstance(c.tenshours, int)
        self.assertIsInstance(c.tensseconds, int)
        c.exit_event.set()
        t.join(2)
        self.assertFalse(t.is_alive())
        c.exit_event.clear()


if __name__ == '__main__':
    unittest.main()
