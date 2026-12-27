"""A machine from the C of a deity-informant lift, and the C's own writes to hold it to."""

import argparse
import ctypes
from itertools import count
import json
import operator
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np
from pycparser import c_ast, c_parser
from tqdm import tqdm

from .model import Machine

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
}
#: The cell every device register is a lane of, the entries of a lift and its two triggers.
IO, ENTRIES = "io", {"init": "tune_init", "frame": "tune_play"}


def preprocess(text, case):
    """C ``text`` with the macros of the lift in directory ``case`` taken."""
    flags = ["-E", "-P", "-nostdinc", "-undef", "-D__attribute__(x)=", "-DCGEN_HOST"]
    dirs = [f"-I{d}" for d in (INCLUDE / "shim", INCLUDE, case)]
    return subprocess.run(["gcc", *flags, *dirs, "-xc", "-"], input=text, capture_output=True, text=True, check=True)


def fold(node):
    """The number a constant C expression is."""
    if isinstance(node, c_ast.Constant):
        return int(node.value.rstrip("uUlL"), 0)
    if isinstance(node, c_ast.Cast):
        return fold(node.expr)
    if isinstance(node, c_ast.UnaryOp):
        return {"-": operator.neg, "~": operator.invert, "+": operator.pos}[node.op](fold(node.expr))
    return FOLD[node.op](fold(node.left), fold(node.right))


def place(node):
    """``(storage, offset)`` of a C expression that points into a storage array."""
    if isinstance(node, c_ast.ID):
        return node.name, 0
    if isinstance(node, c_ast.Cast):
        return place(node.expr)
    try:
        (name, at), by = place(node.left), fold(node.right)
    except (KeyError, AttributeError):
        (name, at), by = place(node.right), fold(node.left)
    return name, FOLD[node.op](at, by)


def type_of(node):
    """The name of the type a declaration, parameter or cast gives."""
    while not isinstance(node, c_ast.IdentifierType):
        node = node.type
    return node.names[-1]


def views(case):
    """What the header of the lift in ``case`` names: ``({storage: bytes}, {view: (storage,
    offset, length)})``."""
    macros = dict(re.findall(r"^#define (\w+)(.*)", _macros(case), re.M))
    named = [
        m[:-4]
        for m, body in macros.items()
        if m.endswith("_ORG") and m[:-4] + "_LEN" in macros and re.fullmatch(r"\s*\w+", body)
    ]
    text = '#include "lift.h"\nCGEN_STORAGE\n'
    text += "".join(f"void *at_{n} = {n}; int len_{n} = {n}_LEN;\n" for n in named)
    decls = {
        d.name: d.init for d in c_parser.CParser().parse(preprocess(text, case).stdout).ext if getattr(d, "init", None)
    }
    storage = {n: [fold(x) for x in i.exprs] for n, i in decls.items() if isinstance(i, c_ast.InitList)}
    found = {}
    for name in named:
        base, at = place(decls["at_" + name])
        if base in storage:
            found[name] = (base, at, fold(decls["len_" + name]))
    return storage, found


def _macros(case):
    """The macro definitions of the header of the lift in ``case``."""
    flags = ["-E", "-dM", "-nostdinc", "-undef", f"-I{INCLUDE / 'shim'}"]
    return subprocess.run(
        ["gcc", *flags, str(Path(case) / "lift.h")], capture_output=True, text=True, check=True
    ).stdout


def parse(case, names):
    """The C of the lift in ``case`` as a tree, its ``names`` of memory left as they are."""
    text = '#include "lift.h"\n' + "".join(f"#undef {n}\n" for n in (*names, "CGEN_STORAGE"))
    text += '#define CGEN_STORAGE\n#include "lift.c"\n'
    return c_parser.CParser().parse(preprocess(text, case).stdout)


class Uses(c_ast.NodeVisitor):
    """The names a tree mentions and those it stores through."""

    def __init__(self):
        self.read, self.stored = set(), set()

    def visit_ID(self, node):  # pylint: disable=invalid-name
        """Take a name."""
        self.read.add(node.name)

    def store(self, node):
        """Take the names of what a store is through, those of an index left out."""
        if isinstance(node, c_ast.ArrayRef):
            self.store(node.name)
        else:
            inner = Uses()
            inner.visit(node)
            self.stored |= inner.read

    def visit_Assignment(self, node):  # pylint: disable=invalid-name
        """Take what an assignment stores through."""
        self.store(node.lvalue)
        self.generic_visit(node)

    def visit_UnaryOp(self, node):  # pylint: disable=invalid-name
        """Take what an increment stores through."""
        if node.op.strip("p") in ("++", "--"):
            self.store(node.expr)
        self.generic_visit(node)


