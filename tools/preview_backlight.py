#!/usr/bin/env python3
"""Play a backlight scene in the terminal (needs a truecolour terminal).

    python3 tools/preview_backlight.py --list
    python3 tools/preview_backlight.py --scene ocean
    python3 tools/preview_backlight.py --scene gradient --colour ff8000 --brightness 100

Six blocks stand for the six tubes, each with the current digit. Ctrl-C stops.
Needs no Flask, GPIO or spidev. The colours are shown before gamma correction,
because the screen applies its own; real LEDs will still differ.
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


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--list', action='store_true', help='list the scenes')
    parser.add_argument('--scene', default=backlight.DEFAULT_SCENE)
    parser.add_argument('--colour', type=checked(backlight.parse_colour),
                        default=backlight.DEFAULT_COLOUR, help='h,s,b or RRGGBB')
    parser.add_argument('--brightness', type=checked(backlight.parse_brightness),
                        default=backlight.DEFAULT_BRIGHTNESS, help='0-100')
    parser.add_argument('--speed', type=checked(backlight.parse_speed),
                        default=backlight.DEFAULT_SPEED, help='10-400 percent')
    parser.add_argument('--seconds', type=float, help='stop after this long')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    engine = backlight.Engine()
    if args.list:
        print('Scenes:')
        for name in engine.scene_names():
            print('  %-14s %s' % (name, engine.scenes[name]['effect']))
        return 0
    try:
        engine.set_scene(args.scene)
    except ValueError:
        print('Unknown scene %r. Try --list.' % args.scene)
        return 2
    engine.set_colour(args.colour)
    engine.set_brightness(args.brightness)
    engine.set_speed(args.speed)

    print('%s (Ctrl-C to stop)' % args.scene)
    started = time.time()
    try:
        while args.seconds is None or time.time() - started < args.seconds:
            now = datetime.datetime.now()
            digits = [int(d) for d in now.strftime('%H%M%S')]
            sys.stdout.write('\r  ' + blocks(engine.render(), digits))
            sys.stdout.flush()
            time.sleep(1.0 / FPS)
    except KeyboardInterrupt:
        pass
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
