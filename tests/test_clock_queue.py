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
import backlight  # noqa: E402
import clock_queue as c  # noqa: E402


def fresh_lights():
    #A backlight engine with default settings and no local scene file.
    c.lights = backlight.Engine(user_path=os.path.join(os.path.dirname(__file__), 'no-such-file'))


def drain():
    while not c.CommandQueue.empty():
        c.CommandQueue.get_nowait()


class ApiTests(unittest.TestCase):
    def setUp(self):
        drain()
        fresh_lights()
        self.client = c.create_app().test_client()

    def put(self, path):
        return self.client.put(path)

    def test_version(self):
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_settings_are_queued(self):
        for path, reply, command in (
                ('/scene/ocean', {'scene': 'ocean'}, ('scene', None, 'ocean')),
                ('/colour/120,50,75', {'colour': '120,50,75'}, ('colour', None, (120, 50, 75))),
                ('/colour/0000FF', {'colour': '240,100,100'}, ('colour', None, (240, 100, 100))),
                ('/brightness/80', {'brightness': 80}, ('brightness', None, 80)),
                ('/brightness/OFF', {'brightness': 0}, ('brightness', None, 0)),
                ('/speed/250', {'speed': 250}, ('speed', None, 250)),
                ('/hourly_sweep/off', {'hourly_sweep': 'OFF'}, ('hourly_sweep', None, False))):
            r = self.put(path)
            self.assertEqual((r.status_code, r.get_json()), (200, reply), path)
            self.assertEqual(c.CommandQueue.get_nowait(), command)

    def test_bad_settings(self):
        for path in ('/scene/nope', '/colour/pink', '/colour/400,0,0', '/brightness/101',
                     '/brightness/nan', '/speed/5', '/speed/inf', '/hourly_sweep/maybe',
                     '/alert/nope', '/solar/surplus/lots', '/solar/surplus/nan'):
            self.assertEqual(self.put(path).status_code, 400, path)
        self.assertTrue(c.CommandQueue.empty())

    def test_alert_and_surplus_skip_the_queue(self):
        self.assertEqual(self.put('/alert/doorbell').status_code, 200)
        self.assertEqual(c.lights.playing(), 'doorbell')
        self.assertEqual(self.put('/alert/off').status_code, 200)
        self.assertIsNone(c.lights.playing())
        r = self.put('/solar/surplus/-250')
        self.assertEqual((r.status_code, r.get_json()), (200, {'surplus': -250}))
        self.assertEqual(self.put('/solar/surplus/1.2 kW').get_json(), {'surplus': 1200})
        self.assertTrue(c.CommandQueue.empty())

    def test_scene_list(self):
        names = self.client.get('/scenes').get_json()['scenes']
        self.assertIn('solar', names)
        self.assertIn('solid', names)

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
        self.assertEqual(self.put('/brightness/1').status_code, 503)
        # Consumer still works afterwards (the old lock bug would hang here).
        c.applyCommand(c.CommandQueue.get_nowait())
        self.assertEqual(self.put('/mode/normal').status_code, 200)


class CommandTests(unittest.TestCase):
    def setUp(self):
        fresh_lights()
        c.mode = 'normal'
        c.on_delay, c.off_delay = 0.01, 0

    def test_lowpower_keeps_accepting_settings(self):
        c.applyCommand(('mode', 'lowpower', 0))
        self.assertEqual((c.on_delay, c.off_delay), (0.005, 0.005))
        c.applyCommand(('brightness', None, 99))
        c.applyCommand(('scene', None, 'ocean'))
        self.assertEqual(c.lights.render(True), c.LEDS_OFF)
        c.applyCommand(('mode', 'normal', 0))
        self.assertEqual((c.lights.scene, c.lights.brightness), ('ocean', 99))
        self.assertEqual((c.on_delay, c.off_delay), (0.01, 0))

    def test_vanished_scene_does_not_raise(self):
        c.applyCommand(('scene', None, 'gone'))
        self.assertEqual(c.lights.scene, 'solid')

    def test_delay(self):
        c.applyCommand(('delay', 'off', 0.002))
        self.assertEqual(c.off_delay, 0.002)


