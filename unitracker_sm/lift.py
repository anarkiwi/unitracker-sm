"""A machine from the C of a deity-informant lift, and the C's own writes to hold it to."""

import argparse
import ctypes
from importlib.util import find_spec
from itertools import count
import json
import operator
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np
from pycparser import c_ast
from tqdm import tqdm
from wayward_eagle import c

from .counted import counted
from .model import LANE, Machine
from .shrink import shrink

INCLUDE = Path(__file__).parent / "include"
#: The bits of a C type and whether it is signed.
TYPES = {"uint8_t": (8, False), "int8_t": (8, True), "uint16_t": (16, False), "int16_t": (16, True)}
#: The bits of a value no C type narrows.
WIDE = 32
FOLD = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.floordiv,
    "<<": operator.lshift,
    ">>": operator.rshift,
    "&": operator.and_,
    "|": operator.or_,
    "^": operator.xor,
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
    "<=": operator.le,
    ">=": operator.ge,
}
UNARY = {"-": operator.neg, "~": operator.invert, "+": operator.pos, "!": operator.not_}
#: The cell every device register is a lane of, the entries of a lift and its two triggers.
IO, ENTRIES = "io", {"init": "tune_init", "frame": "tune_play"}


def fold(node, known=None):
    """The number a constant C expression is, its variables those ``known``."""
    if isinstance(node, c_ast.Constant):
        return int(node.value.rstrip("uUlL"), 0)
    if isinstance(node, c_ast.ID):
        return known[node.name]
    if isinstance(node, c_ast.Cast):
        value, (bits, signed) = fold(node.expr, known), TYPES.get(type_of(node.to_type), (0, False))
        value = value & ((1 << bits) - 1) if bits else value
        return (value ^ (1 << bits - 1)) - (1 << bits - 1) if signed else value
    if isinstance(node, c_ast.UnaryOp):
        return int(UNARY[node.op](fold(node.expr, known)))
    return int(FOLD[node.op](fold(node.left, known), fold(node.right, known)))


def place(node):
    """``(storage, offset)`` of a C expression that points into a storage array."""
    if isinstance(node, c_ast.ID):
        return node.name, 0
    if isinstance(node, c_ast.Cast):
        return place(node.expr)
    try:
        (name, at), by = place(node.left), fold(node.right)
    except (KeyError, AttributeError, TypeError):
        (name, at), by = place(node.right), fold(node.left)
    return name, FOLD[node.op](at, by)


def plus(left, right):
    """The sum of two expressions as text, a number where both are and nothing added for 0."""
    if left.isdecimal() and right.isdecimal():
        return str(int(left) + int(right))
    return left if right == "0" else right if left == "0" else f"({left} + {right})"


def closed(steps, inside=frozenset()):
    """Whether control leaves ``steps`` only at their end: no return, goto or label among
    them, and no break or continue but of a loop or switch that is ``inside`` them."""
    for kind, *step in steps:
        if kind in ("return", "goto", "label") or kind in ("break", "continue") and kind not in inside:
            return False
        if kind == "if" and not (closed(step[1], inside) and closed(step[2], inside)):
            return False
        if kind == "loop" and not closed(step[0] + step[1], inside | {"break", "continue"}):
            return False
        if kind == "switch" and not all(closed(body, inside | {"break"}) for _, body in step[1]):
            return False
    return True


def type_of(node):
    """The name of the type a declaration, parameter or cast gives."""
    while not isinstance(node, c_ast.IdentifierType):
        node = node.type
    return node.names[-1]


def load(case, name="lift.c"):
    """The C file ``name`` of the lift in directory ``case``, read by wayward-eagle's clang."""
    return c.load(Path(case) / name, include=[INCLUDE, case], args=["-DCGEN_HOST"])


def fixed(node, storage):
    """``(storage, offset)`` of a C expression that is a constant pointer into ``storage``."""
    try:
        base, at = place(node)
    except (KeyError, AttributeError, TypeError):
        return None
    return (base, at) if base in storage and 0 <= at < len(storage[base][0]) else None


def anchors(node, storage):
    """``(storage, offset, bare)`` of each greatest constant pointer in a tree: where it points,
    and whether it is the storage's own name."""
    if fixed(node, storage):
        return {(*fixed(node, storage), isinstance(node, c_ast.ID))}
    return set().union(*(anchors(kid, storage) for kid in c.kids(node)))


