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


if __name__ == '__main__':
    unittest.main()
