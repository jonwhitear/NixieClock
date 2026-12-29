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
SURPLUS_LIMIT = 100000      # watts; anything beyond this is a mistake
HOURLY_ALERT = 'hourly_sweep'

HERE = os.path.dirname(os.path.abspath(__file__))
SHIPPED_SCENES = os.path.join(HERE, 'scenes.json')
USER_SCENES = os.environ.get('NIXIE_SCENES_FILE', os.path.join(HERE, 'nixieclock_scenes.json'))

BLACK = (0.0, 0.0, 0.0)
_NAME = re.compile(r'^[A-Za-z0-9_-]+\Z')
_SURPLUS = re.compile(r'^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(k?W)?\s*\Z', re.I)
_TIME = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)\Z')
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
        return (int(round(h * 360)), int(round(s * 100)), int(round(v * 100)))
    parts = text.split(',')
    if len(parts) != 3:
        raise ValueError("Invalid Colour")
    values = tuple(_number(p, "Invalid Colour") for p in parts)
    for value, high in zip(values, (360, 100, 100)):
        if not 0 <= value <= high:
            raise ValueError("Invalid Colour")
    return tuple(int(round(v)) for v in values)    # whole numbers, as openHAB sends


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


def parse_surplus(raw):
    """Watts from '1234', '-250', '1234 W' or '1.2 kW'; negative = importing."""
    match = _SURPLUS.match(str(raw))
    if not match:
        raise ValueError("Invalid Surplus")
    watts = _number(match.group(1), "Invalid Surplus")
    if (match.group(2) or '').lower() == 'kw':
        watts *= 1000
    if not -SURPLUS_LIMIT <= watts <= SURPLUS_LIMIT:
        raise ValueError("Invalid Surplus")
    return watts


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

    def __init__(self, t, clock, now, base, params, rng, scratch,
                 surplus=None, surplus_age=None, progress=0.0):
        self.t = t                  # animation time: seconds, scaled by speed
        self.clock = clock          # monotonic seconds, not scaled
        self.now = now              # local datetime
        self.digits = [d for n in (now.hour, now.minute, now.second) for d in divmod(n, 10)]
        self.base = base            # the colour set over MQTT / HTTP, as rgb
        self.params = params
        self.rng = rng
        self.scratch = scratch      # kept between frames, emptied when the scene changes
        self.surplus = surplus      # watts, negative = importing; None before the first reading
        self.surplus_age = surplus_age      # seconds since that reading, or None
        self.progress = progress    # alerts only: 0 at the start, 1 at the end

    def colour(self, value):
        return self.base if value == 'base' else value

    @property
    def colours(self):
        return [self.colour(c) for c in self.params['colours']]


class Effect(object):
    def __init__(self, render, params, colours, times=None, alert_only=False, overlay=False):
        self.render = render
        self.params = params        # name -> (default, low, high)
        self.colours = colours      # (default list, fewest, most), or None
        self.times = times          # default [time of day, colour] list, or None
        self.alert_only = alert_only
        self.overlay = overlay      # returns (r, g, b, alpha): alpha 0 leaves what is underneath


EFFECTS = {}


def effect(name, params=None, colours=None, **kw):
    def register(function):
        EFFECTS[name] = Effect(function, params or {}, colours, **kw)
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


def glow_at(tube, progress, width):
    """Brightness 0-1 of a soft glow that enters on the left at progress 0 and
    has just left on the right at progress 1."""
    distance = abs(tube - (progress * (TUBES - 1 + 2 * width) - width))
    return math.cos(math.pi / 2 * distance / width) ** 2 if distance < width else 0.0


@effect('sweep', {'width': (1.5, 0.5, 6), 'background': (0.15, 0, 1)}, (['base'], 1, 2))
def sweep(ctx):
    """The first colour glows; the background is the second, or a dim first."""
    colours = ctx.colours
    background = colours[1] if len(colours) > 1 else scale(colours[0], ctx.params['background'])
    progress = (ctx.now.second + ctx.now.microsecond / 1e6) / 60.0
    return [mix(background, colours[0], glow_at(i, progress, ctx.params['width']))
            for i in range(TUBES)]


@effect('digits', colours=(['#ff0000', '#ff6000', '#ffb000', '#c0ff00', '#00ff20',
                            '#00ffc0', '#00a0ff', '#2030ff', '#9000ff', '#ff0080'], 10, 10))
def digits(ctx):
    palette = ctx.colours
    return [palette[d] for d in ctx.digits]


@effect('pulse', {'decay': (0.8, 0.05, 60), 'rest': (0.3, 0, 1)}, (['base'], 1, 1))
def pulse(ctx):
    s = ctx.scratch
    if 'digits' not in s:
        s.update(digits=ctx.digits, changed=[None] * TUBES)
    for i in range(TUBES):
        if ctx.digits[i] != s['digits'][i]:
            s['changed'][i] = ctx.clock
    s['digits'] = ctx.digits
    rest = ctx.params['rest']
    frame = []
    for when in s['changed']:
        boost = 0.0 if when is None else math.exp(-(ctx.clock - when) / ctx.params['decay'])
        frame.append(scale(ctx.colours[0], rest + (1 - rest) * boost))
    return frame


