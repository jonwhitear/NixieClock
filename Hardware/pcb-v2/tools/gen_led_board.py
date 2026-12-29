#!/usr/bin/env python3
"""Generate the schematic of the LED board: six addressable RGB LEDs that sit behind the main board, their domes
reaching forward through the holes under the tubes. It plugs into J4 and J5 on the main board.

Usage:  python3 gen_led_board.py [output directory, default ../led-board]

Uses the drawing helpers of gen_schematic.py.
"""
import os
import sys

import gen_schematic as G


def build():
    # J4 and J5 mate pin for pin with the sockets of the same name on the main board
    for ref, x, nets in (('J4', 50, {'1': '+5V', '2': 'GND', '3': '+5V', '4': 'GND'}),
                         ('J5', 90, {'1': '+5V', '2': 'GND', '3': 'LED_D6', '4': 'GND'})):
        G.add(ref, 'Connector_Generic', 'Conn_01x04', 'to main board',
              'Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical', nets, x, 50, 'Plugs into the main board',
              rails='side')
    for n in range(1, 7):                       # the chain runs LED6 -> LED1, left to right on the board
        nets = {'DIN': 'LED_D%d' % n, 'VDD': '+5V', 'GND': 'GND'}
        if n > 1:
            nets['DOUT'] = 'LED_D%d' % (n - 1)
        x = 45 + 40 * (6 - n)
        G.add('LED%d' % n, 'LED', 'NeoPixel_THT', 'APA106 / PL9823 5mm', 'LED_THT:LED_D5.0mm-4_RGB_Wide_Pins', nets,
              x, 100, 'Addressable 5 mm RGB LED. Check the leg order of the part bought')
        G.add('CL%d' % n, 'Device', 'C', '100nF', G.C_FP, {'1': '+5V', '2': 'GND'}, x, 130)
    for i, net in enumerate(('+5V', 'GND')):    # power comes in through the connectors: tell ERC
        x = G.snap(140 + 20 * i)
        G.PWR(net, x, G.snap(50))
        G.PWR(net, x, G.snap(50), flag=True)
    G.finish_pins()


if __name__ == '__main__':
    here = os.path.dirname(os.path.abspath(__file__))
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, '..', 'led-board')
    G.PROJECT = 'LEDBoard'
    G.ROOT_UUID = G.uid('led-board')
    G.NOTES = [('LED BOARD: 6 addressable RGB LEDs on one data line (LED6 first)', 30, 25)]
    G.build = build
    path = G.generate(out)
    # generate() also writes the tube symbol library, which this board does not use
    os.remove(os.path.join(out, G.PROJECT + '.kicad_sym'))
    for name, old, new in (('LEDBoard.kicad_sch', '"A1"', '"A4"'), ('sym-lib-table', None, None)):
        f = os.path.join(out, name)
        with open(f) as fh:
            text = fh.read()
        if old:
            text = text.replace(old, new)
        else:
            text = ''.join(l for l in text.splitlines(True) if '"NixieClock"' not in l)
        with open(f, 'w') as fh:
            fh.write(text)
    print('wrote %s' % path)
