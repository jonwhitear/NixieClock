#!/usr/bin/env python3
"""Generate the Nixie Clock v2 KiCad schematic from the circuit description below.

Usage:  python3 gen_schematic.py [output_dir]      (default: ../kicad)

The circuit follows Hardware/pcb-v2/DESIGN.md. Symbols are read from KiCad's own
libraries (see kicadlib.py). Small circuits are drawn with real wires; rails use power symbols; buses that cross between
sections (Pi GPIOs, HV, anode buses, LED returns) are short stubs ending in net labels. The layout is a
starting point for tidying in the KiCad GUI. Run check_netlist.py after changing anything.

The IN-12 tube symbol is defined here (there is no standard one). Its footprint,
`nixies-us:nixies-us-IN-12`, comes from a third-party library that must be installed locally.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

import kicadlib as lib
import sexpr
from sexpr import Str

PROJECT = 'NixieClock'
KICAD_CLI = os.environ.get('KICAD_CLI', '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli')
FP_DIR = os.environ.get('KICAD_FOOTPRINT_DIR',
                        '/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints')
ROOT_UUID = str(uuid.uuid5(uuid.NAMESPACE_URL, 'nixieclock-v2-root'))
GRID = 2.54


def uid(*key):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'nixieclock-v2/' + '/'.join(map(str, key))))


def S(x):
    return Str(x)


def num(x):
    return ('%.4f' % x).rstrip('0').rstrip('.')


# --------------------------------------------------------------------------- tube symbol

def tube_symbol():
    """IN-12 nixie: anode A, cathodes 0-9, left-hand decimal point LHDP (pad names = pin numbers)."""
    def pin(name, x, y, angle):
        return ['pin', 'passive', 'line', ['at', num(x), num(y), num(angle)], ['length', '2.54'],
                ['name', S(name), ['effects', ['font', ['size', '1.27', '1.27']]]],
                ['number', S(name), ['effects', ['font', ['size', '1.27', '1.27']]]]]
    left = [pin(str(d), -10.16, 11.43 - 2.54 * d, 0) for d in range(10)]
    right = [pin('A', 10.16, 7.62, 180), pin('LHDP', 10.16, -7.62, 180)]
    eff = ['effects', ['font', ['size', '1.27', '1.27']]]
    hid = ['effects', ['font', ['size', '1.27', '1.27']], ['hide', 'yes']]
    return ['symbol', S('NixieClock:IN-12'), ['pin_names', ['offset', '1.016']],
            ['exclude_from_sim', 'no'], ['in_bom', 'yes'], ['on_board', 'yes'],
            ['property', S('Reference'), S('NX'), ['at', '0', '15.24', '0'], eff],
            ['property', S('Value'), S('IN-12'), ['at', '0', '-15.24', '0'], eff],
            ['property', S('Footprint'), S('nixies-us:nixies-us-IN-12'), ['at', '0', '0', '0'], hid],
            ['property', S('Datasheet'), S(''), ['at', '0', '0', '0'], hid],
            ['property', S('Description'), S('IN-12 nixie tube: anode, cathodes 0-9, left decimal point'),
             ['at', '0', '0', '0'], hid],
            ['symbol', S('IN-12_0_1'),
             ['rectangle', ['start', '-7.62', '13.97'], ['end', '7.62', '-13.97'],
              ['stroke', ['width', '0.254'], ['type', 'default']], ['fill', ['type', 'background']]]],
            ['symbol', S('IN-12_1_1')] + left + right,
            ['embedded_fonts', 'no']]


# --------------------------------------------------------------------------- circuit data

# BCD driver output pin for each digit (74141 / K155ID1 DIP-16)
DRIVER_OUT = {0: '16', 1: '15', 2: '8', 3: '9', 4: '13', 5: '14', 6: '11', 7: '10', 8: '1', 9: '2'}

# Raspberry Pi 40-pin header: physical pin -> net (GPIO numbers are BCM). Anything missing is
# left unconnected. Bit 3 is the most significant bit (the chip's input D), bit 0 the least (input A).
PI_PINS = {
    '2': '+5V', '4': '+5V',
    '6': 'GND', '9': 'GND', '14': 'GND', '20': 'GND', '25': 'GND', '30': 'GND', '34': 'GND', '39': 'GND',
    '24': 'S_B3', '18': 'S_B2', '22': 'S_B1', '26': 'S_B0',      # GPIO 8, 24, 25, 7   (seconds)
    '38': 'M_B3', '32': 'M_B2', '36': 'M_B1', '40': 'M_B0',      # GPIO 20, 12, 16, 21 (minutes)
    '35': 'H_B3', '31': 'H_B2', '33': 'H_B1', '37': 'H_B0',      # GPIO 19, 6, 13, 26  (hours)
    '16': 'SEL_U', '12': 'SEL_T',                                # GPIO 23 (units), GPIO 18 (tens)
    '13': 'PWM_R', '11': 'PWM_G', '15': 'PWM_B',                 # GPIO 27, 17, 22
    '19': 'HV_ON',                                               # GPIO 10: high = HV module enabled
}

R_FP = 'Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P2.54mm_Vertical'          # 0.25 W, mounted standing up (saves board area)
R_HV_FP = 'Resistor_THT:R_Axial_DIN0309_L9.0mm_D3.2mm_P2.54mm_Vertical'      # 0.5 W, standing up
R_FLAT_FP = 'Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal'    # 0.25 W lying flat: LED resistors, on the FRONT
R_HVH_FP = 'Resistor_THT:R_Axial_DIN0309_L9.0mm_D3.2mm_P12.70mm_Horizontal'  # 0.5 W, lying flat: tube anode resistors
C_FP = 'Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm'
TO92 = 'Package_TO_SOT_THT:TO-92_Inline'
TO92W = 'Package_TO_SOT_THT:TO-92_Inline_Wide'      # HV transistors: 2.54 mm pin pitch so the 170 V pins can keep their clearance

RAILS = ('+5V', 'GND')
STUB = 2.54


# --------------------------------------------------------------------------- placement helpers

COMPONENTS = []     # dicts: ref, lib, name, value, fp, nets, x, y, rot, desc, rails
BYREF = {}
SEGS = []           # wires: dict(net, a, b)
LABELS = []         # extra labels on wires: dict(text, x, y, angle)
HANDLED = set()     # (ref, pin number) pins that are connected by a drawn wire / power symbol
_PINS = {}
_COS_SIN = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}


def snap(v, g=1.27):
    return round(round(v / g) * g, 4)


def lib_pins(libname, name):
    key = (libname, name)
    if key not in _PINS:
        sym = tube_symbol() if libname == 'NixieClock' else lib.flatten(libname, name)
        _PINS[key] = lib.pins(sym)
    return _PINS[key]


def find_pin(c, ident):
    pins = lib_pins(c['lib'], c['name'])
    for p in pins:
        if p['number'] == str(ident):
            return p
    for p in pins:
        if p['name'] == str(ident):
            return p
    raise KeyError('%s has no pin %s' % (c['ref'], ident))


def pin_xy(c, p):
    cs, sn = _COS_SIN[c['rot']]
    py = -p['y'] if c.get('mirror') else p['y']          # mirror about the x axis (flip top/bottom)
    rx = p['x'] * cs - py * sn
    ry = p['x'] * sn + py * cs
    return (round(c['x'] + rx, 4), round(c['y'] - ry, 4))


def pin_out(c, p):
    """Sheet-space unit vector pointing away from the symbol body at this pin."""
    a0 = int(round(p['angle']))
    if c.get('mirror'):
        a0 = (-a0) % 360
    a = (a0 + c['rot']) % 360
    cs, sn = _COS_SIN[a]
    return (-cs, sn)


def add(ref, libname, symname, value, fp, nets, x, y, desc='', rot=0, rails='symbol', mirror=False, tside='right', vdy=0.0):
    c = dict(mirror=mirror, tside=tside, vdy=vdy, ref=ref, lib=libname, name=symname, value=value, fp=fp, nets=nets, x=snap(x), y=snap(y),
             rot=rot, desc=desc, rails=rails)
    COMPONENTS.append(c)
    BYREF[ref] = c
    return c


def P(ref, ident):
    c = BYREF[ref]
    return pin_xy(c, find_pin(c, ident))


def net_of_pin(c, p):
    nets = c['nets']
    if p['number'] in nets:
        return nets[p['number']]
    if p['name'] in nets:
        return nets[p['name']]
    return None


def seg(net, a, b):
    if a != b:
        SEGS.append(dict(net=net, a=a, b=b))


def W(net, *pts, label=None):
    """Draw a wire for `net` through the points. A point is (x, y) or 'REF.PIN'. Consecutive points that are not
    aligned get an L-shaped corner (horizontal first; the string 'v' switches to vertical first, 'h' back).
    label: None, True (name the net at the middle of the longest segment) or (x, y, angle)."""
    order, cur, mine = 'h', None, []
    for it in pts:
        if it in ('h', 'v'):
            order = it
            continue
        if isinstance(it, str):
            ref, ident = it.split('.', 1)
            c = BYREF[ref]
            p = find_pin(c, ident)
            if net_of_pin(c, p) != net:
                raise ValueError('%s pin %s is on net %s, not %s' % (ref, ident, net_of_pin(c, p), net))
            HANDLED.add((ref, p['number']))
            pt = pin_xy(c, p)
        else:
            pt = (round(it[0], 4), round(it[1], 4))
        if cur is not None and cur != pt:
            if cur[0] != pt[0] and cur[1] != pt[1]:
                corner = (pt[0], cur[1]) if order == 'h' else (cur[0], pt[1])
                mine += [(cur, corner), (corner, pt)]
            else:
                mine.append((cur, pt))
        cur = pt
    for a, b in mine:
        seg(net, a, b)
    if label is True and mine:
        a, b = max(mine, key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1]))
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        LABELS.append(dict(text=net, x=round(mx, 4), y=round(my, 4), angle=0 if a[1] == b[1] else 90))
    elif label:
        LABELS.append(dict(text=net, x=label[0], y=label[1], angle=label[2]))


def PWR(net, x, y, rot=0, flag=False, side=False):
    """A power symbol (or PWR_FLAG) whose pin sits exactly at (x, y)."""
    n = sum(1 for c in COMPONENTS if c['lib'] == 'power' and c['name'] != 'PWR_FLAG') + 1
    if flag:
        n = sum(1 for c in COMPONENTS if c['name'] == 'PWR_FLAG') + 1
        ref, name = '#FLG%02d' % n, 'PWR_FLAG'
    else:
        ref, name = '#PWR%02d' % n, net
    c = add(ref, 'power', name, name, '', {'1': net}, x, y, rot=rot)
    c['side'] = side
    c['x'], c['y'] = round(x, 4), round(y, 4)       # exact: the pin must land on the wire end
    HANDLED.add((ref, '1'))
    return c


def rail_symbol_rot(net, out, side=False):
    """Rotation for a power symbol at the end of a stub leaving in direction `out` (sheet space)."""
    if side:        # symbol points along the stub, away from the part (for pins packed at 2.54 mm pitch)
        return {('GND', -1): 270, ('GND', 1): 90, ('+5V', -1): 90, ('+5V', 1): 270}[(net, int(out[0]))]
    if net == 'GND':
        return 180 if out[1] < 0 else 0
    return 180 if out[1] > 0 else 0


def finish_pins():
    """Every pin not drawn by W(): rails get a power symbol on a short stub, other nets a stub with a label,
    unconnected pins a no-connect flag."""
    stubs = []
    for c in list(COMPONENTS):
        if c['lib'] == 'power':
            continue
        for p in lib_pins(c['lib'], c['name']):
            if (c['ref'], p['number']) in HANDLED:
                continue
            net = net_of_pin(c, p)
            px, py = pin_xy(c, p)
            if net is None:
                if not p['hidden']:
                    c.setdefault('nc', []).append((px, py, p['number']))
                continue
            ox, oy = pin_out(c, p)
            ex, ey = round(px + ox * STUB, 4), round(py + oy * STUB, 4)
            seg(net, (px, py), (ex, ey))
            if net in RAILS and c['rails'] in ('symbol', 'side'):
                PWR(net, ex, ey, rail_symbol_rot(net, (ox, oy), c['rails'] == 'side'), side=c['rails'] == 'side')
            else:
                ang = {(-1, 0): 180, (1, 0): 0, (0, 1): 270, (0, -1): 90}[(int(ox), int(oy))]
                LABELS.append(dict(text=net, x=ex, y=ey, angle=ang))
            HANDLED.add((c['ref'], p['number']))


# --------------------------------------------------------------------------- the circuit

def anode_switch(i, name, sel, ax, ay):
    """High-voltage anode switch for one tube group: NPN level shifter driving a PNP high-side switch."""
    n = str(i)
    rg = add('RG' + n, 'Device', 'R', '3.3k', R_FP, {'1': sel, '2': 'QNB_' + name}, ax, ay, rot=90)
    xj = P('RG' + n, '2')[0] + 5.08
    qx = xj + 10.16
    add('RP' + n, 'Device', 'R', '47k', R_FP, {'1': 'QNB_' + name, '2': 'GND'}, xj, ay + 3.81)
    add('QN' + n, 'Transistor_BJT', 'MPSA42', 'MPSA42', TO92W,
        {'B': 'QNB_' + name, 'E': 'GND', 'C': 'QNC_' + name}, qx, ay, 'High-voltage NPN level shifter (300 V)')
    yrc = ay - 17.78
    cx = qx + 16.51
    add('RC' + n, 'Device', 'R', '470k', R_FP, {'1': 'QNC_' + name, '2': 'QPB_' + name}, cx, yrc, rot=90)
    x2 = P('RC' + n, '2')[0]
    px = x2 + 5.08
    add('QP' + n, 'Transistor_BJT', 'MPSA92', 'MPSA92', TO92W,
        {'B': 'QPB_' + name, 'E': 'HV', 'C': 'ANBUS_' + name}, px, ay, 'High-voltage PNP high-side anode switch (300 V)', mirror=True)
    add('RE' + n, 'Device', 'R', '100k', R_FP, {'1': 'QPB_' + name, '2': 'HV'}, x2 - 7.62, ay - 3.81, rot=180, tside='left')
    add('RD' + n, 'Device', 'R', '1M 0.5W (pull-down)', R_HV_FP, {'1': 'ANBUS_' + name, '2': 'GND'},
        px + 2.54, ay + 5.08 + 3.81 + 2.54)
    W('QNB_' + name, 'RG%d.2' % i, 'RP%d.1' % i, 'QN%d.B' % i, label=(P('RG%d' % i, '2')[0] + 0.5, P('RG%d' % i, '2')[1], 0))
    W('QNC_' + name, 'QN%d.C' % i, 'v', 'RC%d.1' % i, label=True)
    W('QPB_' + name, 'RC%d.2' % i, 'QP%d.B' % i, label=(x2, P('QP%d' % i, 'B')[1] - 3.5, 90))
    W('QPB_' + name, 'RE%d.1' % i, 'QP%d.B' % i)
    cxp, cyp = P('QP%d' % i, 'C')
    W('ANBUS_' + name, 'QP%d.C' % i, 'RD%d.1' % i)
    W('ANBUS_' + name, (cxp, cyp + 2.54), (cxp + 7.62, cyp + 2.54), label=(cxp + 7.62, cyp + 2.54, 0))


def led_unit(n, lx, ly):
    add('LED%d' % n, 'Device', 'LED_RAGB', 'RGB CA (TBD)', 'LED_THT:LED_D5.0mm-4_RGB',
        {'RK': 'LEDK_R%d' % n, 'A': '+5V', 'GK': 'LEDK_G%d' % n, 'BK': 'LEDK_B%d' % n}, lx, ly)
    xf = BYREF['LED%d' % n]['x'] - 10.16
    for col, pin, dy, val in [('R', 'RK', -10.16, '200'), ('G', 'GK', 0, '120'), ('B', 'BK', 10.16, '120')]:
        ref = 'L%s%d' % (col, n)
        add(ref, 'Device', 'R', val + ' (TBD)', R_FLAT_FP, {'1': 'LEDK_%s%d' % (col, n), '2': 'LED_' + col},
            xf - 2.54 - 3.81, BYREF['LED%d' % n]['y'] + dy, rot=270)
        px, py = P('LED%d' % n, pin)
        W('LEDK_%s%d' % (col, n), 'LED%d.%s' % (n, pin), (xf, py), (xf, BYREF['LED%d' % n]['y'] + dy), '%s.1' % ref)


def build():
    # ---- power input: one 5 V supply feeds the Pi, the LEDs, the K155ID1 chips and the HV module
    add('J1', 'Connector_Generic', 'Conn_01x02', '5V DC in', 'TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal',
        {'1': 'VIN_RAW', '2': 'GND'}, 30, 50, '2-way screw terminal to the chassis-mounted DC socket: 1 = +5 V (centre), '
        '2 = GND (sleeve). Supply: 5 V, 3 A', rot=180, mirror=True, rails='side', vdy=4.0)
    ry = P('J1', '1')[1]
    add('F1', 'Device', 'Polyfuse', 'PTC 3A (TBD)', 'Fuse:Fuse_Bourns_MF-RG300',
        {'1': 'VIN_RAW', '2': '+5V'}, 62, ry, rot=90)
    xd = BYREF['F1']['x'] + 17.78
    add('D2', 'Device', 'D_Zener', 'P6KE6.8A', 'Diode_THT:D_DO-15_P12.70mm_Horizontal',
        {'1': '+5V', '2': 'GND'}, xd, ry + 3.81, 'Unidirectional TVS: clamps surges, and conducts (trips the PTC) if the supply '
        'is connected backwards. No series diode: 5 V cannot spare the drop', rot=270)
    add('C1', 'Device', 'C_Polarized', '1000uF 10V', 'Capacitor_THT:CP_Radial_D10.0mm_P5.00mm',
        {'1': '+5V', '2': 'GND'}, xd + 15.24, ry + 3.81, 'Bulk capacitor near the HV module and the Pi header')
    W('VIN_RAW', 'J1.1', 'F1.1', label=True)
    W('+5V', 'F1.2', 'D2.1', 'C1.1')
    PWR('+5V', *P('C1', '1'))
    PWR('+5V', P('F1', '2')[0] + 5.08, ry, flag=True)
    PWR('GND', P('D2', '2')[0], P('D2', '2')[1] + STUB, flag=True)

    # ---- high-voltage module, its power jumper and test points
    add('J2', 'Connector_Generic', 'Conn_01x04', 'HV module', 'TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-4-5.08_1x04_P5.08mm_Horizontal',
        {'1': 'HVIN', '2': 'GND', '3': 'HV_EN', '4': 'HV'}, 74, 130,
        'Screw terminals to the HV module, which is mounted separately in the chassis: 1 power in (5-9 V), 2 GND, '
        '3 ENABLE (low = HV on, high = HV off), 4 HV out (~170 V)', rails='side')
    add('JP1', 'Connector_Generic', 'Conn_01x02', 'HV module power', 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical',
        {'1': '+5V', '2': 'HVIN'}, 28, 130, 'Fit a jumper to power the module from +5V. Remove it to measure the module '
        'current, or to feed it from a separate 5-9 V supply', rot=180, rails='side')
    W('HVIN', 'JP1.2', 'J2.1', label=True)
    # HV enable: the module's ENABLE pin is active low. A BC337 pulls it low when GPIO 10 is high, and a 10 k pull-up
    # to the module supply keeps the HV OFF whenever the GPIO is low, floating or the Pi is not yet running.
    add('QH1', 'Transistor_BJT', 'BC337', 'BC337', TO92, {'B': 'QHB', 'C': 'HV_EN', 'E': 'GND'}, 800, 130)
    xh = BYREF['QH1']['x'] - 5.08
    add('RH2', 'Device', 'R', '10k', R_FP, {'1': 'QHB', '2': 'GND'}, xh - 3.81, 133.81)
    add('RH1', 'Device', 'R', '1k', R_FP, {'1': 'HV_ON', '2': 'QHB'}, xh - 3.81 - 11.43, 130, rot=90)
    W('QHB', 'RH1.2', 'RH2.1', 'QH1.B')
    add('RH3', 'Device', 'R', '10k', R_FP, {'1': 'HVIN', '2': 'HV_EN'}, 830, 118, rot=90)
    add('R1', 'Device', 'R', '220k 0.5W (bleeder)', R_HV_FP, {'1': 'HV', '2': 'GND'}, 120, 134)
    for i, (ref, net) in enumerate([('TP1', 'HV'), ('TP2', '+5V'), ('TP3', 'GND')]):
        add(ref, 'Connector', 'TestPoint', net, 'TestPoint:TestPoint_THTPad_D2.0mm_Drill1.0mm', {'1': net},
            150 + 20 * i, 126)

    # ---- Raspberry Pi header (bus pins are labelled; wires would only add noise here)
    add('J3', 'Connector_Generic', 'Conn_02x20_Odd_Even', 'Raspberry Pi 40-pin',
        'Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical', dict(PI_PINS), 745, 130,
        'Female header on the bottom side; the Pi Zero 2 WH plugs in underneath', rails='side')

    # ---- anode switches: units (odd tubes) and tens (even tubes)
    anode_switch(1, 'U', 'SEL_U', 292, 62)
    anode_switch(2, 'T', 'SEL_T', 292 + 105, 62)

    # ---- BCD drivers (K155ID1 = 74141), tubes, anode resistors
    for g, (ref, p, label) in enumerate([('U1', 'S', 'Seconds'), ('U2', 'M', 'Minutes'), ('U3', 'H', 'Hours')]):
        cx, cy = 80 + 190 * g, 215
        nets = {'A': '%s_B0' % p, 'B': '%s_B1' % p, 'C': '%s_B2' % p, 'D': '%s_B3' % p, 'VCC': '+5V', 'GND': 'GND'}
        for dig, pin in DRIVER_OUT.items():
            nets[pin] = 'K%s%d' % (p, dig)
        add(ref, '74xx_IEEE', '74141', 'K155ID1', 'Package_DIP:DIP-16_W7.62mm_Socket', nets, cx, cy,
            '%s driver. DIP socket; K155ID1 / 74141 equivalent' % label)
        add('CD%d' % (g + 1), 'Device', 'C', '100nF', C_FP, {'1': '+5V', '2': 'GND'}, cx + 20, cy - 46)
        c = BYREF[ref]
        xs0 = pin_xy(c, find_pin(c, '16'))[0] + 10.16
        tx = xs0 + 40.64
        tubes = []
        for k in range(2):      # k=0 units tube (odd NX, upper), k=1 tens tube (even NX, lower)
            n = 2 * g + k + 1
            grp = 'U' if k == 0 else 'T'
            ty = cy - 20.32 if k == 0 else cy + 22.86      # half-grid offset: tube pins never share a row with driver pins
            tn = {str(dig): 'K%s%d' % (p, dig) for dig in range(10)}
            tn['A'] = 'ANODE_NX%d' % n
            tn['LHDP'] = None
            add('NX%d' % n, 'NixieClock', 'IN-12', 'IN-12', 'nixies-us:nixies-us-IN-12', tn, tx, ty,
                '%s %s tube' % (label, 'units' if k == 0 else 'tens'))
            ay = P('NX%d' % n, 'A')[1]
            add('RA%d' % n, 'Device', 'R', '12k 0.5W (tune)', R_HVH_FP, {'1': 'ANBUS_' + grp, '2': 'ANODE_NX%d' % n},
                P('NX%d' % n, 'A')[0] + STUB + 3.81, ay, rot=270)
            W('ANODE_NX%d' % n, 'NX%d.A' % n, 'RA%d.2' % n)
            tubes.append('NX%d' % n)
        for dig, pin in DRIVER_OUT.items():
            net = 'K%s%d' % (p, dig)
            x0, y0 = pin_xy(c, find_pin(c, pin))
            xd = xs0 + 2.54 * dig
            ys = [P(t, str(dig))[1] for t in tubes]
            for t in tubes:
                HANDLED.add((t, str(dig)))
            HANDLED.add((ref, pin))
            seg(net, (x0, y0), (xd, y0))
            seg(net, (xd, min(ys + [y0])), (xd, max(ys + [y0])))
            for t, ty in zip(tubes, ys):
                seg(net, (xd, ty), (P(t, str(dig))[0], ty))
            LABELS.append(dict(text=net, x=round(x0 + 2.54, 4), y=y0, angle=0))

    # ---- LED backlight: 6 common-anode RGB LEDs, one shared switch per colour
    for n in range(1, 7):
        led_unit(n, 85 + 52 * (n - 1), 345)
    for i, col in enumerate('RGB'):
        qx, qy = 480 + 60 * i, 345
        add('QL%d' % (i + 1), 'Transistor_BJT', 'BC337', 'BC337', TO92,
            {'B': 'QLB_' + col, 'C': 'LED_' + col, 'E': 'GND'}, qx, qy)
        xb = BYREF['QL%d' % (i + 1)]['x'] - 5.08
        add('RL%d' % (i + 1), 'Device', 'R', '10k', R_FP, {'1': 'QLB_' + col, '2': 'GND'}, xb - 3.81, qy + 3.81)
        add('RB%d' % (i + 1), 'Device', 'R', '1k', R_FP, {'1': 'PWM_' + col, '2': 'QLB_' + col}, xb - 3.81 - 11.43, qy, rot=90)
        W('QLB_' + col, 'RB%d.2' % (i + 1), 'RL%d.1' % (i + 1), 'QL%d.B' % (i + 1))

    # ---- mounting holes
    for i, (x, y) in enumerate([(640, 40), (665, 40), (640, 65), (665, 65)]):
        add('H%d' % (i + 1), 'Mechanical', 'MountingHole', 'M3', 'MountingHole:MountingHole_3.2mm_M3_DIN965_Pad_TopBottom',
            {}, x, y)

    finish_pins()


# --------------------------------------------------------------------------- schematic writer

def eff(hide=False, justify=None, size='1.27'):
    e = ['effects', ['font', ['size', size, size]]]
    if justify:
        e.append(['justify'] + justify.split())
    if hide:
        e.append(['hide', 'yes'])
    return e


def wire_node(s, i):
    (x1, y1), (x2, y2) = s['a'], s['b']
    return ['wire', ['pts', ['xy', num(x1), num(y1)], ['xy', num(x2), num(y2)]],
            ['stroke', ['width', '0'], ['type', 'default']], ['uuid', S(uid('wire', i))]]


def label_node(d, i):
    ang = d['angle']
    just = 'left bottom' if ang in (0, 90) else 'right bottom'
    return ['label', S(d['text']), ['at', num(d['x']), num(d['y']), str(ang)], eff(justify=just),
            ['uuid', S(uid('label', i))]]


def nc_node(x, y, key):
    return ['no_connect', ['at', num(x), num(y)], ['uuid', S(uid('nc', key))]]


def rect_bbox(sym):
    """Bounding box (library coordinates, y up) of the rectangles in a symbol, or None."""
    xs, ys = [], []

    def walk(n):
        for ch in n:
            if isinstance(ch, list) and ch:
                if ch[0] == 'rectangle':
                    for k in ('start', 'end'):
                        pt = sexpr.get(ch, k)
                        xs.append(float(pt[1]))
                        ys.append(float(pt[2]))
                else:
                    walk(ch)
    walk(sym)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def text_spots(c, sym):
    """Positions and justification of the Reference and Value texts, kept clear of the wires."""
    x, y = c['x'], c['y']
    pins = lib_pins(c['lib'], c['name'])
    pts = [pin_xy(c, p) for p in pins]
    bb = rect_bbox(sym) if sym else None
    if bb and max(bb[2] - bb[0], bb[3] - bb[1]) < 9:      # small body (resistor, capacitor): place by pin layout
        bb = None
    if c['lib'] == 'power':
        out = {}
        cs, sn = _COS_SIN[c['rot']]
        for key in ('Reference', 'Value'):
            pr = [q for q in sexpr.find(sym, 'property') if q[1] == key]
            at = sexpr.get(pr[0], 'at') if pr else None
            px, py = (float(at[1]), float(at[2])) if at else (0.0, 0.0)
            k = 1.9 if c.get('side') else 1.0      # keep the text clear of neighbouring pins' labels
            px, py = px * k, py * k
            out[key] = (round(x + px * cs - py * sn, 4), round(y - (px * sn + py * cs), 4), None)
        return out
    if not pts:
        return {'Reference': (x, y - 4, None), 'Value': (x, y + 4, None)}
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    if bb:
        cs, sn = _COS_SIN[c['rot']]
        corners = [(bx * cs - by * sn, bx * sn + by * cs) for bx in (bb[0], bb[2]) for by in (bb[1], bb[3])]
        left = x + min(q[0] for q in corners)
        right = x + max(q[0] for q in corners)
        top = y - max(q[1] for q in corners)
        bottom = y - min(q[1] for q in corners)
        return {'Reference': (left + 1.27, top - 1.8, 'left'), 'Value': (left + 1.27, bottom + 1.8 + c.get('vdy', 0.0), 'left')}
    if max(xs) - min(xs) < 0.1:          # vertical two-pin part: text to the right
        dx = 4.4 if c['name'] in ('C_Polarized', 'D_Zener', 'Polyfuse') else 2.2
        if c.get('tside') == 'left':
            return {'Reference': (x - dx, y, 'right'), 'Value': (x - dx, y + 2.54, 'right')}
        return {'Reference': (x + dx, y, 'left'), 'Value': (x + dx, y + 2.54, 'left')}
    if max(ys) - min(ys) < 0.1:          # horizontal two-pin part: text above / below
        return {'Reference': (x, y - 3.2, None), 'Value': (x, y + 3.2, None)}
    if max(xs) - min(xs) > 8 and min(xs) < x - 1 and max(xs) > x + 1:
        return {'Reference': (x, min(ys) - 3.5, None), 'Value': (x, max(ys) + 3.5, None)}
    return {'Reference': (max(xs) + 2.2, y - 1.4, 'left'), 'Value': (max(xs) + 2.2, y + 1.4, 'left')}


def instance_node(c, sym, project_uuid=ROOT_UUID):
    ref, x, y = c['ref'], c['x'], c['y']
    power = c['lib'] == 'power'
    node = ['symbol', ['lib_id', S('%s:%s' % (c['lib'], c['name']))], ['at', num(x), num(y), str(c['rot'])]]
    if c.get('mirror'):
        node.append(['mirror', 'x'])
    node += [['unit', '1'], ['exclude_from_sim', 'no'], ['in_bom', 'no' if power else 'yes'],
            ['on_board', 'no' if power else 'yes'], ['dnp', 'no'], ['uuid', S(uid('sym', ref))]]
    spots = text_spots(c, sym)
    desc = c['desc'] or (lib.prop(sym, 'Description') if sym else '')
    for key, val, hide in [('Reference', ref, ref.startswith('#')), ('Value', c['value'], c['name'] == 'PWR_FLAG'),
                           ('Footprint', c['fp'], True), ('Datasheet', '~', True), ('Description', desc, True)]:
        px, py, just = spots.get(key, (x, y, None))
        if c['rot'] == 180 and just:         # KiCad mirrors justification with the symbol
            just = {'left': 'right', 'right': 'left'}[just]
        node.append(['property', S(key), S(val), ['at', num(px), num(py), '90' if c['rot'] in (90, 270) else '0'],
                     eff(hide=hide, justify=just)])
    for p in lib_pins(c['lib'], c['name']):
        node.append(['pin', S(p['number']), ['uuid', S(uid('pin', ref, p['number']))]])
    node.append(['instances', ['project', S(PROJECT), ['path', S('/' + project_uuid), ['reference', S(ref)], ['unit', '1']]]])
    return node


def on_segment(pt, a, b, strict):
    """pt lies on the axis-aligned segment a-b (strict: not at an endpoint)."""
    if a[0] == b[0] == pt[0]:
        lo, hi = sorted((a[1], b[1]))
        return (lo < pt[1] < hi) if strict else (lo <= pt[1] <= hi)
    if a[1] == b[1] == pt[1]:
        lo, hi = sorted((a[0], b[0]))
        return (lo < pt[0] < hi) if strict else (lo <= pt[0] <= hi)
    return False


def check_wiring():
    """No wire end or pin may touch a wire of another net (that would short them in KiCad)."""
    errors = []
    pins = []
    for c in COMPONENTS:
        for p in lib_pins(c['lib'], c['name']):
            pins.append((net_of_pin(c, p), pin_xy(c, p), c['ref'], p['number']))
    for i, s in enumerate(SEGS):
        for t in SEGS[i + 1:]:
            if s['net'] == t['net']:
                continue
            for e, o in ((s['a'], t), (s['b'], t), (t['a'], s), (t['b'], s)):
                if on_segment(e, o['a'], o['b'], False):
                    errors.append('wire end %s of %s touches a wire of %s' % (e, s['net'] if o is t else t['net'], o['net']))
            hs = s['a'][1] == s['b'][1]
            ht = t['a'][1] == t['b'][1]
            if hs == ht:                 # parallel: collinear overlap?
                k = 1 if hs else 0
                if s['a'][k] == t['a'][k]:
                    j = 0 if hs else 1
                    lo = max(min(s['a'][j], s['b'][j]), min(t['a'][j], t['b'][j]))
                    hi = min(max(s['a'][j], s['b'][j]), max(t['a'][j], t['b'][j]))
                    if lo < hi:
                        errors.append('wires of %s and %s overlap at %s' % (s['net'], t['net'], s['a']))
    for net, xy, ref, pn in pins:
        for s in SEGS:
            if s['net'] != net and on_segment(xy, s['a'], s['b'], False):
                errors.append('pin %s.%s (%s) touches a wire of %s' % (ref, pn, net, s['net']))
    return errors


def junctions():
    """Points where three or more connections meet (wire ends, wires passing through, pins)."""
    count = {}
    for s in SEGS:
        for e in (s['a'], s['b']):
            count[e] = count.get(e, 0) + 1
    for c in COMPONENTS:
        for p in lib_pins(c['lib'], c['name']):
            xy = pin_xy(c, p)
            count[xy] = count.get(xy, 0) + 1
    pts = set(count)
    out = []
    for q in sorted(pts):
        n = count[q]
        for s in SEGS:
            if on_segment(q, s['a'], s['b'], True):
                n += 2
        if n >= 3 and any(q in (s['a'], s['b']) or on_segment(q, s['a'], s['b'], True) for s in SEGS):
            out.append(q)
    return out


def canonical_tube_library(outdir):
    """Write NixieClock.kicad_sym and let KiCad rewrite it in its current format, so the copy embedded in
    the schematic matches the library exactly (otherwise ERC reports a symbol mismatch)."""
    path = os.path.join(outdir, PROJECT + '.kicad_sym')
    t = tube_symbol()
    t[1] = S('IN-12')
    with open(path, 'w') as f:
        f.write(sexpr.dump(['kicad_symbol_lib', ['version', '20251024'], ['generator', S('nixie_gen')],
                            ['generator_version', S('1.0')], t]) + '\n')
    if os.path.exists(KICAD_CLI):
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, 'out.kicad_sym')
        subprocess.run([KICAD_CLI, 'sym', 'upgrade', '--force', '-o', out, path], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.copy(out, path)
        shutil.rmtree(tmp)
    else:
        print('warning: kicad-cli not found; tube symbol left in generator format (ERC may report a mismatch)')
    root = sexpr.parse(open(path).read())
    return sexpr.find(root, 'symbol')[0]


def write_tables(outdir):
    """Project library tables, so the project does not depend on the user's global KiCad configuration."""
    sym_libs = sorted({c['lib'] for c in COMPONENTS if c['lib'] != 'NixieClock'})
    fp_libs = sorted({c['fp'].split(':')[0] for c in COMPONENTS if c['fp'] and not c['fp'].startswith('nixies-us:')})
    with open(os.path.join(outdir, 'sym-lib-table'), 'w') as f:
        f.write('(sym_lib_table\n  (version 7)\n')
        f.write('  (lib (name "NixieClock")(type "KiCad")(uri "${KIPRJMOD}/NixieClock.kicad_sym")(options "")'
                '(descr "Nixie clock project symbols"))\n')
        for n in sym_libs:
            f.write('  (lib (name "%s")(type "KiCad")(uri "${KICAD10_SYMBOL_DIR}/%s.kicad_sym")(options "")(descr ""))\n' % (n, n))
        f.write(')\n')
    with open(os.path.join(outdir, 'fp-lib-table'), 'w') as f:
        f.write('(fp_lib_table\n  (version 7)\n')
        for n in fp_libs:
            f.write('  (lib (name "%s")(type "KiCad")(uri "${KICAD10_FOOTPRINT_DIR}/%s.pretty")(options "")(descr ""))\n' % (n, n))
        f.write(')\n')


