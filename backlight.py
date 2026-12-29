"""Backlight effects, scenes and state for the six LEDs under the tubes.

A scene (scenes.json) names an effect and its parameters. An Engine holds the
current scene and modifiers, and render() returns six (r, g, b) colours, left
to right (tens of hours first, which is also LED 0 of the chain). The colours
are 0-255 *before* gamma correction: clock_queue.Backlight.show() applies GAMMA
on the way to the LEDs.

This module knows nothing about GPIO, SPI, Flask or MQTT, so it can be tested
(and previewed, see tools/preview_backlight.py) anywhere. See docs/SCENES.md.
"""
from __future__ import print_function, division

import colorsys
import datetime
import json
import math
import os
import random
import re
import threading
import time

TUBES = 6
GAMMA = 2.2             # applied by clock_queue.Backlight.show(), so that fades look even
CROSSFADE = 1.0         # seconds to blend from one scene to the next

SPEED_RANGE = (10, 400)             # percent; 100 = as designed
DEFAULT_SCENE = 'solid'
DEFAULT_COLOUR = (30.0, 100.0, 100.0)   # warm orange, as (hue, saturation, brightness)
DEFAULT_BRIGHTNESS = 50
DEFAULT_SPEED = 100

HERE = os.path.dirname(os.path.abspath(__file__))
SHIPPED_SCENES = os.path.join(HERE, 'scenes.json')
USER_SCENES = os.environ.get('NIXIE_SCENES_FILE', os.path.join(HERE, 'nixieclock_scenes.json'))

BLACK = (0.0, 0.0, 0.0)
_NAME = re.compile(r'^[A-Za-z0-9_-]+\Z')
_HEX = re.compile(r'^#?([0-9a-fA-F]{6})\Z')

# Python 2 has no monotonic clock.
_monotonic = getattr(time, 'monotonic', time.time)
try:
    _STRINGS = (basestring,)        # Python 2: json gives unicode
except NameError:
    _STRINGS = (str,)


# -- values ------------------------------------------------------------------

def _number(raw, message):
    """A finite float from a number or string, else ValueError(message)."""
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(message)
    if math.isnan(value) or math.isinf(value):
        raise ValueError(message)
    return value


