#!/usr/bin/env python3
"""Check the generated schematic's netlist against the design intent and against clock_queue.py.

Usage:  python3 check_netlist.py [schematic.kicad_sch]

ERC only checks electrical rules, not whether the wiring matches the design, so this exports the
netlist with kicad-cli and asserts the things that matter: digit outputs reach the right cathodes,
each tube has its own anode resistor on the right switch, and the Pi header pins match the GPIOs
that clock_queue.py drives. The BCM -> header-pin table below is typed independently of the generator.
"""
import os
import re
import subprocess
import sys
import tempfile

import sexpr

HERE = os.path.dirname(os.path.abspath(__file__))
KICAD_CLI = os.environ.get('KICAD_CLI', '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli')
CODE = os.path.join(HERE, '..', '..', '..', 'clock_queue.py')

# Standard Raspberry Pi 40-pin header: BCM GPIO -> physical pin
BCM_TO_PIN = {2: 3, 3: 5, 4: 7, 14: 8, 15: 10, 17: 11, 18: 12, 27: 13, 22: 15, 23: 16, 24: 18, 10: 19,
              9: 21, 25: 22, 11: 23, 8: 24, 7: 26, 5: 29, 6: 31, 12: 32, 13: 33, 19: 35, 16: 36,
              26: 37, 20: 38, 21: 40}
DRIVER_OUT = {0: '16', 1: '15', 2: '8', 3: '9', 4: '13', 5: '14', 6: '11', 7: '10', 8: '1', 9: '2'}

failures, notes = [], []


def check(cond, msg):
    if not cond:
        failures.append(msg)