def generate(outdir):
    build()
    errors = check_wiring()
    if errors:
        raise SystemExit('wiring errors:\n  ' + '\n  '.join(errors[:40]))
    os.makedirs(outdir, exist_ok=True)
    global _tube
    _tube = canonical_tube_library(outdir)
    libsyms, seen, nodes = [], {}, []
    for c in COMPONENTS:
        key = '%s:%s' % (c['lib'], c['name'])
        sym = _tube if c['lib'] == 'NixieClock' else lib.flatten(c['lib'], c['name'])
        if key not in seen:
            seen[key] = sym
            emb = sexpr.parse(sexpr.dump(sym))     # deep copy
            emb[1] = S(key)
            libsyms.append(emb)
        nodes.append(instance_node(c, sym))
    extras = [wire_node(s, i) for i, s in enumerate(SEGS)]
    extras += [label_node(d, i) for i, d in enumerate(LABELS)]
    for q in junctions():
        extras.append(['junction', ['at', num(q[0]), num(q[1])], ['diameter', '0'], ['color', '0', '0', '0', '0'],
                       ['uuid', S(uid('junction', q))]])
    for c in COMPONENTS:
        for (x, y, pn) in c.get('nc', []):
            extras.append(nc_node(x, y, (c['ref'], pn)))

    notes = []
    for text, x, y in NOTES:
        notes.append(['text', S(text), ['exclude_from_sim', 'no'], ['at', num(x), num(y), '0'],
                      eff(justify='left bottom', size='2.54'), ['uuid', S(uid('note', text))]])

    out = ['kicad_sch', ['version', '20250114'], ['generator', S('eeschema')], ['generator_version', S('9.0')],
           ['uuid', S(ROOT_UUID)], ['paper', S('A1')],
           ['title_block', ['title', S('Nixie Clock v2')], ['date', S('2026-12-25')], ['rev', S('A')],
            ['comment', '1', S('Generated by Hardware/pcb-v2/tools/gen_schematic.py')],
            ['comment', '2', S('See Hardware/pcb-v2/DESIGN.md. Values marked TBD are unverified.')]],
           ['lib_symbols'] + libsyms] + extras + notes + nodes + [
        ['sheet_instances', ['path', S('/'), ['page', S('1')]]], ['embedded_fonts', 'no']]
    path = os.path.join(outdir, PROJECT + '.kicad_sch')
    with open(path, 'w') as f:
        f.write(sexpr.dump(out) + '\n')

    write_tables(outdir)
    pro = os.path.join(outdir, PROJECT + '.kicad_pro')
    if not os.path.exists(pro):
        with open(pro, 'w') as f:
            f.write('{\n  "meta": {\n    "filename": "%s.kicad_pro",\n    "version": 3\n  }\n}\n' % PROJECT)
    return path


