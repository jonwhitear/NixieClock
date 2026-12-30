#!/usr/bin/env python3
"""Play a backlight scene in the terminal (needs a truecolour terminal).

    python3 tools/preview_backlight.py --list
    python3 tools/preview_backlight.py --scene ocean
    python3 tools/preview_backlight.py --scene gradient --colour ff8000 --brightness 100
    python3 tools/preview_backlight.py --scene solar --surplus 900
    python3 tools/preview_backlight.py --scene daylight --at 06:30
    python3 tools/preview_backlight.py --scene ocean --alert doorbell

Six blocks stand for the six tubes, each with the current digit. Ctrl-C stops.
Needs no Flask, GPIO or spidev. The colours are shown before gamma correction,
because the screen applies its own; real LEDs will still differ. An alert
repeats every few seconds.
"""
from __future__ import print_function

import argparse
import datetime
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import backlight  # noqa: E402

FPS = 25


def blocks(frame, digits):
    """One terminal line: a coloured block per tube with its digit."""
    out = []
    for (r, g, b), digit in zip(frame, digits):
        ink = 0 if 0.3 * r + 0.6 * g + 0.1 * b > 110 else 255
        out.append('\x1b[48;2;%d;%d;%dm\x1b[38;2;%d;%d;%dm  %d  \x1b[0m' % (r, g, b, ink, ink, ink, digit))
    return '%s %s   %s %s   %s %s' % tuple(out)


def checked(parse):
    def convert(text):
        try:
            return parse(text)
        except ValueError as e:
            raise argparse.ArgumentTypeError(str(e))
    return convert


def time_of_day(text):
    return datetime.datetime.strptime(text, '%H:%M').time()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--list', action='store_true', help='list the scenes and alerts')
    parser.add_argument('--scene', default=backlight.DEFAULT_SCENE)
    parser.add_argument('--colour', type=checked(backlight.parse_colour),
                        default=backlight.DEFAULT_COLOUR, help='h,s,b or RRGGBB')
    parser.add_argument('--brightness', type=checked(backlight.parse_brightness),
                        default=backlight.DEFAULT_BRIGHTNESS, help='0-100')
    parser.add_argument('--speed', type=checked(backlight.parse_speed),
                        default=backlight.DEFAULT_SPEED, help='10-400 percent')
    parser.add_argument('--alert', help='play this alert over the scene')
    parser.add_argument('--surplus', type=checked(backlight.parse_surplus),
                        help='solar surplus in watts, negative = importing')
    parser.add_argument('--at', type=checked(time_of_day), help='pretend it is HH:MM')
    parser.add_argument('--seconds', type=float, help='stop after this long')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    offset = datetime.timedelta()
    if args.at:
        today = datetime.datetime.now()
        offset = datetime.datetime.combine(today.date(), args.at) - today

    def now():
        return datetime.datetime.now() + offset

    engine = backlight.Engine(now=now)
    if args.list:
        print('Scenes:')
        for name in engine.scene_names():
            print('  %-14s %s' % (name, engine.scenes[name]['effect']))
        print('Alerts:')
        for name in engine.alert_names():
            print('  %-14s %s' % (name, engine.alerts[name]['effect']))
        return 0
    try:
        engine.set_scene(args.scene)
    except ValueError:
        print('Unknown scene %r. Try --list.' % args.scene)
        return 2
    if args.alert and args.alert not in engine.alert_names():
        print('Unknown alert %r. Try --list.' % args.alert)
        return 2
    if args.surplus is not None:
        engine.set_surplus(args.surplus)
    engine.set_colour(args.colour)
    engine.set_brightness(args.brightness)
    engine.set_speed(args.speed)

    print('%s (Ctrl-C to stop)' % args.scene)
    started = time.time()
    next_alert = started + 1
    try:
        while args.seconds is None or time.time() - started < args.seconds:
            if args.alert and time.time() >= next_alert:
                engine.set_alert(args.alert)
                next_alert = time.time() + engine.alerts[args.alert]['duration'] + 2
            digits = [int(d) for d in now().strftime('%H%M%S')]
            sys.stdout.write('\r  ' + blocks(engine.render(), digits))
            sys.stdout.flush()
            time.sleep(1.0 / FPS)
    except KeyboardInterrupt:
        pass
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