def hex_to_rgb(text):
    """'#rrggbb' (the # is optional) to three floats 0-1."""
    match = _HEX.match(text)
    if not match:
        raise ValueError("Invalid Colour")
    return tuple(int(match.group(1)[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def hsb_to_rgb(hsb):
    h, s, b = hsb
    return colorsys.hsv_to_rgb((h / 360.0) % 1.0, s / 100.0, b / 100.0)


def parse_colour(raw):
    """'h,s,b' (0-360, 0-100, 0-100) or 'RRGGBB' to an (h, s, b) tuple."""
    text = raw.strip()
    if ',' not in text:
        h, s, v = colorsys.rgb_to_hsv(*hex_to_rgb(text))
        return (round(h * 360, 1), round(s * 100, 1), round(v * 100, 1))
    parts = text.split(',')
    if len(parts) != 3:
        raise ValueError("Invalid Colour")
    values = tuple(_number(p, "Invalid Colour") for p in parts)
    for value, high in zip(values, (360, 100, 100)):
        if not 0 <= value <= high:
            raise ValueError("Invalid Colour")
    return tuple(round(v, 1) for v in values)


def format_colour(hsb):
    return ','.join('%g' % v for v in hsb)


def parse_brightness(raw):
    """0-100, or ON (=100) / OFF (=0)."""
    text = str(raw).strip().upper()
    text = {'ON': '100', 'OFF': '0'}.get(text, text)
    value = _number(text, "Invalid Brightness")
    if not 0 <= value <= 100:
        raise ValueError("Brightness must be between 0 and 100")
    return int(round(value))


def parse_speed(raw):
    value = _number(raw, "Invalid Speed")
    if not SPEED_RANGE[0] <= value <= SPEED_RANGE[1]:
        raise ValueError("Speed must be between %s and %s" % SPEED_RANGE)
    return int(round(value))


# -- colour maths ------------------------------------------------------------

def clamp(value):
    return max(0.0, min(1.0, value))


def scale(colour, level):
    return tuple(c * level for c in colour)


def mix(a, b, amount):
    """a at amount 0, b at amount 1."""
    return tuple(x + (y - x) * amount for x, y in zip(a, b))


def along(colours, position):
    """The colour at position 0-1 of a blend through the list."""
    if len(colours) == 1:
        return colours[0]
    place = clamp(position) * (len(colours) - 1)
    index = min(int(place), len(colours) - 2)
    return mix(colours[index], colours[index + 1], place - index)


def around(colours, position):
    """As along(), but the list wraps round; position repeats every 1."""
    return along(list(colours) + [colours[0]], position % 1.0)


# -- effects -----------------------------------------------------------------

class Context(object):
    """Everything an effect may look at. An effect returns six (r, g, b)
    tuples of floats 0-1, left to right."""

    def __init__(self, t, clock, now, base, params, rng, scratch):
        self.t = t                  # animation time: seconds, scaled by speed
        self.clock = clock          # monotonic seconds, not scaled
        self.now = now              # local datetime
        self.digits = [d for n in (now.hour, now.minute, now.second) for d in divmod(n, 10)]
        self.base = base            # the colour set over MQTT / HTTP, as rgb
        self.params = params
        self.rng = rng
        self.scratch = scratch      # kept between frames, emptied when the scene changes

    def colour(self, value):
        return self.base if value == 'base' else value

    @property
    def colours(self):
        return [self.colour(c) for c in self.params['colours']]


class Effect(object):
    def __init__(self, render, params, colours):
        self.render = render
        self.params = params        # name -> (default, low, high)
        self.colours = colours      # (default list, fewest, most), or None


EFFECTS = {}


def effect(name, params=None, colours=None):
    def register(function):
        EFFECTS[name] = Effect(function, params or {}, colours)
        return function
    return register


@effect('solid', colours=(['base'], 1, 1))
def solid(ctx):
    return ctx.colours * TUBES


@effect('pairs', colours=(['base', '#ffffff', 'base'], 3, 3))
def pairs(ctx):
    return [colour for colour in ctx.colours for _ in range(2)]


@effect('gradient', colours=(['base', '#ff0080'], 2, 6))
def gradient(ctx):
    return [along(ctx.colours, i / (TUBES - 1)) for i in range(TUBES)]


@effect('rainbow', {'period': (30, 1, 3600), 'spread': (1.0, 0, 4),
                    'saturation': (100, 0, 100)})
def rainbow(ctx):
    drift = ctx.t / ctx.params['period']
    saturation = ctx.params['saturation'] / 100.0
    return [colorsys.hsv_to_rgb((drift + i / TUBES * ctx.params['spread']) % 1.0, saturation, 1.0)
            for i in range(TUBES)]


@effect('breathe', {'period': (6, 0.5, 600), 'low': (0.15, 0, 1)}, (['base'], 1, 1))
def breathe(ctx):
    swell = 0.5 - 0.5 * math.cos(2 * math.pi * ctx.t / ctx.params['period'])
    low = ctx.params['low']
    return [scale(ctx.colours[0], low + (1 - low) * swell)] * TUBES


@effect('candle', {'period': (0.12, 0.02, 10), 'depth': (0.5, 0, 1)}, (['#ff8c1a'], 1, 6))
def candle(ctx):
    s = ctx.scratch
    if 'level' not in s:
        s.update(level=[1.0] * TUBES, target=[1.0] * TUBES, due=[ctx.t] * TUBES, t=ctx.t)
    step = ctx.t - s['t']
    s['t'] = ctx.t
    period = ctx.params['period']
    frame = []
    for i in range(TUBES):
        if ctx.t >= s['due'][i]:
            # squared, so that deep dips are rare
            s['target'][i] = 1.0 - ctx.params['depth'] * ctx.rng.random() ** 2
            s['due'][i] = ctx.t + period * ctx.rng.uniform(0.5, 1.5)
        s['level'][i] += (s['target'][i] - s['level'][i]) * (1 - math.exp(-step / (period / 2)))
        colours = ctx.colours
        frame.append(scale(colours[i % len(colours)], s['level'][i]))
    return frame


@effect('wash', {'period': (20, 1, 3600), 'spread': (0.5, 0, 4)}, (['base', '#0040ff'], 2, 8))
def wash(ctx):
    drift = ctx.t / ctx.params['period']
    return [around(ctx.colours, i / TUBES * ctx.params['spread'] - drift) for i in range(TUBES)]


@effect('twinkle', {'period': (2.0, 0.2, 60), 'rate': (1.5, 0, 20), 'background': (0.2, 0, 1)},
        (['base', '#ffffff'], 1, 8))
def twinkle(ctx):
    """The first colour is the background, the rest are what twinkles."""
    s = ctx.scratch
    if 'sparks' not in s:
        s.update(sparks=[None] * TUBES, t=ctx.t)
    step = ctx.t - s['t']
    s['t'] = ctx.t
    colours = ctx.colours
    period = ctx.params['period']
    background = scale(colours[0], ctx.params['background'])
    frame = []
    for i in range(TUBES):
        spark = s['sparks'][i]
        if spark is not None and ctx.t - spark[0] >= period:
            spark = None
        if spark is None and ctx.rng.random() < ctx.params['rate'] * step / TUBES:
            spark = (ctx.t, ctx.rng.randrange(1, len(colours)) if len(colours) > 1 else 0)
        s['sparks'][i] = spark
        if spark is None:
            frame.append(background)
        else:
            swell = math.sin(math.pi * (ctx.t - spark[0]) / period)
            frame.append(mix(background, ctx.colour(ctx.params['colours'][spark[1]]), swell))
    return frame


# -- scene files -------------------------------------------------------------

def _colour_value(value):
    if value == 'base':
        return value
    if not isinstance(value, _STRINGS):
        raise ValueError("colour must be '#rrggbb' or 'base'")
    return hex_to_rgb(value)


def _in_range(key, value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError("%s must be a number from %s to %s" % (key, low, high))
    return value


def build_entry(spec):
    """Validate one scene from a scene file and fill in its defaults."""
    if not isinstance(spec, dict):
        raise ValueError("not an object")
    name = spec.get('effect')
    if not isinstance(name, _STRINGS) or name not in EFFECTS:
        raise ValueError("unknown effect %r" % (name,))
    kind = EFFECTS[name]
    params = dict((key, default) for key, (default, low, high) in kind.params.items())
    if kind.colours:
        params['colours'] = [_colour_value(c) for c in kind.colours[0]]
    for key, value in spec.items():
        if key == 'effect':
            continue
        elif key in kind.params:
            params[key] = _in_range(key, value, *kind.params[key][1:])
        elif key == 'colours' and kind.colours:
            fewest, most = kind.colours[1:]
            if not isinstance(value, list) or not fewest <= len(value) <= most:
                raise ValueError("%s needs %s to %s colours" % (name, fewest, most))
            params[key] = [_colour_value(c) for c in value]
        else:
            raise ValueError("unknown setting %r for %s" % (key, name))
    return {'effect': name, 'params': params}


def read_scene_file(path):
    """The file's contents, {} if there is no file, or None if it is unusable."""
    try:
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        return data
    except (IOError, OSError) as e:
        if not os.path.exists(path):
            return {}
        print("Could not read scenes from", path, ":", e)
    except Exception as e:      # bad JSON, bad encoding, absurd nesting
        print("Ignoring unreadable scene file", path, ":", e)
    return None


def build_entries(data, section, into, path):
    """Add the valid entries of one section of a scene file to `into`."""
    entries = data.get(section, {})
    if not isinstance(entries, dict):
        print("Ignoring", section, "in", path, ": not an object")
        return
    for name, spec in entries.items():
        try:
            if not _NAME.match(name) or name == 'off':
                raise ValueError("names use letters, digits, - and _ (and 'off' is reserved)")
            into[str(name)] = build_entry(spec)
        except Exception as e:
            print("Skipping", section, "entry", repr(name), "in", path, ":", e)


def _signature(path):
    try:
        info = os.stat(path)
        return (info.st_mtime, info.st_size)
    except OSError:
        return None


# -- the engine --------------------------------------------------------------

class Engine(object):
    """The backlight's settings and animation. Thread safe: the setters are
    called from other threads while render() runs."""

    def __init__(self, clock=_monotonic, seed=None, now=datetime.datetime.now,
                 shipped_path=SHIPPED_SCENES, user_path=USER_SCENES):
        self.clock = clock
        self.now = now
        self.rng = random.Random(seed)
        self.shipped_path = shipped_path
        self.user_path = user_path
        self.lock = threading.RLock()

        self.scene = DEFAULT_SCENE
        self.colour = DEFAULT_COLOUR
        self.brightness = DEFAULT_BRIGHTNESS
        self.speed = DEFAULT_SPEED

        self._t = 0.0               # animation time
        self._last = None           # monotonic time of the last frame
        self._scratch = {}
        self._frame = None          # last scene frame, for the crossfade
        self._fade = None           # (frame to fade from, start time)
        self._failed = set()        # effects already reported as failing

        self._shipped = read_scene_file(shipped_path) or {}
        self._user = {}
        self._user_signature = None
        self.scenes = {}
        self._load()

    # -- scene files --

    def _load(self):
        self._user_signature = _signature(self.user_path)
        data = read_scene_file(self.user_path)
        if data is not None:        # keep the last good version of a broken file
            self._user = data
        scenes = {DEFAULT_SCENE: build_entry({'effect': 'solid'})}
        for source, path in ((self._shipped, self.shipped_path), (self._user, self.user_path)):
            build_entries(source, 'scenes', scenes, path)
        self.scenes = scenes

    def reload_if_changed(self):
        """Re-read the user's scene file if it has changed. True if the list of
        scenes (or the current one) changed, so it needs publishing again."""
        with self.lock:
            if _signature(self.user_path) == self._user_signature:
                return False
            names, scene = self.scene_names(), self.scene
            old = self.scenes.get(scene)
            self._load()
            if scene not in self.scenes:
                self._change_scene(DEFAULT_SCENE)
            elif self.scenes[scene] != old:
                self._change_scene(scene)
            return names != self.scene_names() or scene != self.scene

    def scene_names(self):
        with self.lock:
            return sorted(self.scenes)

    # -- settings --

    def _change_scene(self, name):
        self.scene = name
        self._scratch = {}
        if self._frame is not None:
            self._fade = (self._frame, self.clock())

    def set_scene(self, name):
        with self.lock:
            if name not in self.scenes:
                raise ValueError("Unknown Scene")
            if name != self.scene:
                self._change_scene(name)

    def set_colour(self, hsb):
        with self.lock:
            self.colour = tuple(hsb)

    def set_brightness(self, value):
        with self.lock:
            self.brightness = value

    def set_speed(self, value):
        with self.lock:
            self.speed = value

    # -- rendering --

    def _run(self, label, entry, t, scratch, clock, now):
        """One frame of an effect. One that raises is replaced by solid."""
        base = hsb_to_rgb(self.colour)
        try:
            ctx = Context(t, clock, now, base, entry['params'], self.rng, scratch)
            frame = [tuple(clamp(c) for c in colour)
                     for colour in EFFECTS[entry['effect']].render(ctx)]
            if len(frame) != TUBES or any(len(colour) != 3 for colour in frame):
                raise ValueError("did not return %d colours" % TUBES)
            return frame
        except Exception as e:
            if label not in self._failed:
                self._failed.add(label)
                print("Backlight", label, "failed, showing a solid colour instead:", repr(e))
            return [base] * TUBES

    def render(self, low_power=False):
        """Six (r, g, b) colours 0-255, left to right."""
        with self.lock:
            clock, now = self.clock(), self.now()
            step = 0.0 if self._last is None else max(0.0, clock - self._last)
            self._last = clock
            # accumulated, so that changing speed doesn't make a pattern jump
            self._t += step * self.speed / 100.0

            frame = self._run('scene ' + self.scene, self.scenes[self.scene], self._t,
                              self._scratch, clock, now)
            if self._fade is not None:
                old, start = self._fade
                amount = (clock - start) / CROSSFADE
                if amount >= 1:
                    self._fade = None
                else:
                    frame = [mix(a, b, clamp(amount)) for a, b in zip(old, frame)]
            self._frame = frame

            if low_power:
                frame = [BLACK] * TUBES
            level = self.brightness / 100.0
            return [tuple(int(c * level * 255 + 0.5) for c in colour) for colour in frame]