class SpiTests(unittest.TestCase):
    def setUp(self):
        self.writes = []
        self.leds = c.Backlight()
        self.leds.spi.writebytes = self.writes.append

    def levels(self, data):
        #Decode the SPI bytes back into the value sent for each colour byte.
        body = data[len(c.LED_RESET):-len(c.LED_RESET)]
        out = []
        for i in range(0, len(body), 4):
            value = 0
            for byte in body[i:i + 4]:
                value = value * 4 + c.LED_SPI_PAIRS.index(byte)
            out.append(value)
        return out

    def test_each_led_gets_its_own_gamma_corrected_colour(self):
        self.leds.show([(255, 0, 0), (0, 255, 0), (0, 0, 255), (128, 128, 128), (0, 0, 0), (255, 255, 255)])
        half = c.LED_GAMMA[128]
        self.assertTrue(50 < half < 60, half)
        self.assertEqual(self.levels(self.writes[0]),
                         [255, 0, 0, 0, 255, 0, 0, 0, 255, half, half, half, 0, 0, 0, 255, 255, 255])

    def test_unchanged_frames_are_written_only_on_refresh(self):
        red = [(255, 0, 0)] * 6
        self.leds.show(red, False)
        self.leds.show(red, False)
        self.assertEqual(len(self.writes), 1)
        self.leds.show(red, True)
        self.leds.show(c.LEDS_OFF, False)
        self.assertEqual(len(self.writes), 3)

    def test_thread_renders_at_the_frame_rate(self):
        fresh_lights()
        frames = []

        def slow_render(low_power):
            frames.append(1)
            time.sleep(0.02)        # half a frame's worth of work
            return c.LEDS_OFF

        c.lights.render = slow_render
        c.MyBacklight = self.leds
        c.exit_event.clear()
        t = c.backlightThread()
        t.start()
        time.sleep(1)
        c.exit_event.set()
        t.join(2)
        c.exit_event.clear()
        # 25 a second; sleeping a full frame after each would give about 17
        self.assertTrue(20 <= len(frames) <= 27, len(frames))

    def test_thread_switches_the_leds_off_on_exit(self):
        fresh_lights()
        c.MyBacklight = self.leds
        c.exit_event.clear()
        t = c.backlightThread()
        t.start()
        time.sleep(0.2)
        c.exit_event.set()
        t.join(2)
        c.exit_event.clear()
        self.assertGreaterEqual(len(self.writes), 2)
        self.assertNotEqual(self.levels(self.writes[0]), [0] * 18)
        self.assertEqual(self.levels(self.writes[-1]), [0] * 18)


class StateTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'state.json')
        self.reset()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def reset(self):
        fresh_lights()
        c.mode = 'normal'
        c.on_delay, c.off_delay = 0.01, 0

    def write(self, obj):
        with open(self.path, 'w') as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))

    def test_round_trip(self):
        for command in (('scene', None, 'ocean'), ('colour', None, (200.0, 50.0, 90.0)),
                        ('brightness', None, 80), ('speed', None, 150),
                        ('hourly_sweep', None, False), ('delay', 'off', 0.002)):
            c.applyCommand(command)
        before = c.getState()
        c.saveState(self.path)
        self.assertFalse(os.path.exists(self.path + '.tmp'))
        self.reset()
        self.assertNotEqual(c.getState(), before)
        self.assertTrue(c.loadState(self.path))
        self.assertEqual(c.getState(), before)
        self.assertEqual(before['hourly_sweep'], 'OFF')

    def test_lowpower_survives_restart(self):
        c.applyCommand(('brightness', None, 70))
        c.applyCommand(('mode', 'lowpower', 0))
        c.saveState(self.path)
        self.reset()
        c.loadState(self.path)
        self.assertEqual((c.mode, c.lights.brightness), ('lowpower', 70))

    def test_missing_file_keeps_defaults(self):
        self.assertFalse(c.loadState(self.path))
        self.assertEqual(c.getState(), {
            'mode': 'normal', 'scene': 'solid', 'colour': '30,100,100', 'brightness': 50,
            'speed': 100, 'hourly_sweep': 'ON', 'on_delay': 0.01, 'off_delay': 0})

    def test_corrupt_file_keeps_defaults(self):
        for junk in ('{not json', '', '[1, 2]', '"hi"'):
            self.write(junk)
            self.assertFalse(c.loadState(self.path), junk)
            self.assertEqual((c.lights.brightness, c.on_delay), (50, 0.01))

    def test_invalid_values_are_ignored_individually(self):
        self.write({'mode': 'turbo', 'scene': ['x'], 'colour': 7, 'brightness': True,
                    'speed': 900, 'hourly_sweep': 'maybe', 'on_delay': 5, 'off_delay': 0.003})
        c.loadState(self.path)
        state = c.getState()
        self.assertEqual(state.pop('off_delay'), 0.003)     # valid, applied
        self.reset()
        expected = c.getState()
        del expected['off_delay']
        self.assertEqual(state, expected)

    def test_missing_saved_scene_falls_back_to_solid(self):
        self.write({'scene': 'gone', 'brightness': 20})
        c.loadState(self.path)
        self.assertEqual((c.lights.scene, c.lights.brightness), ('solid', 20))

    def test_save_failure_does_not_raise(self):
        c.saveState(os.path.join(self.dir, 'no', 'such', 'dir', 'state.json'))

    def run_var_thread(self, submit):
        #Run varThread over some commands; returns how often it saved.
        saves = []
        old_file, old_save = c.STATE_FILE, c.saveState
        c.STATE_FILE = self.path
        c.saveState = lambda: (saves.append(1), old_save(self.path))
        try:
            c.exit_event.clear()
            drain()
            submit()
            t = c.varThread()
            t.start()
            time.sleep(0.4)
            c.exit_event.set()
            t.join(2)
            c.exit_event.clear()
        finally:
            c.STATE_FILE, c.saveState = old_file, old_save
        return len(saves)

    def test_queued_commands_are_drained_and_saved_once(self):
        def submit():
            for level in range(10):
                c.submitCommand('brightness', None, str(level * 10))
        self.assertEqual(self.run_var_thread(submit), 1)
        self.assertTrue(c.CommandQueue.empty())
        with open(self.path) as f:
            self.assertEqual(json.load(f)['brightness'], 90)

    def test_surplus_and_alerts_never_write_the_state_file(self):
        def submit():
            c.submitCommand('surplus', None, '900')
            c.submitCommand('alert', None, 'warning')
        self.assertEqual(self.run_var_thread(submit), 0)
        self.assertFalse(os.path.exists(self.path))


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
