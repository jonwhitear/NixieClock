"""Tests for backlight.py (no hardware, Flask or MQTT needed).

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import backlight as b  # noqa: E402


class Time(object):
    """A clock and local time the tests move by hand."""

    def __init__(self, when=datetime.datetime(2027, 1, 15, 12, 30, 0)):
        self.seconds = 1000.0
        self.when = when

    def clock(self):
        return self.seconds

    def now(self):
        return self.when

    def pass_(self, seconds):
        self.seconds += seconds
        self.when += datetime.timedelta(seconds=seconds)


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.user = os.path.join(self.dir, 'user.json')
        self.time = Time()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def engine(self, **kw):
        kw.setdefault('user_path', self.user)
        e = b.Engine(clock=self.time.clock, now=self.time.now, seed=1, **kw)
        e.set_brightness(100)
        return e

    def write(self, obj, path=None):
        with open(path or self.user, 'w') as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))

    def advance(self, engine, seconds, step=0.04, **kw):
        frame = engine.render(**kw)
        for _ in range(int(round(seconds / step))):
            self.time.pass_(step)
            frame = engine.render(**kw)
        return frame

    def assertFrame(self, frame):
        self.assertEqual(len(frame), 6)
        for colour in frame:
            self.assertEqual(len(colour), 3)
            for value in colour:
                self.assertTrue(isinstance(value, int) and 0 <= value <= 255, frame)


class ValueTests(unittest.TestCase):
    def test_colour(self):
        self.assertEqual(b.parse_colour('30,100,50'), (30, 100, 50))
        self.assertEqual(b.parse_colour('#FF0000'), (0, 100, 100))
        self.assertEqual(b.parse_colour('0000ff'), (240, 100, 100))
        self.assertEqual(b.format_colour((30.0, 100.0, 12.5)), '30,100,12.5')
        for bad in ('', 'red', '1,2', '1,2,3,4', '361,0,0', '0,101,0', '0,0,-1', 'nan,0,0',
                    '0,inf,0', '#12345', '1234567'):
            with self.assertRaises(ValueError):
                b.parse_colour(bad)

    def test_brightness_and_speed(self):
        self.assertEqual(b.parse_brightness('ON'), 100)
        self.assertEqual(b.parse_brightness('off'), 0)
        self.assertEqual(b.parse_brightness('80.4'), 80)
        self.assertEqual(b.parse_speed(400), 400)
        for bad in ('101', '-1', 'nan', 'inf', 'x', ''):
            with self.assertRaises(ValueError):
                b.parse_brightness(bad)
        for bad in ('9', '401', 'nan', 'ON'):
            with self.assertRaises(ValueError):
                b.parse_speed(bad)

    def test_surplus(self):
        for raw, watts in (('1234', 1234), ('-250', -250), ('1234 W', 1234), ('1.2 kW', 1200),
                           ('-0.5kw', -500), ('1.234E3 W', 1234), ('0', 0)):
            self.assertAlmostEqual(b.parse_surplus(raw), watts, msg=raw)
        for bad in ('', 'W', 'nan', 'inf', 'NULL', '1e9', '12 MW', '1,200', '101 kW'):
            with self.assertRaises(ValueError, msg=bad):
                b.parse_surplus(bad)


class SceneTests(EngineCase):
    def test_every_shipped_scene_gives_six_colours_all_day(self):
        engine = self.engine()
        with open(b.SHIPPED_SCENES) as f:
            shipped = json.load(f)['scenes']
        self.assertEqual(engine.scene_names(), sorted(shipped))    # none were skipped
        for name in engine.scene_names():
            engine.set_scene(name)
            for minute in range(0, 24 * 60, 47):
                self.time.when = datetime.datetime(2027, 1, 15) + datetime.timedelta(
                    minutes=minute, seconds=minute % 60)
                self.time.seconds += 0.7
                self.assertFrame(engine.render())
        self.assertEqual(engine._failed, set())

    def test_static_effects(self):
        engine = self.engine()
        engine.set_colour((0, 100, 100))
        self.assertEqual(engine.render(), [(255, 0, 0)] * 6)
        self.write({'scenes': {'p': {'effect': 'pairs', 'colours': ['base', '#00ff00', '#0000ff']},
                               'g': {'effect': 'gradient', 'colours': ['#000000', '#ff0000']}}})
        engine.reload_if_changed()
        engine.set_scene('p')
        self.assertEqual(self.advance(engine, 1.2),
                         [(255, 0, 0)] * 2 + [(0, 255, 0)] * 2 + [(0, 0, 255)] * 2)
        engine.set_scene('g')
        self.assertEqual([c[0] for c in self.advance(engine, 1.2)], [0, 51, 102, 153, 204, 255])

    def test_brightness_and_low_power(self):
        engine = self.engine()
        engine.set_colour((0, 100, 100))
        engine.set_brightness(50)
        self.assertEqual(engine.render(), [(128, 0, 0)] * 6)
        self.assertEqual(engine.render(low_power=True), [(0, 0, 0)] * 6)
        engine.set_colour((240, 100, 100))      # accepted in low power, shown after
        self.assertEqual(engine.render(), [(0, 0, 128)] * 6)

    def test_crossfade(self):
        engine = self.engine()
        engine.set_colour((0, 100, 100))
        self.write({'scenes': {'blue': {'effect': 'solid', 'colours': ['#0000ff']}}})
        engine.reload_if_changed()
        engine.render()
        engine.set_scene('blue')
        half = self.advance(engine, 0.5)[0]
        self.assertTrue(100 < half[0] < 155 and 100 < half[2] < 155, half)
        self.assertEqual(self.advance(engine, 0.6), [(0, 0, 255)] * 6)

    def test_speed_change_does_not_jump(self):
        engine = self.engine()
        engine.set_scene('rainbow')
        before = self.advance(engine, 7)
        engine.set_speed(400)
        self.assertEqual(engine.render(), before)       # same instant, same picture
        self.time.pass_(0.04)
        after = engine.render()
        for x, y in zip(before, after):
            self.assertLess(max(abs(i - j) for i, j in zip(x, y)), 25)

    def test_unknown_scene(self):
        with self.assertRaises(ValueError):
            self.engine().set_scene('nope')

    def test_bad_user_file_keeps_shipped_scenes(self):
        for junk in ('{not json', '', '[1]', '{"scenes": [1]}', '{"scenes": {"x": 1}}'):
            self.write(junk)
            self.assertIn('ocean', self.engine().scene_names(), junk)
            self.assertNotIn('x', self.engine().scene_names(), junk)

    def test_solid_is_built_in(self):
        self.write('nonsense', os.path.join(self.dir, 'shipped.json'))
        self.write('nonsense')
        engine = self.engine(shipped_path=os.path.join(self.dir, 'shipped.json'))
        self.assertEqual(engine.scene_names(), ['solid'])
        self.assertFrame(engine.render())

    def test_invalid_entries_are_skipped_one_by_one(self):
        bad = {'a': {'effect': 'laser'}, 'b': {'effect': 'solid', 'colours': []},
               'c': {'effect': 'solid', 'colours': ['red']},
               'd': {'effect': 'breathe', 'period': 0},
               'e': {'effect': 'breathe', 'period': True},
               'f': {'effect': 'breathe', 'perlod': 3}, 'g': {'effect': ['solid']},
               'has,comma': {'effect': 'solid'}, 'off': {'effect': 'solid'},
               'ocean': {'effect': 'laser'},                    # leaves the shipped one
               'mine': {'effect': 'solid', 'colours': ['00ff00']}}
        self.write({'scenes': bad})
        engine = self.engine()
        self.assertEqual(set(engine.scene_names()) - set(self.engine(user_path='/none').scene_names()),
                         {'mine'})
        self.assertEqual(engine.scenes['ocean']['effect'], 'wash')

    def test_reload(self):
        engine = self.engine()
        self.assertFalse(engine.reload_if_changed())
        self.write({'scenes': {'mine': {'effect': 'solid', 'colours': ['#00ff00']}}})
        self.assertTrue(engine.reload_if_changed())
        engine.set_scene('mine')
        self.write('{half an edit')
        self.assertFalse(engine.reload_if_changed())    # last good version kept
        self.assertEqual(engine.scene, 'mine')
        os.remove(self.user)
        self.assertTrue(engine.reload_if_changed())
        self.assertEqual(engine.scene, 'solid')

    def test_effect_that_raises_shows_solid(self):
        def broken(ctx):
            raise RuntimeError("bug")
        b.EFFECTS['broken'] = b.Effect(broken, {}, None)
        try:
            self.write({'scenes': {'x': {'effect': 'broken'}}})
            engine = self.engine()
            engine.set_scene('x')
            engine.set_colour((0, 100, 100))
            self.assertEqual(engine.render(), [(255, 0, 0)] * 6)
            self.assertEqual(engine.render(), [(255, 0, 0)] * 6)
            self.assertEqual(engine._failed, {'scene x'})
        finally:
            del b.EFFECTS['broken']


class TimeEffectTests(EngineCase):
    def scene(self, name, when=None):
        if when:
            self.time.when = when
        engine = self.engine()
        engine.set_hourly_sweep(False)
        engine.set_scene(name)
        engine.set_colour((0, 100, 100))
        return engine

    def test_digits(self):
        frame = self.scene('digits', datetime.datetime(2027, 1, 15, 1, 23, 45)).render()
        palette = [tuple(int(c * 255 + 0.5) for c in colour)
                   for colour in b.build_entry({'effect': 'digits'})['params']['colours']]
        self.assertEqual(frame, [palette[d] for d in (0, 1, 2, 3, 4, 5)])

    def test_pulse(self):
        engine = self.scene('pulse', datetime.datetime(2027, 1, 15, 1, 23, 45))
        rest = engine.render()
        self.assertEqual(len(set(rest)), 1)
        self.time.pass_(1)
        frame = engine.render()
        self.assertEqual(frame[:5], rest[:5])
        self.assertEqual(frame[5], (255, 0, 0))
        self.time.pass_(0.9)
        self.assertTrue(rest[5][0] < engine.render()[5][0] < 255)

    def test_sweep_follows_the_seconds(self):
        engine = self.scene('sweep')
        brightest = []
        for second in (8, 30, 52):
            self.time.when = datetime.datetime(2027, 1, 15, 12, 30, second)
            reds = [c[0] for c in engine.render()]
            brightest.append(reds.index(max(reds)))
        self.assertTrue(brightest[0] < brightest[1] < brightest[2], brightest)

    def test_daylight(self):
        self.write({'scenes': {'d': {'effect': 'daylight', 'times': [
            ['18:00', '#000000'], ['06:00', '#ff0000']]}}})
        engine = self.scene('d')
        for hour, red in ((6, 255), (12, 128), (18, 0), (0, 128)):
            self.time.when = datetime.datetime(2027, 1, 15, hour)
            self.assertEqual(engine.render()[0], (red, 0, 0), hour)

    def test_bad_times(self):
        for times in ([], 'x', [['25:00', '#000000']], [['06:00']], [[6, '#000000']]):
            with self.assertRaises(ValueError):
                b.build_entry({'effect': 'daylight', 'times': times})


AMBER, GREEN, RED, NO_DATA = (255, 140, 0), (0, 255, 0), (255, 0, 0), (0, 0, 96)


class SolarTests(EngineCase):
    def setUp(self):
        EngineCase.setUp(self)
        self.e = self.engine()
        self.e.set_hourly_sweep(False)
        self.e.set_scene('solar')
        self.faint = 0.04 ** (1 / b.GAMMA)

    def show(self, watts):
        self.e.set_surplus(watts)
        return self.advance(self.e, 6, step=0.1)

    def bar(self, colour, *lit):
        lit = list(lit) + [0] * (6 - len(lit))
        return [tuple(int(c * (self.faint + (1 - self.faint) * f) + 0.5) for c in colour)
                for f in lit]

    def assertNear(self, frame, expected):
        for got, want in zip(frame, expected):
            self.assertLessEqual(max(abs(x - y) for x, y in zip(got, want)), 1, (frame, expected))

    def test_levels(self):
        self.assertNear(self.show(-3000), [RED] * 6)
        self.assertNear(self.show(-250), self.bar(RED, 0.5))
        self.assertNear(self.show(0), self.bar(AMBER))
        self.assertNear(self.show(125), self.bar(AMBER, 0.5))
        self.assertNear(self.show(750), self.bar(AMBER, 1, 1, 1))
        self.assertNear(self.show(1499), self.bar(AMBER, 1, 1, 1, 1, 1, 0.996))
        self.assertNear(self.show(1500), [GREEN] * 6)
        self.assertNear(self.show(1450), [GREEN] * 6)
        self.assertNear(self.show(1399), self.bar(AMBER, 1, 1, 1, 1, 1, 0.596))
        self.assertNear(self.show(1450), self.bar(AMBER, 1, 1, 1, 1, 1, 0.8))

    def test_faint_glow_survives_gamma_at_default_brightness(self):
        self.e.set_brightness(50)
        unlit = self.show(0)[5]
        self.assertGreaterEqual(int(round((unlit[0] / 255.0) ** b.GAMMA * 255)), 1)

    def test_smooth_change(self):
        self.show(0)
        self.e.set_surplus(1500)
        self.assertNear([self.e.render()[0]], self.bar(AMBER))
        half = self.advance(self.e, 0.5)[5]
        self.assertTrue(0 < half[1] < 255, half)
        self.assertGreater(self.advance(self.e, 1.5)[5][1], 240)

    def test_no_data_and_stale(self):
        self.assertEqual(self.e.render(), [NO_DATA] * 6)
        self.show(1600)
        self.time.pass_(590)
        self.assertNear(self.advance(self.e, 3), [GREEN] * 6)
        self.time.pass_(2)
        self.assertNear(self.advance(self.e, 6, step=0.1), [NO_DATA] * 6)
        self.assertNear(self.show(1450), self.bar(AMBER, 1, 1, 1, 1, 1, 0.8))


class AlertTests(EngineCase):
    def setUp(self):
        EngineCase.setUp(self)
        self.write({'alerts': {
            'red': {'effect': 'solid', 'colours': ['#ff0000'], 'duration': 2},
            'green': {'effect': 'solid', 'colours': ['#00ff00'], 'duration': 2},
            'night': {'effect': 'solid', 'colours': ['#ff0000'], 'duration': 2,
                      'in_lowpower': True}}})
        self.e = self.engine()
        self.e.set_colour((240, 100, 100))
        self.blue, self.red = [(0, 0, 255)] * 6, [(255, 0, 0)] * 6

    def test_start_and_expiry(self):
        self.e.set_alert('red')
        self.assertEqual(self.e.render(), self.red)
        self.assertEqual(self.advance(self.e, 1.9), self.red)
        self.assertEqual(self.advance(self.e, 0.2), self.blue)
        self.assertIsNone(self.e.playing())

    def test_cancel_and_replace(self):
        self.e.set_alert('red')
        self.advance(self.e, 1.5)
        self.e.set_alert('green')
        self.assertEqual(self.advance(self.e, 1.5), [(0, 255, 0)] * 6)
        self.e.set_alert('off')
        self.assertEqual(self.e.render(), self.blue)

    def test_brightness_applies(self):
        self.e.set_brightness(0)
        self.e.set_alert('red')
        self.assertEqual(self.e.render(), [(0, 0, 0)] * 6)

    def test_low_power(self):
        self.e.set_alert('red')
        self.assertEqual(self.e.render(low_power=True), [(0, 0, 0)] * 6)
        self.e.set_alert('night')
        self.assertEqual(self.e.render(low_power=True), self.red)

    def test_unknown(self):
        with self.assertRaises(ValueError):
            self.e.set_alert('nope')

    def test_alert_needs_duration_and_sweep_once_is_alert_only(self):
        with self.assertRaises(ValueError):
            b.build_entry({'effect': 'flash'}, alert=True)
        with self.assertRaises(ValueError):
            b.build_entry({'effect': 'sweep_once'})

    def test_flash_follows_speed(self):
        self.e.set_alert('doorbell')
        self.e.render()
        self.assertEqual(self.advance(self.e, 0.32), [(0, 0, 0)] * 6)
        self.e.set_speed(200)
        self.e.set_alert('doorbell')
        self.e.render()
        self.assertEqual(self.advance(self.e, 0.16), [(0, 0, 0)] * 6)


class HourlySweepTests(EngineCase):
    def setUp(self):
        EngineCase.setUp(self)
        self.time.when = datetime.datetime(2027, 1, 15, 12, 59, 59)
        self.e = self.engine()
        self.e.set_colour((240, 100, 100))

    def over_the_hour(self, **kw):
        self.e.render(**kw)
        self.advance(self.e, 2.5, **kw)
        return self.e.playing()

    def test_plays_when_the_hour_changes(self):
        self.assertEqual(self.over_the_hour(), 'hourly_sweep')
        frame = self.e.render()
        self.assertTrue(any(c[0] > 0 for c in frame), frame)    # white glow
        self.assertIn((0, 0, 255), frame)                       # over the scene
        self.assertEqual(self.advance(self.e, 3), [(0, 0, 255)] * 6)
        self.assertIsNone(self.e.playing())

    def test_glow_crosses_left_to_right(self):
        self.e.set_alert('hourly_sweep')
        self.e.render()
        brightest = []
        for _ in range(3):
            reds = [c[0] for c in self.advance(self.e, 0.72)]
            brightest.append(reds.index(max(reds)))
        self.assertTrue(brightest[0] < brightest[1] < brightest[2], brightest)

    def test_not_at_startup(self):
        self.time.when = datetime.datetime(2027, 1, 15, 13, 0, 0)
        self.e.render()
        self.assertIsNone(self.e.playing())

    def test_not_when_switched_off_but_can_be_asked_for(self):
        self.e.set_hourly_sweep(False)
        self.assertIsNone(self.over_the_hour())
        self.e.set_hourly_sweep(True)       # no late sweep
        self.e.render()
        self.assertIsNone(self.e.playing())
        self.e.set_hourly_sweep(False)
        self.e.set_alert('hourly_sweep')
        self.assertEqual(self.e.playing(), 'hourly_sweep')

    def test_dark_in_low_power(self):
        self.e.render(low_power=True)
        for _ in range(100):
            self.time.pass_(0.04)
            self.assertEqual(self.e.render(low_power=True), [(0, 0, 0)] * 6)
        self.time.pass_(5)
        self.e.render()
        self.assertIsNone(self.e.playing())     # nor on leaving it

    def test_does_not_interrupt_another_alert(self):
        self.e.set_alert('warning')
        self.assertEqual(self.over_the_hour(), 'warning')


if __name__ == '__main__':
    unittest.main()
