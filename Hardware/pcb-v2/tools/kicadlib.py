"""Read symbols from KiCad's standard libraries and prepare them for embedding in a schematic."""
import copy
import os

import sexpr

SYMBOL_DIR = os.environ.get(
    'KICAD_SYMBOL_DIR',
    '/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols')
_cache = {}


def _load(lib):
    if lib not in _cache:
        root = sexpr.parse(open(os.path.join(SYMBOL_DIR, lib + '.kicad_sym')).read())
        _cache[lib] = {s[1]: s for s in sexpr.find(root, 'symbol')}
    return _cache[lib]


def flatten(lib, name):
    """Return the symbol with any `extends` resolved into a standalone definition (name unqualified)."""
    s = _load(lib)[name]
    ext = sexpr.get(s, 'extends')
    if not ext:
        return copy.deepcopy(s)
    parent = flatten(lib, ext[1])
    old = parent[1]
    out = [parent[0], sexpr.Str(name)]
    child_props = {p[1]: p for p in sexpr.find(s, 'property')}
    parent_props = {n[1] for n in parent[2:] if isinstance(n, list) and n and n[0] == 'property'}
    extra = [copy.deepcopy(p) for k, p in child_props.items() if k not in parent_props]
    last_prop = max(i for i, n in enumerate(parent[2:])
                    if isinstance(n, list) and n and n[0] == 'property')
    for i, node in enumerate(parent[2:]):
        if isinstance(node, list) and node and node[0] == 'property' and node[1] in child_props:
            out.append(copy.deepcopy(child_props[node[1]]))
        elif isinstance(node, list) and node and node[0] == 'symbol':
            sub = copy.deepcopy(node)
            sub[1] = sexpr.Str(sub[1].replace(old, name, 1))
            out.append(sub)
        else:
            out.append(copy.deepcopy(node))
        if i == last_prop:
            out.extend(extra)
    return out


def pins(sym):
    """List of dicts for every pin: number, name, type, x, y (library coords), angle, length, hidden."""
    res = []

    def walk(x):
        for c in x:
            if isinstance(c, list) and c:
                if c[0] == 'pin':
                    at, nm, num, ln = (sexpr.get(c, k) for k in ('at', 'name', 'number', 'length'))
                    hide = ('hide' in c) or (sexpr.get(c, 'hide') is not None and sexpr.get(c, 'hide')[1] == 'yes')
                    res.append(dict(number=str(num[1]), name=str(nm[1]), type=c[1],
                                    x=float(at[1]), y=float(at[2]), angle=float(at[3]),
                                    length=float(ln[1]), hidden=hide))
                else:
                    walk(c)
    walk(sym)
    return res


def prop(sym, key, default=''):
    for p in sexpr.find(sym, 'property'):
        if p[1] == key:
            return str(p[2])
    return default