NOTES = [('POWER INPUT (single 5 V supply)', 25, 30), ('HIGH VOLTAGE MODULE + TEST POINTS', 25, 108),
         ('RASPBERRY PI HEADER (bottom side)', 700, 85), ('ANODE SWITCH: UNITS TUBES (NX1, NX3, NX5)', 270, 22),
         ('ANODE SWITCH: TENS TUBES (NX2, NX4, NX6)', 375, 22),
         ('SECONDS: driver U1, tubes NX1 (units) and NX2 (tens)', 30, 148),
         ('MINUTES: driver U2, tubes NX3 and NX4', 220, 148), ('HOURS: driver U3, tubes NX5 and NX6', 410, 148),
         ('LED BACKLIGHT: 6 common-anode RGB LEDs, one switch per colour', 30, 300)]


_tube = None


NIXIE_MOD = os.environ.get('NIXIE_MOD', os.path.expanduser(
    '~/Documents/Development/Eagle-and-KiCAD-Nixie-Libs/nixies-us.mod'))


def check_tube_footprint():
    """If the third-party library is installed, check the module exists and its pads match the symbol's pins."""
    if not os.path.exists(NIXIE_MOD):
        return ['nixies-us.mod not found at %s (set NIXIE_MOD); tube footprint not verified' % NIXIE_MOD]
    text = open(NIXIE_MOD, errors='replace').read()
    name = 'nixies-us-IN-12'
    start = text.find('$MODULE %s\n' % name)
    if start < 0:
        return ['footprint %s not found in %s' % (name, NIXIE_MOD)]
    body = text[start:text.index('$EndMODULE', start)]
    pads = {line.split()[1].strip('"') for line in body.splitlines() if line.startswith('Sh ')}
    pins = {p['number'] for p in lib.pins(_tube)}
    problems = []
    if pins - pads:
        problems.append('symbol pins with no footprint pad: %s' % sorted(pins - pads))
    return problems


def check_footprints():
    """Every footprint (except third-party ones) must exist in KiCad's standard libraries."""
    missing = []
    for c in COMPONENTS:
        fp = c['fp']
        if not fp or fp.startswith('nixies-us:'):
            continue
        libname, name = fp.split(':')
        if not os.path.exists(os.path.join(FP_DIR, libname + '.pretty', name + '.kicad_mod')):
            missing.append((c['ref'], fp))
    return missing


if __name__ == '__main__':
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'kicad')
    path = generate(os.path.abspath(out))
    miss = check_footprints()
    print('wrote', path, '(%d components)' % len(COMPONENTS))
    for problem in check_tube_footprint():
        print('tube footprint:', problem)
        if 'not verified' not in problem:
            miss.append(problem)
    if miss:
        print('MISSING FOOTPRINTS:', miss)
        sys.exit(1)
