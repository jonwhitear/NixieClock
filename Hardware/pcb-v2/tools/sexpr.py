"""Tiny KiCad S-expression reader/writer helpers (stdlib only)."""
import re

class Str(str):
    """A quoted string."""


_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))')


def parse(text):
    """Parse text into nested lists. Strings keep a marker class so they round-trip."""
    stack, cur = [], []
    pos = 0
    while True:
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            break
        pos = m.end()
        op, cl, qs, atom = m.groups()
        if op:
            stack.append(cur)
            cur = []
        elif cl:
            done = cur
            cur = stack.pop()
            cur.append(done)
        elif qs is not None:
            cur.append(Str(qs.replace('\\"', '"').replace('\\\\', '\\')))
        else:
            cur.append(atom)
    return cur[0] if len(cur) == 1 else cur


def is_str(x):
    return isinstance(x, Str)


def dump(node, indent=0):
    """Serialise back to KiCad-style text (tabs, one list per line when it contains lists)."""
    if isinstance(node, list):
        if not any(isinstance(c, list) for c in node):
            return '(' + ' '.join(dump(c) for c in node) + ')'
        pad = '\t' * (indent + 1)
        head, rest = [], []
        for c in node:
            (rest if isinstance(c, list) else head if not rest else rest).append(c)
        out = '(' + ' '.join(dump(c) for c in head)
        for c in node[len(head):]:
            out += '\n' + pad + dump(c, indent + 1)
        return out + '\n' + '\t' * indent + ')'
    if is_str(node):
        return '"' + node.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return str(node)


def find(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def get(node, key, default=None):
    r = find(node, key)
    return r[0] if r else default