def units(found, uses):
    """``({view: (unit, offset)}, {unit: (storage, offset, length, stored)})``: the views in use
    that share bytes joined into one unit, named as its first view."""
    where, made = {}, {}
    last = None
    for name in sorted(uses.read & set(found), key=lambda n: (found[n][0], found[n][1], -found[n][2])):
        base, at, length = found[name]
        if last is None or made[last][0] != base or at >= made[last][1] + made[last][2]:
            last, made[name] = name, (base, at, length, False)
        base, start, size, stored = made[last]
        made[last] = (base, start, max(size, at + length - start), stored or name in uses.stored)
        where[name] = (last, at - start)
    return where, made


class Lift:  # pylint: disable=too-many-instance-attributes
    """The machine of the lift in directory ``case``: ``text`` and the ``data`` it is bound to."""

    def __init__(self, case):
        storage, found = views(case)
        tree = parse(case, found)
        uses = Uses()
        uses.visit(tree)
        self.fields, self.params, self.cells, self.tables, self.rules = {}, {}, {IO: "[65536] @ v"}, {}, {}
        self.data, self.fn, self.fresh, self.sizes, self.consts, self.pointers = {}, "", count(), {}, {}, {}
        decls = [n for n in tree.ext if isinstance(n, c_ast.Decl) and not isinstance(n.type, c_ast.FuncDecl)]
        for node in decls:
            if isinstance(node.type, c_ast.ArrayDecl) and isinstance(node.type.type, c_ast.PtrDecl):
                self._point(node, storage, found, uses)
        self.where, made = units(found, uses)
        for name, (base, at, length, stored) in made.items():
            self.data[name] = storage[base][at : at + length]
            (self.cells if stored else self.tables)[name] = f"[{length}]" if stored else ""
        for node in decls:
            if node.name not in self.tables:
                self.declare(node, uses)
        self._define([n for n in tree.ext if isinstance(n, c_ast.FuncDef)])
        self.inline()

    def _point(self, node, storage, found, uses):
        """Take a table of pointers: a table of offsets, and the storage of each a view in use."""
        places = [place(x) for x in node.init.exprs]
        places = [(found.get(b, (b, 0))[0], found.get(b, (b, 0))[1] + at) for b, at in places]
        self.tables[node.name] = " = " + " ".join(str(at) for _, at in places)
        self.pointers[node.name] = [b for b, _ in places]
        found.update((b, (b, 0, len(storage[b]))) for b, _ in places)
        uses.read.update(self.pointers[node.name])
        uses.stored.update(self.pointers[node.name] if node.name in uses.stored else ())

    def _define(self, defs):
        """Add the rules of the functions ``defs`` and of the two entries."""
        for node in defs:
            args = node.decl.type.args
            self.params[node.decl.name] = [p for p in (args.params if args else ()) if p.name]
        for node in defs:
            self.fn = node.decl.name
            for param in self.params[self.fn]:
                self.cell(param)
            if type_of(node.decl.type) != "void":
                self.cells[f"{self.fn}_ret"] = f":{TYPES[type_of(node.decl.type)][0]}"
            self.rule(self.fn, None, self.seq(self.st(node.body), [], (None, None)))
        for trigger, entry in ENTRIES.items():
            zero = [f"{entry}_{p.name} = 0" for p in self.params[entry]]
            self.rule(trigger, None, [*zero, f"!{entry}"])

    def declare(self, node, uses):
        """Take a declaration of the file: a row's fields, named constants, or a variable, a
        table where it is constant and else a cell."""
        if isinstance(node.type, c_ast.Struct):
            at = np.cumsum([0] + [TYPES[type_of(d)][0] // 8 for d in node.type.decls]).tolist()
            self.fields[node.type.name] = dict(zip((d.name for d in node.type.decls), at))
            return
        if isinstance(node.type, c_ast.Enum):
            self.consts.update((e.name, str(fold(e.value))) for e in node.type.values.enumerators)
            return
        bits = TYPES[type_of(node)][0]
        rows = node.init.exprs if isinstance(node.init, c_ast.InitList) else [node.init or c_ast.Constant("int", "0")]
        rows = [fold(x) for x in rows]
        self.sizes[node.name] = (len(rows), bits // 8)
        if node.name in uses.stored or not isinstance(node.type, c_ast.ArrayDecl):
            self.cells[node.name] = (f"[{len(rows)}]" if len(rows) > 1 else "") + f":{bits}"
            self.data[node.name] = rows
        else:
            self.tables[node.name] = " = " + " ".join(map(str, rows))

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
        """``(view, index)`` of a C expression that points into a view."""
        if isinstance(node, c_ast.ID):
            return node.name, "0"
        if isinstance(node, c_ast.Cast):
            return self.pointer(node.expr, pre)
        inner = Uses()
        inner.visit(node.left)
        if inner.read & set(self.where):
            (name, at), by = self.pointer(node.left, pre), self.ex(node.right, pre)
        else:
            (name, at), by = self.pointer(node.right, pre), self.ex(node.left, pre)
        return name, f"({at} {node.op} {by})"

    def ref(self, node, pre):
        """The reference an indexed or row access is."""
        if isinstance(node, c_ast.StructRef):
            name, at = self.pointer(node.name.expr, pre)
            at = f"({at} + {self.fields[node.name.to_type.type.type.type.name][node.field.name]})"
        elif isinstance(node.name, c_ast.ArrayRef):
            return self.through(node, pre)
        else:
            name, at = node.name.name, self.ex(node.subscript, pre)
        unit, start = self.where.get(name, (name, 0))
        return f"{unit}[{start} + {at}]" if start else f"{unit}[{at}]"

    def through(self, node, pre):
        """The value read through a table of pointers: a cell it is chosen into by the row."""
        name, out = node.name.name.name, self.temp()
        row, at = self.ex(node.name.subscript, pre), self.ex(node.subscript, pre)
        cases = []
        for i, view in enumerate(self.pointers[name]):
            unit, start = self.where[view]
            cases.append((i, [("set", out, f"{unit}[(({start} + {name}[{i}]) + {at})]"), ("break",)]))
        pre.append(("switch", row, cases))
        return out

    def place(self, node, pre):
        """The reference a C lvalue is."""
        if isinstance(node, c_ast.ID):
            local = f"{self.fn}_{node.name}"
            return local if local in self.cells else self.consts.get(node.name, node.name)
        return self.ref(node, pre)

    def call(self, node, pre):
        """Raise the function a call names, its arguments stored first."""
        name = node.name.name
        values = [self.ex(a, pre) for a in (node.args.exprs if node.args else ())]
        if name == "io_write":
            pre.append(("set", f"{IO}[{values[0]}]", values[1]))
        elif name == "io_read":
            return f"{IO}[{values[0]}]"
        else:
            pre += [("set", f"{name}_{p.name}", v) for p, v in zip(self.params.get(name, ()), values)]
            pre.append(("call", name))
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
        rest.append(("set", out, f"({self.ex(node.right, rest)} != 0)"))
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
            return str(FOLD[node.op](int(left), int(right))) if both else f"({left} {node.op} {right})"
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
        if isinstance(node, (c_ast.Compound, c_ast.DeclList)):
            return [
                s
                for n in (node.block_items if isinstance(node, c_ast.Compound) else node.decls) or ()
                for s in self.st(n)
            ]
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
                        sites.setdefault(effect[1:], []).append((trigger, effects))
            for name in [t for t in self.rules if t not in sites and t not in ENTRIES]:
                del self.rules[name]
            once = (
                (t, sites[t][0][1])
                for t, rules in self.rules.items()
                if len(rules) == 1 and rules[0][0] is None and len(sites.get(t, ())) == 1 and sites[t][0][0] != t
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
    from deity_informant.cgen import harness  # pylint: disable=import-outside-toplevel

    rows = []
    with tempfile.TemporaryDirectory() as build:
        flags = (*(f for f in harness.CFLAGS if not f.startswith("-W")), f"-I{INCLUDE}", "-DCGEN_HOST")
        lib = harness.build(Path(case) / "lift.c", Path(build) / "lift.so", flags)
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
    args.out.write_text(lift.text)
    args.out.with_suffix(".json").write_text(json.dumps(lift.data))
    if args.check:
        got, want = Machine(lift.text, lift.data).run(args.check), reference(args.case, args.check)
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