def stores(tree, storage):
    """The anchors the C of ``tree`` stores through, those of an index left out."""
    through = (n.name if isinstance(n, c_ast.ArrayRef) else n for n in map(c.stored, c.walk(tree)) if n is not None)
    return set().union(*(anchors(n, storage) for n in through))


def header(case):
    """``{view: (storage, offset, length)}`` of the names the header of the lift in ``case``
    gives a place and a length."""
    path = str(Path(case) / "lift.h")
    macros = subprocess.run([*c.command(), "-E", "-dM", path], capture_output=True, text=True, check=True).stdout
    bodies = dict(re.findall(r"^#define (\w+) ([^,\n]+)$", macros, re.M))
    named = [n for n in bodies if n + "_LEN" in bodies]
    text = '#include "lift.h"\nCGEN_STORAGE\n'
    text += "".join(f"const void *const at_{n} = {n};\nenum {{ len_{n} = {n}_LEN }};\n" for n in named)
    with tempfile.TemporaryDirectory() as made:
        (Path(made) / "views.c").write_text(text)
        decls = c.load(Path(made) / "views.c", include=[INCLUDE, case]).ast.ext
    at = {d.name[3:]: place(d.init) for d in decls if (d.name or "").startswith("at_")}
    size = {
        e.name[4:]: fold(e.value) for d in decls if isinstance(d.type, c_ast.Enum) for e in d.type.values.enumerators
    }
    return {name: (*at[name], size[name]) for name in at}


def views(unit, case):
    """What the C of ``unit`` names of memory: ``({storage: (numbers, bits)}, {view: (storage,
    offset, length)})``, a storage array a view of itself."""
    arrays = [d for d in unit.ast.ext if isinstance(d, c_ast.Decl) and isinstance(d.init, c_ast.InitList)]
    arrays = [d for d in arrays if not isinstance(d.type.type, c_ast.PtrDecl)]
    storage = {d.name: ([fold(x) for x in d.init.exprs], TYPES[type_of(d)][0]) for d in arrays}
    found = {name: (name, 0, len(rows)) for name, (rows, _) in storage.items()}
    return storage, found | {name: view for name, view in header(case).items() if view[0] in storage}


def starting(found, places):
    """The views of ``found`` that start at the anchors ``places``: the storage itself for its
    own name or where none does."""
    at = {}
    for name, (base, start, _) in found.items():
        at.setdefault((base, start, name == base), set()).add(name)
    return set().union(*(at.get(p, {p[0]}) for p in places))


def units(found, read, wrote):
    """``({view: (unit, offset)}, {unit: (storage, offset, length, stored)})``: the views in use
    that share bytes joined into one unit, named as its first view."""
    where, made = {}, {}
    last = None
    for name in sorted(read & set(found), key=lambda n: (*found[n][:2], n.startswith(found[n][0]), -found[n][2])):
        base, at, length = found[name]
        if last is None or made[last][0] != base or at >= made[last][1] + made[last][2]:
            last, made[name] = name, (base, at, length, False)
        base, start, size, stored = made[last]
        made[last] = (base, start, max(size, at + length - start), stored or name in wrote)
        where[name] = (last, at - start)
    return where, made