@effect('daylight', times=[['00:00', '#200800'], ['06:00', '#ff5000'], ['09:00', '#ffd0a0'],
                           ['12:00', '#c0e0ff'], ['17:00', '#ffb060'], ['20:00', '#ff4000'],
                           ['23:00', '#200800']])
def daylight(ctx):
    now = ctx.now.hour * 3600 + ctx.now.minute * 60 + ctx.now.second
    points = ctx.params['times']
    day = 24 * 3600
    # the last time at or before now (yesterday's last one if none), and the next
    index = sum(1 for when, _ in points if when <= now) - 1
    start, first = points[index]
    end, second = points[(index + 1) % len(points)]
    span = (end - start) % day or day
    colour = mix(ctx.colour(first), ctx.colour(second), ((now - start) % day) / float(span))
    return [colour] * TUBES


@effect('solar', {'full': (1500, 1, SURPLUS_LIMIT), 'hysteresis': (100, 0, SURPLUS_LIMIT),
                  'import_full': (3000, 1, SURPLUS_LIMIT), 'stale_after': (600, 1, 86400),
                  'glow': (0.04, 0, 1), 'fade': (2, 0, 60)},
        (['#ff8c00', '#00ff00', '#ff0000', '#000060'], 4, 4))
def solar(ctx):
    """Colours: surplus bar, enough surplus, importing bar, no data."""
    s = ctx.scratch
    p = ctx.params
    part, enough, importing, no_data = ctx.colours
    if ctx.surplus_age is None or ctx.surplus_age >= p['stale_after']:
        s['enough'] = False
        target = [no_data] * TUBES
    else:
        watts = ctx.surplus
        if watts >= p['full']:
            s['enough'] = True
        elif watts < p['full'] - p['hysteresis']:
            s['enough'] = False
        if s.get('enough'):
            target = [enough] * TUBES
        else:
            colour = part if watts >= 0 else importing
            lit = abs(watts) / float(p['full'] if watts >= 0 else p['import_full']) * TUBES
            # 'glow' is a share of the LED's output, so undo the gamma to come
            faint = p['glow'] ** (1.0 / GAMMA)
            target = [scale(colour, faint + (1 - faint) * clamp(lit - i)) for i in range(TUBES)]
    if 'shown' not in s or not p['fade']:
        s['shown'] = target
    else:
        # exponential, 95% of the way after 'fade' seconds
        amount = 1 - math.exp(-3 * (ctx.clock - s['at']) / p['fade'])
        s['shown'] = [mix(a, b, amount) for a, b in zip(s['shown'], target)]
    s['at'] = ctx.clock
    return s['shown']


@effect('flash', {'period': (0.5, 0.1, 60), 'duty': (0.5, 0, 1)}, (['#ff0000'], 1, 8))
def flash(ctx):
    """Each flash takes the next colour in the list."""
    colours = ctx.colours
    count, into = divmod(ctx.t, ctx.params['period'])
    on = into < ctx.params['period'] * ctx.params['duty']
    return [colours[int(count) % len(colours)] if on else BLACK] * TUBES


@effect('sweep_once', {'width': (1.5, 0.5, 6)}, (['#ffffff'], 1, 1), alert_only=True, overlay=True)
def sweep_once(ctx):
    colour = ctx.colours[0]
    return [tuple(colour) + (glow_at(i, ctx.progress, ctx.params['width']),) for i in range(TUBES)]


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


def _times_value(value):
    """[['07:00', colour], ...] to (seconds after midnight, colour), in order."""
    if not isinstance(value, list) or not value:
        raise ValueError("times must be a list of [\"HH:MM\", colour]")
    points = []
    for item in value:
        match = (isinstance(item, list) and len(item) == 2 and isinstance(item[0], _STRINGS)
                 and _TIME.match(item[0]))
        if not match:
            raise ValueError("times must be a list of [\"HH:MM\", colour]")
        seconds = int(match.group(1)) * 3600 + int(match.group(2)) * 60
        points.append((seconds, _colour_value(item[1])))
    points.sort(key=lambda point: point[0])
    return points


