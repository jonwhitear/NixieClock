#!/usr/bin/env python3
"""Generate the Nixie Clock v2 KiCad schematic from the circuit description below.

Usage:  python3 gen_schematic.py [output_dir]      (default: ../kicad)

The circuit follows Hardware/pcb-v2/DESIGN.md. Symbols are read from KiCad's own
libraries (see kicadlib.py). Every pin is connected by a short wire stub ending in a
net label, so the netlist is explicit and easy to check (see check_netlist.py); the layout
on the sheet is only a rough starting point, for tidying in the KiCad GUI.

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
}

R_FP = 'Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal'       # 0.25 W
R_HV_FP = 'Resistor_THT:R_Axial_DIN0309_L9.0mm_D3.2mm_P12.70mm_Horizontal'    # 0.5 W
C_FP = 'Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm'
TO92 = 'Package_TO_SOT_THT:TO-92_Inline'

COMPONENTS = []     # dicts: ref, lib, name, value, fp, nets, x, y, desc


def add(ref, libname, symname, value, fp, nets, x, y, desc=''):
    COMPONENTS.append(dict(ref=ref, lib=libname, name=symname, value=value, fp=fp,
                           nets=nets, x=x, y=y, desc=desc))


def build():
    # ---- power input: a single 5 V supply feeds the Pi, the LEDs, the K155ID1 chips and the HV module
    add('J1', 'Connector', 'Barrel_Jack', '5V DC in', 'Connector_BarrelJack:BarrelJack_Horizontal',
        {'1': 'VIN_RAW', '2': 'GND'}, 40, 40, '2.1 mm barrel jack, centre positive, 5 V 3 A supply')
    add('F1', 'Device', 'Polyfuse', 'PTC 3A hold (TBD)', 'Fuse:Fuse_Bourns_MF-RG300',
        {'1': 'VIN_RAW', '2': '+5V'}, 80, 40)
    add('D2', 'Device', 'D_Zener', 'P6KE6.8A (unidirectional TVS)', 'Diode_THT:D_DO-15_P12.70mm_Horizontal',
        {'1': '+5V', '2': 'GND'}, 120, 40,
        'Clamps surges; with reversed polarity it conducts and trips the PTC (no series diode: 5 V cannot spare the drop)')
    add('C1', 'Device', 'C_Polarized', '1000uF 10V', 'Capacitor_THT:CP_Radial_D10.0mm_P5.00mm',
        {'1': '+5V', '2': 'GND'}, 160, 40, 'Bulk capacitor near the HV module and the Pi header')

    # ---- high-voltage module and test points
    add('J2', 'Connector_Generic', 'Conn_01x04', 'HV module (TBD)',
        'Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical',
        {'1': 'HVIN', '2': 'GND', '3': 'HV', '4': 'GND'}, 60, 100,
        'Plug-in 5 V to ~180 V module: 1 +5V, 2 GND, 3 HV out, 4 GND (pinout TBD)')
    add('JP1', 'Connector_Generic', 'Conn_01x02', 'HV module power (fit jumper)',
        'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical', {'1': '+5V', '2': 'HVIN'}, 230, 100,
        'Fit a jumper to power the module from +5V. Remove it to measure the module current, or to feed pin 2 '
        'from a separate 5-9 V supply')
    add('R1', 'Device', 'R', '220k 0.5W (bleeder)', R_HV_FP, {'1': 'HV', '2': 'GND'}, 110, 100)
    for i, (ref, net) in enumerate([('TP1', 'HV'), ('TP2', '+5V'), ('TP3', 'GND')]):
        add(ref, 'Connector', 'TestPoint', net, 'TestPoint:TestPoint_THTPad_D2.0mm_Drill1.0mm',
            {'1': net}, 150 + 20 * i, 100)

    # ---- Pi header
    add('J3', 'Connector_Generic', 'Conn_02x20_Odd_Even', 'Raspberry Pi 40-pin',
        'Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical', dict(PI_PINS), 330, 190,
        'Female header on the bottom side; the Pi Zero 2 WH plugs in underneath')

    # ---- anode switches: units (odd tubes) and tens (even tubes)
    for g, (sel, x0) in enumerate([('SEL_U', 270), ('SEL_T', 270)]):
        name = 'U' if g == 0 else 'T'
        y0 = 40 + 90 * g
        i = g + 1
        base = 'QN%d' % i
        add('RG%d' % i, 'Device', 'R', '3.3k', R_FP, {'1': sel, '2': 'QNB_' + name}, x0, y0)
        add('RP%d' % i, 'Device', 'R', '47k', R_FP, {'1': 'QNB_' + name, '2': 'GND'}, x0 + 25, y0)
        add(base, 'Transistor_BJT', 'MPSA42', 'MPSA42', TO92,
            {'B': 'QNB_' + name, 'E': 'GND', 'C': 'QNC_' + name}, x0 + 55, y0,
            'High-voltage NPN level shifter (300 V)')
        add('RC%d' % i, 'Device', 'R', '470k', R_FP, {'1': 'QNC_' + name, '2': 'QPB_' + name}, x0 + 85, y0)
        add('QP%d' % i, 'Transistor_BJT', 'MPSA92', 'MPSA92', TO92,
            {'B': 'QPB_' + name, 'E': 'HV', 'C': 'ANBUS_' + name}, x0 + 115, y0,
            'High-voltage PNP high-side anode switch (300 V)')
        add('RE%d' % i, 'Device', 'R', '100k', R_FP, {'1': 'QPB_' + name, '2': 'HV'}, x0 + 145, y0)
        add('RD%d' % i, 'Device', 'R', '1M 0.5W (anode pull-down, optional)', R_HV_FP,
            {'1': 'ANBUS_' + name, '2': 'GND'}, x0 + 175, y0)

    # ---- BCD drivers (K155ID1 = 74141), tubes, anode resistors
    drivers = [('U1', 'S', 'Seconds'), ('U2', 'M', 'Minutes'), ('U3', 'H', 'Hours')]
    for d, (ref, p, label) in enumerate(drivers):
        x = 40 + 130 * d
        nets = {'A': '%s_B0' % p, 'B': '%s_B1' % p, 'C': '%s_B2' % p, 'D': '%s_B3' % p,
                'VCC': '+5V', 'GND': 'GND'}
        for dig, pin in DRIVER_OUT.items():
            nets[pin] = 'K%s%d' % (p, dig)
        add(ref, '74xx_IEEE', '74141', 'K155ID1', 'Package_DIP:DIP-16_W7.62mm_Socket', nets, x, 285,
            '%s driver. DIP socket; K155ID1 / 74141 equivalent' % label)
        add('CD%d' % (d + 1), 'Device', 'C', '100nF', C_FP, {'1': '+5V', '2': 'GND'}, x + 45, 245)
        for k in range(2):      # k=0 units tube (odd NX), k=1 tens tube (even NX)
            n = 2 * d + k + 1
            grp = 'U' if k == 0 else 'T'
            tn = {str(dig): 'K%s%d' % (p, dig) for dig in range(10)}
            tn['A'] = 'ANODE_NX%d' % n
            tn['LHDP'] = None
            add('NX%d' % n, 'NixieClock', 'IN-12', 'IN-12', 'nixies-us:nixies-us-IN-12', tn,
                40 + 65 * (n - 1), 390, '%s %s tube' % (label, 'units' if k == 0 else 'tens'))
            add('RA%d' % n, 'Device', 'R', '12k 0.5W (anode, tune on the bench)', R_HV_FP,
                {'1': 'ANBUS_' + grp, '2': 'ANODE_NX%d' % n}, 40 + 65 * (n - 1), 440)

    # ---- LED backlight: 6 common-anode RGB LEDs, one shared switch per colour
    for n in range(1, 7):
        x = 40 + 40 * (n - 1)
        add('LED%d' % n, 'Device', 'LED_RAGB', 'RGB common anode (TBD)', 'LED_THT:LED_D5.0mm-4_RGB',
            {'RK': 'LEDK_R%d' % n, 'A': '+5V', 'GK': 'LEDK_G%d' % n, 'BK': 'LEDK_B%d' % n}, x, 470)
        for c, col, val in [(0, 'R', '200'), (1, 'G', '120'), (2, 'B', '120')]:
            add('L%s%d' % (col, n), 'Device', 'R', val + ' (TBD)', R_FP,
                {'1': 'LEDK_%s%d' % (col, n), '2': 'LED_' + col}, x, 498 + 24 * c)
    for i, col in enumerate('RGB'):
        x = 330 + 50 * i
        add('QL%d' % (i + 1), 'Transistor_BJT', 'BC337', 'BC337', TO92,
            {'B': 'QLB_' + col, 'C': 'LED_' + col, 'E': 'GND'}, x, 470)
        add('RB%d' % (i + 1), 'Device', 'R', '1k', R_FP, {'1': 'PWM_' + col, '2': 'QLB_' + col}, x, 505)
        add('RL%d' % (i + 1), 'Device', 'R', '10k', R_FP, {'1': 'QLB_' + col, '2': 'GND'}, x, 535)

    # ---- mounting holes
    for i, (x, y) in enumerate([(500, 40), (520, 40), (500, 60), (520, 60)]):
        add('H%d' % (i + 1), 'Mechanical', 'MountingHole', 'M3', 'MountingHole:MountingHole_3.2mm_M3_DIN965_Pad_TopBottom',
            {}, x, y)

    # ---- power flags (satisfy ERC: the rails are fed through passive parts)
    for i, net in enumerate(['+5V', 'GND']):
        add('#FLG0%d' % (i + 1), 'power', 'PWR_FLAG', 'PWR_FLAG', '', {'1': net}, 500 + 20 * i, 100)


# --------------------------------------------------------------------------- schematic writer

def snap(v):
    return round(v / GRID) * GRID


def eff(hide=False, justify=None, size='1.27'):
    e = ['effects', ['font', ['size', size, size]]]
    if justify:
        e.append(['justify'] + justify.split())
    if hide:
        e.append(['hide', 'yes'])
    return e


def wire(x1, y1, x2, y2, key):
    return ['wire', ['pts', ['xy', num(x1), num(y1)], ['xy', num(x2), num(y2)]],
            ['stroke', ['width', '0'], ['type', 'default']], ['uuid', S(uid('wire', key))]]


def label(text, x, y, angle, key):
    just = 'left bottom' if angle in (0, 90) else 'right bottom'
    return ['label', S(text), ['at', num(x), num(y), str(angle)], eff(justify=just), ['uuid', S(uid('label', key))]]


def no_connect(x, y, key):
    return ['no_connect', ['at', num(x), num(y)], ['uuid', S(uid('nc', key))]]


OUT_ANGLE = {0: 180, 90: 270, 180: 0, 270: 90}    # pin angle -> label angle (text points away from the body)
OUT_VEC = {0: (-1, 0), 90: (0, 1), 180: (1, 0), 270: (0, -1)}   # sheet-space outward direction


def instance_nodes(c, sym, project_uuid=ROOT_UUID):
    """Return (symbol_node, extra_nodes) for one component."""
    ref, x, y = c['ref'], c['x'], c['y']
    pins = lib.pins(sym) if sym else []
    power = c['lib'] == 'power'
    ys = [y - p['y'] for p in pins] or [y]
    ytop, ybot = min(ys) - 5.08, max(ys) + 5.08
    node = ['symbol', ['lib_id', S('%s:%s' % (c['lib'], c['name']))], ['at', num(x), num(y), '0'], ['unit', '1'],
            ['exclude_from_sim', 'no'], ['in_bom', 'no' if power else 'yes'],
            ['on_board', 'no' if power else 'yes'], ['dnp', 'no'], ['uuid', S(uid('sym', ref))]]
    refprops = [('Reference', ref, (x, ytop), False), ('Value', c['value'], (x, ybot), False),
                ('Footprint', c['fp'], (x, y), True), ('Datasheet', '~', (x, y), True),
                ('Description', c['desc'] or lib.prop(sym, 'Description') if sym else '', (x, y), True)]
    for key, val, (px, py), hide in refprops:
        node.append(['property', S(key), S(val), ['at', num(px), num(py), '0'], eff(hide=hide)])
    extras = []
    for p in pins:
        node.append(['pin', S(p['number']), ['uuid', S(uid('pin', ref, p['number']))]])
        px, py = x + p['x'], y - p['y']
        if p['number'] in c['nets']:
            net = c['nets'][p['number']]
        elif p['name'] in c['nets']:
            net = c['nets'][p['name']]
        else:
            net = None          # not mentioned: leave the pin explicitly unconnected
        if net is None:
            if not p['hidden']:
                extras.append(no_connect(px, py, (ref, p['number'])))
            continue
        dx, dy = OUT_VEC[int(p['angle']) % 360]
        ex, ey = px + dx * GRID, py + dy * GRID
        extras.append(wire(px, py, ex, ey, (ref, p['number'])))
        extras.append(label(net, ex, ey, OUT_ANGLE[int(p['angle']) % 360], (ref, p['number'])))
    node.append(['instances', ['project', S(PROJECT), ['path', S('/' + project_uuid), ['reference', S(ref)], ['unit', '1']]]])
    return node, extras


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
    os.makedirs(outdir, exist_ok=True)
    global _tube
    _tube = canonical_tube_library(outdir)
    libsyms, seen = [], {}
    nodes, extras = [], []
    for c in COMPONENTS:
        c['x'], c['y'] = snap(c['x']), snap(c['y'])
        key = '%s:%s' % (c['lib'], c['name'])
        if c['lib'] == 'NixieClock':
            sym = _tube
        else:
            sym = lib.flatten(c['lib'], c['name'])
        if key not in seen:
            seen[key] = sym
            emb = sexpr.parse(sexpr.dump(sym))     # deep copy
            emb[1] = S(key)
            libsyms.append(emb)
        n, ex = instance_nodes(c, sym)
        nodes.append(n)
        extras.extend(ex)

    notes = []
    for text, x, y in [('POWER INPUT (single 5 V supply)', 25, 25), ('HIGH VOLTAGE MODULE + TEST POINTS', 25, 85),
                       ('RASPBERRY PI HEADER (bottom side)', 290, 150), ('ANODE SWITCH: UNITS TUBES (NX1, NX3, NX5)', 235, 25),
                       ('ANODE SWITCH: TENS TUBES (NX2, NX4, NX6)', 235, 115),
                       ('BCD DRIVERS (K155ID1) + TUBES: cathodes of each pair are paralleled', 25, 230),
                       ('LED BACKLIGHT: 6 common-anode RGB LEDs, one switch per colour', 25, 450)]:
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