class Lift:  # pylint: disable=too-many-instance-attributes
    """The machine of the lift in directory ``case``: ``text`` and the ``data`` it is bound to."""

    def __init__(self, case):
        self.unit = load(case)
        self.storage, self.found = views(self.unit, case)
        self.fields, self.params, self.cells, self.tables, self.rules = {}, {}, {IO: "[65536] @ v"}, {}, {}
        self.data, self.fn, self.fresh, self.consts, self.pointers, self.lane = {}, "", count(), {}, {}, {}
        self.kept, self.locals, self.bound, self.counted, self.turned = {}, {}, {}, {}, {}
        self.sizes = {name: (len(rows), bits // 8) for name, (rows, bits) in self.storage.items()}
        decls = [n for n in (*load(case, "lift.h").ast.ext, *self.unit.ast.ext) if isinstance(n, c_ast.Decl)]
        for node in decls:
            if node.name not in self.storage and not isinstance(node.type, c_ast.FuncDecl):
                self.declare(node)
        self.where, self.made = self._memory()
        self._define(self.unit.functions)
        self.inline()

    def _memory(self):
        """Declare the tables and cells of the memory in use; where each view is, and the units."""
        tree, storage = self.unit.ast, self.storage
        rows = (anchors(n.name, storage) for n in c.walk(tree) if isinstance(n, c_ast.StructRef))
        rest = {f"{base}_{at}": (base, at, len(storage[base][0]) - at) for base, at, _ in set().union(*rows)}
        self.found |= rest
        read = starting(self.found, anchors(tree, storage)) | set().union(*self.pointers.values())
        where, made = units(self.found, read, starting(self.found, stores(tree, storage)))
        for name, (base, at, length, kept) in made.items():
            numbers, bits = storage[base]
            self.data[name] = numbers[at : at + length]
            (self.cells if kept else self.tables)[name] = f"[{length}]:{bits}" if kept else ""
        return where, made

    def _define(self, defs):
        """Add the rules of the functions ``defs`` and of the two entries."""
        for node in defs:
            args, name = node.decl.type.args, node.decl.name
            self.params[name] = [p for p in (args.params if args else ()) if p.name]
            self.kept[name] = [p.name for p in self.params[name] if p.name not in c.writes(node.body)]
            self.lane[name] = self.kept[name][0] if self.kept[name] and name not in ENTRIES.values() else None
            decls = [n for n in c.walk(node.body) if isinstance(n, c_ast.Decl)]
            self.locals[name] = {d.name: TYPES[type_of(d)][0] for d in (*self.params[name], *decls)}
            turns = counted(node, fold, self.locals[name])
            self.counted |= turns
            self.turned[name] = {got[0] for got in turns.values() if got}
            self.lane[name] = None if self.turned[name] else self.lane[name]
        self._bind(defs)
        for node in defs:
            self.fn = node.decl.name
            for param in self.params[self.fn]:
                if param.name != self.lane[self.fn] and (self.fn, param.name) not in self.bound:
                    self.cell(param)
            if type_of(node.decl.type) != "void":
                self.cells[f"{self.fn}_ret"] = f":{TYPES[type_of(node.decl.type)][0]}"
            self.rule(self.fn, None, self.seq(self.st(node.body), [], (None, None)))
        for trigger, entry in ENTRIES.items():
            zero = [f"{entry}_{p.name} = 0" for p in self.params[entry]]
            self.rule(trigger, None, [*zero, f"!{entry}"])

    def _bind(self, defs):
        """Take each parameter that a function called at one place never stores to as what is
        passed there, where that is a number or a variable that fits it."""
        sites = {}
        for node in defs:
            for call in c.calls(node.body):
                sites.setdefault(c.callee(call), []).append((node.decl.name, c.arguments(call)))
        for name, ((caller, args), *more) in sites.items():
            for param, arg in zip(self.params.get(name, ()), () if more else args):
                bits = self.locals[name][param.name]
                fits = (
                    fold(arg) < 1 << bits
                    if isinstance(arg, c_ast.Constant)
                    else isinstance(arg, c_ast.ID) and self.locals[caller].get(arg.name, bits + 1) <= bits
                )
                if fits and param.name in self.kept[name] and param.name != self.lane[name]:
                    self.bound[name, param.name] = (caller, arg, args[: bool(self.lane[name])])
        while True:
            moved = [
                key
                for key, (caller, arg, lane) in self.bound.items()
                if isinstance(arg, c_ast.ID) and self.var(caller, arg.name) == LANE
                if self.turned[key[0]]
                or lane
                and not (isinstance(lane[0], c_ast.ID) and self.var(caller, lane[0].name) == LANE)
            ]
            if not moved:
                return
            for key in moved:
                del self.bound[key]

    def var(self, fn, name):
        """The text of variable ``name`` in function ``fn``."""
        if name == self.lane.get(fn) or name in self.turned.get(fn, ()):
            return LANE
        if (fn, name) in self.bound:
            caller, arg, _ = self.bound[fn, name]
            return str(fold(arg)) if isinstance(arg, c_ast.Constant) else self.var(caller, arg.name)
        return f"{fn}_{name}" if name in self.locals.get(fn, ()) else self.consts.get(name, name)

    def declare(self, node):
        """Take a declaration of the file: a row's fields, named constants, a table of pointers
        as a table of their offsets, or a variable."""
        if isinstance(node.type, c_ast.Struct):
            at = np.cumsum([0] + [TYPES[type_of(d)][0] // 8 for d in node.type.decls]).tolist()
            self.fields[node.type.name] = dict(zip((d.name for d in node.type.decls), at))
        elif isinstance(node.type, c_ast.Enum):
            self.consts.update((e.name, str(fold(e.value))) for e in node.type.values.enumerators)
        elif isinstance(node.type, c_ast.ArrayDecl):
            places = [place(x) for x in node.init.exprs]
            self.tables[node.name] = " = " + " ".join(str(at) for _, at in places)
            self.pointers[node.name] = [base for base, _ in places]
        else:
            self.cells[node.name] = f":{TYPES[type_of(node)][0]}"
            self.data[node.name] = [fold(node.init) if node.init else 0]

    def cell(self, decl):
        """The cell of a local variable or parameter, declared."""
        name = f"{self.fn}_{decl.name}"
        self.cells[name] = f":{TYPES[type_of(decl)][0]}"
        return name

    def temp(self):
        """A new cell for a value in passing."""
        name = f"t{next(self.fresh)}"
        self.cells[name] = f":{WIDE}"
        return name

    def rule(self, trigger, cond, effects):
        """Add a rule."""
        self.rules.setdefault(trigger, []).append((cond, effects))

    def new(self, kind):
        """A new trigger's name."""
        return f"{self.fn}_{kind}{next(self.fresh)}"

    def pointer(self, node, pre):
        """``(unit, index)`` of a C expression that points into memory."""
        if fixed(node, self.storage):
            unit = self.where[min(starting(self.found, anchors(node, self.storage)) & set(self.where))][0]
            return unit, str(place(node)[1] - self.made[unit][1])
        if isinstance(node, c_ast.Cast):
            return self.pointer(node.expr, pre)
        sides = (node.left, node.right) if anchors(node.left, self.storage) else (node.right, node.left)
        (unit, at), by = self.pointer(sides[0], pre), self.ex(sides[1], pre)
        return unit, plus(at, by) if node.op == "+" else f"({at} - {by})"

    def ref(self, node, pre):
        """The reference an indexed or row access is."""
        if isinstance(node, c_ast.StructRef):
            unit, at = self.pointer(node.name.expr, pre)
            return f"{unit}[{plus(at, str(self.fields[node.name.to_type.type.type.type.name][node.field.name]))}]"
        if isinstance(node.name, c_ast.ArrayRef) and getattr(node.name.name, "name", None) in self.pointers:
            return self.through(node, pre)
        unit, at = self.pointer(node.name, pre)
        return f"{unit}[{plus(at, self.ex(node.subscript, pre))}]"

    def through(self, node, pre):
        """The value read through a table of pointers: a cell it is chosen into by the row."""
        name, out = node.name.name.name, self.temp()
        row, at = self.ex(node.name.subscript, pre), self.ex(node.subscript, pre)
        cases = []
        for i, view in enumerate(self.pointers[name]):
            unit = self.where[view][0]
            cases.append((i, [("set", out, f"{unit}[(({name}[{i}] - {self.made[unit][1]}) + {at})]"), ("break",)]))
        pre.append(("switch", row, cases))
        return out

    def place(self, node, pre):
        """The reference a C lvalue is."""
        return self.var(self.fn, node.name) if isinstance(node, c_ast.ID) else self.ref(node, pre)

    def call(self, node, pre):
        """Raise the function a call names, its arguments stored first."""
        name = node.name.name
        values = [self.ex(a, pre) for a in (node.args.exprs if node.args else ())]
        if name == "io_write":
            pre.append(("set", f"{IO}[{values[0]}]", values[1]))
        elif name == "io_read":
            return f"{IO}[{values[0]}]"
        else:
            given = dict(zip((p.name for p in self.params.get(name, ())), values))
            lane = given.pop(self.lane.get(name), LANE)
            pre += [("set", f"{name}_{p}", v) for p, v in given.items() if (name, p) not in self.bound]
            bits = next((TYPES[type_of(p)][0] for p in self.params.get(name, ()) if p.name == self.lane.get(name)), 8)
            small = lane.isdecimal() or int(self.cells.get(lane, ":64")[1:]) <= bits
            pre.append(
                ("call", name if lane == LANE else f"{name}[{lane if small else f'({lane} & {(1 << bits) - 1})'}]")
            )
        return f"{name}_ret"

    def either(self, node, pre):
        """The value of a choice or of a test that stops at its first settled side."""
        out = self.temp()
        if isinstance(node, c_ast.TernaryOp):
            sides = [[], []]
            values = [self.ex(n, side) for n, side in zip((node.iftrue, node.iffalse), sides)]
            sides = [side + [("set", out, value)] for side, value in zip(sides, values)]
            pre.append(("if", self.ex(node.cond, pre), *sides))
            return out
        first, rest = self.ex(node.left, pre), []
        second = self.ex(node.right, rest)
        if not rest and "[" not in second:
            return f"(({first} != 0) {node.op[0]} ({second} != 0))"
        rest.append(("set", out, f"({second} != 0)"))
        pre.append(("set", out, str(int(node.op == "||"))))
        pre.append(("if", first, *((rest, []) if node.op == "&&" else ([], rest))))
        return out

    def ex(self, node, pre):  # pylint: disable=too-many-return-statements
        """The expression a C expression is, what must be done before it added to ``pre``."""
        if isinstance(node, c_ast.Constant):
            return str(fold(node))
        if isinstance(node, (c_ast.ID, c_ast.ArrayRef, c_ast.StructRef)):
            return self.place(node, pre)
        if isinstance(node, c_ast.ExprList):
            return [self.ex(n, pre) for n in node.exprs][-1]
        if isinstance(node, c_ast.Cast):
            value, (bits, signed) = self.ex(node.expr, pre), TYPES.get(type_of(node.to_type), (0, False))
            value = f"({value} & {(1 << bits) - 1})" if bits else value
            return f"(({value} ^ {1 << bits - 1}) - {1 << bits - 1})" if signed else value
        if isinstance(node, c_ast.Assignment):
            return self.assign(node, pre)
        if isinstance(node, c_ast.FuncCall):
            out, value = self.temp(), self.call(node, pre)
            pre.append(("set", out, value))
            return out
        if isinstance(node, c_ast.TernaryOp) or node.op in ("&&", "||"):
            return self.either(node, pre)
        if isinstance(node, c_ast.BinaryOp):
            left, right = self.ex(node.left, pre), self.ex(node.right, pre)
            both = left.isdecimal() and right.isdecimal() and node.op in FOLD
            return str(int(FOLD[node.op](int(left), int(right)))) if both else f"({left} {node.op} {right})"
        if node.op == "sizeof":
            whole = isinstance(node.expr, c_ast.ID)
            return str(np.prod(self.sizes[(node.expr if whole else node.expr.expr).name][1 - whole :]))
        if node.op in ("-", "~", "!"):
            return f"({node.op}{self.ex(node.expr, pre)})"
        to = self.place(node.expr, pre)
        out = self.temp() if node.op[0] == "p" else to
        pre += [("set", out, to)] * (out != to) + [("set", to, f"({to} {node.op[-1]} 1)")]
        return out

    def assign(self, node, pre):
        """Store what an assignment does; the reference stored to."""
        to, value = self.place(node.lvalue, pre), self.ex(node.rvalue, pre)
        pre.append(("set", to, value if node.op == "=" else f"({to} {node.op[:-1]} {value})"))
        return to

    def test(self, node, body, step=()):
        """A loop of ``body`` while a C condition holds, tested first, ``step`` after each turn."""
        pre = []
        if node is not None:
            pre.append(("if", self.ex(node, pre), [], [("break",)]))
        return pre, body, list(step)

    def st(self, node):  # pylint: disable=too-many-return-statements,too-many-branches
        """The steps a C statement is: stores, calls, and its control left as nested steps."""
        pre = []
        if node is None or isinstance(node, c_ast.EmptyStatement):
            return pre
        if isinstance(node, c_ast.AttributedStatement):
            return self.st(node.stmt)
        if isinstance(node, (c_ast.Compound, c_ast.DeclList)):
            inner = (node.block_items if isinstance(node, c_ast.Compound) else node.decls) or ()
            return [s for n in inner if self.counted.get(id(n), n) is not None for s in self.st(n)]
        if isinstance(node, c_ast.Decl) and node.name in self.turned[self.fn]:
            return pre
        if isinstance(node, c_ast.Decl):
            to = self.cell(node)
            return pre + [("set", to, self.ex(node.init, pre))] if node.init else pre
        if isinstance(node, c_ast.FuncCall):
            self.call(node, pre)
            return pre
        if isinstance(node, c_ast.UnaryOp) and node.op[0] == "p":
            node = c_ast.UnaryOp(node.op[1:], node.expr)
        if isinstance(node, c_ast.If):
            return pre + [("if", self.ex(node.cond, pre), self.st(node.iftrue), self.st(node.iffalse))]
        if isinstance(node, c_ast.While):
            head, body, step = self.test(node.cond, self.st(node.stmt))
            return [("loop", head + body, step)]
        if isinstance(node, c_ast.DoWhile):
            head, body, _ = self.test(node.cond, self.st(node.stmt))
            return [("loop", body, head)]
        if isinstance(node, c_ast.For) and id(node) in self.counted:
            _, values, body = self.counted[id(node)]
            return [("lanes", values, [s for n in body for s in self.st(n)])]
        if isinstance(node, c_ast.For):
            first = self.st(node.init)
            head, body, step = self.test(node.cond, self.st(node.stmt), self.st(node.next))
            return first + [("loop", head + body, step)]
        if isinstance(node, c_ast.Switch):
            out = self.temp()
            pre.append(("set", out, self.ex(node.cond, pre)))
            cases = [
                (getattr(c, "expr", None), [s for n in c.stmts or () for s in self.st(n)])
                for c in node.stmt.block_items
            ]
            return pre + [("switch", out, [(e if e is None else fold(e), body) for e, body in cases])]
        if isinstance(node, c_ast.Return):
            value = [("set", f"{self.fn}_ret", self.ex(node.expr, pre))] if node.expr else []
            return pre + value + [("return",)]
        if isinstance(node, c_ast.Label):
            return [("label", f"{self.fn}_{node.name}")] + self.st(node.stmt)
        if isinstance(node, c_ast.Goto):
            return [("goto", f"{self.fn}_{node.name}")]
        if isinstance(node, (c_ast.Break, c_ast.Continue)):
            return [(type(node).__name__.lower(),)]
        self.ex(node, pre)
        return pre

    def seq(self, steps, then, loop):
        """The effects of ``steps`` and of ``then`` after them, the rules their control needs
        added; ``loop`` the effects a break and a continue are."""
        for kind, *step in reversed(steps):
            if kind == "set":
                then = [f"{step[0]} = {step[1]}"] + then
            elif kind == "call":
                then = [f"!{step[0]}"] + then
            elif kind == "label":
                self.rule(step[0], None, then)
                then = [f"!{step[0]}"]
            elif kind in ("break", "continue", "return", "goto"):
                then = {"break": loop[0], "continue": loop[1], "return": []}.get(kind, [f"!{(step or [0])[0]}"])
            elif kind == "lanes":
                name = self.new("lane")
                self.rule(name, None, self.seq(step[1], [], (None, [])))
                then = [f"!{name}[{value}]" for value in step[0]] + then
            elif closed([(kind, *step)]):
                name = self.new(kind)
                self.control(name, kind, step, [], loop)
                then = [f"!{name}"] + then
            else:
                name = self.new(kind)
                if len(then) > 1:
                    self.rule(f"{name}_then", None, then)
                    then = [f"!{name}_then"]
                self.control(name, kind, step, then, loop)
                then = [f"!{name}"]
        return then

    def control(self, name, kind, step, then, loop):  # pylint: disable=too-many-arguments,too-many-positional-arguments
        """Add the rules of a choice, a loop or a switch named ``name``, ``then`` after it."""
        if kind == "if":
            self.rule(name, step[0], self.seq(step[1], then, loop))
            self.rule(name, None, self.seq(step[2], then, loop))
            self.rules[name] = self.rules[name][: 1 + bool(self.rules[name][1][1])]
        elif kind == "loop":
            again = [f"!{name}_step"] if step[1] else [f"!{name}"]
            self.rule(name, None, self.seq(step[0], again, (then, again)))
            if step[1]:
                self.rule(again[0][1:], None, self.seq(step[1], [f"!{name}"], (then, again)))
        else:
            names = [f"{name}_{i}" for i, _ in enumerate(step[1])]
            for case, (_, body), nxt in zip(names, step[1], [[f"!{n}"] for n in names[1:]] + [then]):
                self.rule(case, None, self.seq(body, nxt, (then, loop[1])))
            for case, (value, _) in sorted(zip(names, step[1]), key=lambda c: c[1][0] is None):
                self.rule(name, None if value is None else f"{step[0]} == {value}", [f"!{case}"])
            self.rule(name, None, then)

    def inline(self):
        """Put each rule that is its trigger's only one, raised at one place, at that place, and
        drop the rules nothing raises."""
        while True:
            sites = {}
            for trigger, rules in self.rules.items():
                for _, effects in rules:
                    for effect in effects:
                        sites.setdefault(effect[1:].split("[")[0], []).append((trigger, effects, effect))
            for name in [t for t in self.rules if t not in sites and t not in ENTRIES]:
                del self.rules[name]
            once = (
                (t, sites[t][0][1])
                for t, rules in self.rules.items()
                if len(rules) == 1 and rules[0][0] is None and len(sites.get(t, ())) == 1
                if sites[t][0][0] != t and sites[t][0][2] == f"!{t}"
            )
            name, at = next(once, (None, None))
            if name is None:
                return
            i = at.index(f"!{name}")
            at[i : i + 1] = self.rules.pop(name)[0][1]

    @property
    def text(self):
        """The machine as text."""
        lines = [f"table {name}{rows}" for name, rows in self.tables.items()]
        lines += [f"cell {name}{shape}" for name, shape in self.cells.items()]
        lines += [
            f"on {name}{f' if {cond}' if cond else ''}: {'; '.join(effects)}"
            for name, rules in self.rules.items()
            for cond, effects in rules
        ]
        return "\n".join(lines) + "\n"


def reference(case, frames):
    """The device writes of the compiled C of the lift in ``case``: rows of frame, address and
    value, frame 0 its start."""
    harness = Path(find_spec("deity_informant").submodule_search_locations[0]) / "cgen" / "harness.c"
    rows = []
    with tempfile.TemporaryDirectory() as build:
        made = str(Path(build) / "lift.so")
        flags = ["-std=c99", "-O2", "-shared", "-fPIC", "-DCGEN_OOB_EXACT", "-DCGEN_HOST", f"-I{INCLUDE}"]
        subprocess.run(["gcc", *flags, "-o", made, str(Path(case) / "lift.c"), str(harness)], check=True)
        lib = ctypes.CDLL(made)
        lib.call0.argtypes = [ctypes.c_void_p]
        lib.call.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
        logn = ctypes.c_uint32.in_dll(lib, "logn")
        logs = [
            (kind * (1 << 20)).in_dll(lib, name)
            for kind, name in ((ctypes.c_uint16, "loga"), (ctypes.c_uint8, "logv"), (ctypes.c_uint8, "logw"))
        ]
        for frame in tqdm(range(frames + 1), desc="reference", disable=None):
            logn.value = 0
            if frame:
                lib.call0(ctypes.cast(lib.tune_play, ctypes.c_void_p))
            else:
                lib.call(ctypes.cast(lib.tune_init, ctypes.c_void_p), 0)
            address, value, wrote = (np.ctypeslib.as_array(log)[: logn.value].astype(np.int64) for log in logs)
            rows.append(np.column_stack([np.full(len(wrote), frame), address, value])[wrote == 1])
    return np.concatenate(rows).reshape(-1, 3)


def main(argv=None):
    """Write the machine of a lift and, asked to, hold its writes to the C's."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path, help="the lift: lift.c and lift.h")
    parser.add_argument("-o", "--out", type=Path, required=True, help="the machine's text; its data beside it")
    parser.add_argument("--check", type=int, default=0, help="frames to hold to the compiled C")
    args = parser.parse_args(argv)
    lift = Lift(args.case)
    text = shrink(lift.text)
    args.out.write_text(text)
    args.out.with_suffix(".json").write_text(json.dumps(lift.data))
    if args.check:
        got, want = Machine(text, lift.data).run(args.check), reference(args.case, args.check)
        same = len(got) == len(want) and (got == want).all()
        differs = next(
            (i for i, (g, w) in enumerate(zip(got.tolist(), want.tolist())) if g != w), min(len(got), len(want))
        )
        print(
            f"{len(want)} writes, "
            + (
                "the same"
                if same
                else f"differ at {differs}: {got[differs:differs+1].tolist()} for {want[differs:differs+1].tolist()}"
            )
        )
        return int(not same)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