def build_entry(spec, alert=False):
    """Validate one scene or alert from a scene file and fill in its defaults."""
    if not isinstance(spec, dict):
        raise ValueError("not an object")
    name = spec.get('effect')
    if not isinstance(name, _STRINGS) or name not in EFFECTS:
        raise ValueError("unknown effect %r" % (name,))
    kind = EFFECTS[name]
    if kind.alert_only and not alert:
        raise ValueError("%s is only for alerts" % name)
    params = dict((key, default) for key, (default, low, high) in kind.params.items())
    if kind.colours:
        params['colours'] = [_colour_value(c) for c in kind.colours[0]]
    if kind.times:
        params['times'] = _times_value(kind.times)
    entry = {'effect': name, 'params': params}
    if alert:
        entry.update(duration=None, in_lowpower=False)
    for key, value in spec.items():
        if key == 'effect':
            continue
        elif alert and key == 'duration':
            entry[key] = _in_range(key, value, 0.1, 3600)
        elif alert and key == 'in_lowpower':
            if not isinstance(value, bool):
                raise ValueError("in_lowpower must be true or false")
            entry[key] = value
        elif key == 'times' and kind.times:
            params[key] = _times_value(value)
        elif key in kind.params:
            params[key] = _in_range(key, value, *kind.params[key][1:])
        elif key == 'colours' and kind.colours:
            fewest, most = kind.colours[1:]
            if not isinstance(value, list) or not fewest <= len(value) <= most:
                raise ValueError("%s needs %s to %s colours" % (name, fewest, most))
            params[key] = [_colour_value(c) for c in value]
        else:
            raise ValueError("unknown setting %r for %s" % (key, name))
    if alert and entry['duration'] is None:
        raise ValueError("an alert needs a duration")
    return entry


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
            into[str(name)] = build_entry(spec, alert=section == 'alerts')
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
        self.hourly_sweep = True

        self._surplus = None        # (watts, monotonic time it arrived)
        self._alert = None          # the alert being played, a dict
        self._hour = None           # (date, hour) of the last frame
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
        self.alerts = {}
        self._load()

    # -- scene files --

    def _load(self):
        self._user_signature = _signature(self.user_path)
        data = read_scene_file(self.user_path)
        if data is not None:        # keep the last good version of a broken file
            self._user = data
        scenes = {DEFAULT_SCENE: build_entry({'effect': 'solid'})}
        alerts = {}
        for source, path in ((self._shipped, self.shipped_path), (self._user, self.user_path)):
            build_entries(source, 'scenes', scenes, path)
            build_entries(source, 'alerts', alerts, path)
        self.scenes, self.alerts = scenes, alerts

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

    def alert_names(self):
        with self.lock:
            return sorted(self.alerts)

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

    def set_hourly_sweep(self, on):
        with self.lock:
            self.hourly_sweep = bool(on)

    def set_surplus(self, watts):
        with self.lock:
            self._surplus = (watts, self.clock())

    def set_alert(self, name):
        """Play an alert, replacing any other; 'off' cancels."""
        with self.lock:
            if name.lower() == 'off':
                self._alert = None
            elif name not in self.alerts:
                raise ValueError("Unknown Alert")
            else:
                self._start_alert(name, self.clock())

    def _start_alert(self, name, clock):
        self._alert = {'name': name, 'entry': self.alerts[name], 'start': clock,
                       't': 0.0, 'scratch': {}}

    def playing(self):
        """The name of the alert being played, or None."""
        with self.lock:
            self._expire(self.clock())
            return self._alert and self._alert['name']

    def _expire(self, clock):
        if self._alert and clock - self._alert['start'] >= self._alert['entry']['duration']:
            self._alert = None

    # -- rendering --

    def _run(self, label, entry, t, scratch, clock, now, progress=0.0):
        """One frame of an effect. One that raises is replaced by solid."""
        base = hsb_to_rgb(self.colour)
        kind = EFFECTS[entry['effect']]
        size = 4 if kind.overlay else 3
        try:
            surplus, age = None, None
            if self._surplus is not None:
                surplus, age = self._surplus[0], clock - self._surplus[1]
            ctx = Context(t, clock, now, base, entry['params'], self.rng, scratch,
                          surplus, age, progress)
            frame = [tuple(clamp(c) for c in colour) for colour in kind.render(ctx)]
            if len(frame) != TUBES or any(len(colour) != size for colour in frame):
                raise ValueError("did not return %d colours" % TUBES)
            return frame
        except Exception as e:
            if label not in self._failed:
                self._failed.add(label)
                print("Backlight", label, "failed, showing a solid colour instead:", repr(e))
            return [base + (1.0,) * (size - 3)] * TUBES

    def _hourly(self, clock, now):
        """Start the hourly sweep when the hour changes (not at startup)."""
        hour = (now.date(), now.hour)
        if (self._hour not in (None, hour) and self.hourly_sweep
                and self._alert is None and HOURLY_ALERT in self.alerts):
            self._start_alert(HOURLY_ALERT, clock)
        self._hour = hour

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

            self._expire(clock)
            self._hourly(clock, now)
            if low_power:
                frame = [BLACK] * TUBES
            alert = self._alert
            if alert and (alert['entry']['in_lowpower'] or not low_power):
                elapsed = clock - alert['start']
                alert['t'] += min(step, elapsed) * self.speed / 100.0
                over = self._run('alert ' + alert['name'], alert['entry'], alert['t'],
                                 alert['scratch'], clock, now,
                                 elapsed / alert['entry']['duration'])
                if len(over[0]) == 4:
                    frame = [mix(under, top[:3], top[3]) for under, top in zip(frame, over)]
                else:
                    frame = over
            level = self.brightness / 100.0
            return [tuple(int(c * level * 255 + 0.5) for c in colour) for colour in frame]