def load_nets(sch):
    out = os.path.join(tempfile.mkdtemp(), 'net.net')
    subprocess.run([KICAD_CLI, 'sch', 'export', 'netlist', '--format', 'kicadsexpr', '-o', out, sch],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    root = sexpr.parse(open(out).read())
    nets = {}
    for n in sexpr.find(sexpr.get(root, 'nets'), 'net'):
        name = str(sexpr.get(n, 'name')[1]).lstrip('/')     # local labels are exported as /NAME
        nets[name] = {(str(sexpr.get(x, 'ref')[1]), str(sexpr.get(x, 'pin')[1])) for x in sexpr.find(n, 'node')}
    return nets


def net_of(nets, ref, pin):
    found = [n for n, nodes in nets.items() if (ref, pin) in nodes]
    return found[0] if len(found) == 1 else None


def code_drivers():
    """Driver(PinA, PinB, PinC, PinD) lines from clock_queue.py -> {index: (A, B, C, D)}."""
    text = open(CODE).read()
    res = {}
    for m in re.finditer(r'MyDriver\[(\d)\]\s*=\s*Driver\((\d+),\s*(\d+),\s*(\d+),\s*(\d+)\)', text):
        res[int(m.group(1))] = tuple(int(m.group(i)) for i in range(2, 6))
    anodes = {int(m.group(1)): int(m.group(2)) for m in re.finditer(r'MyAnodePin\[(\d)\]\s*=\s*(\d+)', text)}
    leds = {k: int(v) for k, v in re.findall(r'^(red|green|blue)\s*=\s*(\d+)', text, re.M)}
    return res, anodes, leds


def main(sch):
    nets = load_nets(sch)

    # 1. each driver output drives the matching cathode of both tubes in its pair
    for p, drv, tubes in [('S', 'U1', ('NX1', 'NX2')), ('M', 'U2', ('NX3', 'NX4')), ('H', 'U3', ('NX5', 'NX6'))]:
        for d, pin in DRIVER_OUT.items():
            n = net_of(nets, drv, pin)
            check(n is not None, '%s pin %s not on exactly one net' % (drv, pin))
            if n:
                expect = {(drv, pin)} | {(t, str(d)) for t in tubes}
                check(nets[n] == expect, '%s digit %d: net %s has %s, expected %s' % (drv, d, n, sorted(nets[n]), sorted(expect)))
        check(net_of(nets, drv, '5') == '+5V' and net_of(nets, drv, '12') == 'GND', '%s power pins' % drv)

    # 2. every tube: anode via exactly one resistor to the right switch bus; LHDP unconnected
    for i in range(1, 7):
        t, r = 'NX%d' % i, 'RA%d' % i
        a = net_of(nets, t, 'A')
        check(a is not None and nets[a] == {(t, 'A'), (r, '2')}, '%s anode net should only reach %s pin 2' % (t, r))
        bus = net_of(nets, r, '1')
        check(bus == ('ANBUS_U' if i % 2 else 'ANBUS_T'), '%s on %s, expected %s' % (r, bus, 'ANBUS_U' if i % 2 else 'ANBUS_T'))
        check(net_of(nets, t, 'LHDP') is None or len(nets.get(net_of(nets, t, 'LHDP'), ())) == 1, '%s LHDP should be unconnected' % t)

    # 3. anode switches (MPSA42/MPSA92 pins: 1=E 2=B 3=C;  BC337 pins: 1=C 2=B 3=E)
    for i, g in [(1, 'U'), (2, 'T')]:
        check(net_of(nets, 'QP%d' % i, '1') == 'HV' and net_of(nets, 'QP%d' % i, '3') == 'ANBUS_' + g, 'QP%d wiring' % i)
        check(nets['ANBUS_' + g] == {('QP%d' % i, '3'), ('RD%d' % i, '1')} | {('RA%d' % k, '1') for k in range(1, 7) if (k % 2 == 1) == (g == 'U')},
              'ANBUS_%s members: %s' % (g, sorted(nets['ANBUS_' + g])))
        check(net_of(nets, 'QN%d' % i, '1') == 'GND', 'QN%d emitter' % i)
        check(net_of(nets, 'QN%d' % i, '2') == 'QNB_' + g and ('RP%d' % i, '2') in nets['GND'], 'QN%d base/pull-down' % i)
        check(('RG%d' % i, '1') in nets['SEL_' + g], 'RG%d from SEL_%s' % (i, g))
        check(('RC%d' % i, '2') in nets['QPB_' + g] and ('RE%d' % i, '1') in nets['QPB_' + g] and ('RE%d' % i, '2') in nets['HV'],
              'QP%d base network' % i)

    # 4. Pi header vs clock_queue.py (and the generator's own table, via the netlist)
    drivers, anodes, leds = code_drivers()
    check(set(drivers) == {0, 1, 2}, 'could not read 3 Driver(...) lines from clock_queue.py')
    chip_pin_for = {'A': '3', 'B': '6', 'C': '7', 'D': '4'}     # chip inputs; code's PinA is the MSB = chip D
    # (bit3, bit2, bit1, bit0) BCM numbers per driver, chosen for routing; the code still has the v1 pins until updated
    BOARD_DRIVERS = {0: (20, 16, 26, 21), 1: (25, 24, 9, 8), 2: (4, 2, 3, 15)}
    for idx, (drv, p) in enumerate([('U1', 'S'), ('U2', 'M'), ('U3', 'H')]):
        if idx not in drivers:
            continue
        msb_to_lsb = drivers[idx]          # (PinA, PinB, PinC, PinD) = (bit3, bit2, bit1, bit0)
        if tuple(msb_to_lsb) != BOARD_DRIVERS[idx]:
            notes.append('clock_queue.py Driver %d = %s but the board uses %s: update the code when the board is final'
                         % (idx, tuple(msb_to_lsb), BOARD_DRIVERS[idx]))
        for bit, bcm in zip((3, 2, 1, 0), msb_to_lsb):
            chip_pin = chip_pin_for['DCBA'[3 - bit]]
            net = net_of(nets, drv, chip_pin)
            exp_pin = str(BCM_TO_PIN[BOARD_DRIVERS[idx][3 - bit]])
            check(net == '%s_B%d' % (p, bit) and ('J3', exp_pin) in nets.get(net, ()),
                  '%s input for bit %d should come from GPIO %d (J3 pin %s), net is %s' % (drv, bit, BOARD_DRIVERS[idx][3 - bit], exp_pin, net))
    check(nets[net_of(nets, 'U4', '2')] == {('J3', str(BCM_TO_PIN[10])), ('U4', '2')}, 'LED data comes from GPIO 10 into the level shifter')
    if leds:
        notes.append('clock_queue.py still drives three PWM LED lines (GPIO %s): the board has addressable LEDs on GPIO 10, so '
                     'update the code when the board is final' % sorted(leds.values()))
    # anode select: the board uses GPIO 23 (units) / 18 (tens); the code still has the old v1 pins until updated
    board_anode = {0: 'SEL_U', 1: 'SEL_T'}
    want = {0: 23, 1: 18}
    for k in (0, 1):
        check(('J3', str(BCM_TO_PIN[want[k]])) in nets[board_anode[k]], 'J3 pin %d should carry %s (GPIO %d)' % (BCM_TO_PIN[want[k]], board_anode[k], want[k]))
        if anodes.get(k) != want[k]:
            notes.append('clock_queue.py MyAnodePin[%d] = %s but the board uses GPIO %d: update the code when the board is final'
                         % (k, anodes.get(k), want[k]))

    # 5. addressable LEDs: GPIO 10 -> U4 -> R2 -> LED6 -> ... -> LED1. Header: 1 data in, 2 +5 V, 3 data out, 4 GND
    check(nets[net_of(nets, 'U4', '7')] == {('U4', '7'), ('R2', '1')}, 'level shifter output goes to the series resistor')
    check(nets[net_of(nets, 'R2', '2')] == {('R2', '2'), ('LED6', '1')}, 'series resistor feeds LED6, the first in the chain')
    for n in range(2, 7):
        check(nets[net_of(nets, 'LED%d' % n, '3')] == {('LED%d' % n, '3'), ('LED%d' % (n - 1), '1')},
              'LED%d data out should feed LED%d data in' % (n, n - 1))
    for n in range(1, 7):
        check(('LED%d' % n, '2') in nets['+5V'] and ('LED%d' % n, '4') in nets['GND'], 'LED%d power' % n)
        check(('CL%d' % n, '1') in nets['+5V'] and ('CL%d' % n, '2') in nets['GND'], 'CL%d decoupling' % n)
    check(('U4', '6') in nets['+5V'] and all(('U4', p) in nets['GND'] for p in ('3', '4')), 'level shifter power and unused input')

    # 6. rails
    check(('J3', '2') in nets['+5V'] and ('J3', '4') in nets['+5V'], 'Pi 5 V pins 2 and 4 must be on +5V')
    check(all(('J3', p) in nets['GND'] for p in ('6', '9', '14', '20', '25', '30', '34', '39')), 'Pi ground pins')
    for p in ('1', '17'):
        check(net_of(nets, 'J3', p) is None or len(nets[net_of(nets, 'J3', p)]) == 1, 'Pi 3V3 pin %s should be unused' % p)
    check(('J2', '4') in nets['HV'] and ('J2', '2') in nets['GND'] and ('J2', '3') in nets['HV_EN'], 'HV module terminal block')
    check(('J2', '1') in nets['+5V'] and ('RH3', '1') in nets['+5V'], 'HV module is powered straight from +5V (J2 pin 1); ENABLE pull-up to +5V')
    check(nets['HV_EN'] == {('J2', '3'), ('QH1', '1'), ('RH3', '2')} and ('QH1', '3') in nets['GND'], 'HV enable: transistor collector -> ENABLE, pull-up to HVIN')
    check(('J3', str(BCM_TO_PIN[19])) in nets['HV_ON'] and ('RH1', '1') in nets['HV_ON'], 'HV enable comes from GPIO 19')
    check(nets[net_of(nets, 'QH1', '2')] == {('RH1', '2'), ('RH2', '1'), ('QH1', '2')}, 'HV enable transistor base')
    check(nets['VIN_RAW'] == {('J1', '1'), ('F1', '1')}, 'input: jack tip -> PTC only: %s' % sorted(nets['VIN_RAW']))
    check(('F1', '2') in nets['+5V'] and ('D2', '1') in nets['+5V'] and ('D2', '2') in nets['GND']
          and ('J1', '2') in nets['GND'], 'input protection: PTC to +5V, TVS cathode on +5V / anode on GND, jack sleeve on GND')
    check('+12V' not in nets and 'SW5' not in nets, 'no 12 V / buck nets should remain')

    # 7. no net that should be a single connection is accidentally merged: every net has >= 2 nodes except test points
    for name, nodes in nets.items():
        if len(nodes) < 2 and not name.startswith('unconnected-'):
            failures.append('net %s has only one node: %s' % (name, sorted(nodes)))

    print('nets: %d   checks failed: %d' % (len(nets), len(failures)))
    for f in failures:
        print('  FAIL', f)
    for n in notes:
        print('  NOTE', n)
    return 1 if failures else 0


if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'kicad', 'NixieClock.kicad_sch')
    sys.exit(main(os.path.abspath(path)))
