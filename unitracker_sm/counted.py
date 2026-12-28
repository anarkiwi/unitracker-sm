"""The loops of a C function that only count: each turn the same body for the next number."""

from pycparser import c_ast
from wayward_eagle import c

LOOPS = (c_ast.For, c_ast.While, c_ast.DoWhile)
#: The most turns a counter of a byte takes without coming round.
TURNS = 256


def leaves(node, held=frozenset()):
    """Whether control may leave a tree other than at its end: a return, or a break or
    continue no loop or switch of the tree itself is ``held`` to take."""
    if isinstance(node, (c_ast.Break, c_ast.Continue)):
        return type(node) not in held
    if isinstance(node, LOOPS):
        held = held | {c_ast.Break, c_ast.Continue}
    if isinstance(node, c_ast.Switch):
        held = held | {c_ast.Break}
    return isinstance(node, c_ast.Return) or any(leaves(kid, held) for kid in c.kids(node))


def stepped(node, name, value, fold):
    """The value of variable ``name`` after the step ``node`` from ``value``."""
    if isinstance(node, c_ast.UnaryOp):
        return value + {"+": 1, "-": -1}[node.op.strip("p")[0]]
    return fold(
        c_ast.BinaryOp(node.op[:-1], node.lvalue, node.rvalue) if node.op != "=" else node.rvalue, {name: value}
    )


def counter(node):
    """The variable a statement steps or sets, if it is one of a variable."""
    to = node.lvalue if isinstance(node, c_ast.Assignment) else getattr(node, "expr", None)
    counts = isinstance(node, c_ast.Assignment) or getattr(node, "op", "").strip("p") in ("++", "--")
    return to.name if counts and isinstance(to, c_ast.ID) else None


def turns(loop, before, fold, bits):
    """``(variable, values, body, statement dropped)`` of a loop that counts, the statement
    ``before`` it its start where it has none of its own; None of one that does not."""
    body = (loop.stmt.block_items or []) if isinstance(loop.stmt, c_ast.Compound) else [loop.stmt]
    first, test, step, last, dropped = loop.init, loop.cond, loop.next, False, None
    if first is None and test is None and step is None and len(body) > 1 and isinstance(body[-2], c_ast.If):
        (*body, exit_, step), first, last, dropped = body, before, True, before
        leaving = exit_.iftrue.block_items if isinstance(exit_.iftrue, c_ast.Compound) else [exit_.iftrue]
        if exit_.iffalse is not None or [type(n) for n in leaving or ()] != [c_ast.Break]:
            return None
        test = exit_.cond
    first = first.decls[0] if isinstance(first, c_ast.DeclList) and len(first.decls) == 1 else first
    name = first.name if isinstance(first, c_ast.Decl) else counter(first) if first is not None else None
    if name is None or test is None or counter(step) != name or getattr(first, "op", "=") != "=":
        return None
    values, value = [], fold(first.init if isinstance(first, c_ast.Decl) else first.rvalue)
    while len(values) <= TURNS and (last or fold(test, {name: value})):
        values.append(value)
        if last and fold(test, {name: value}):
            break
        value = stepped(step, name, value, fold) & ((1 << bits[name]) - 1)
    return (name, values, body, dropped) if len(values) <= TURNS else None


def counted(function, fold, bits):
    """``{id(loop): (variable, values, body)}`` of the outermost loops of a C function that
    count a variable nothing else stores to or reads, control leaving their bodies only at the
    end and by no jump from or to outside; and ``{id(statement): None}`` of the statements
    before them those loops take their start from."""
    found = {}
    for block in (n for n in c.walk(function.body) if isinstance(n, c_ast.Compound)):
        items = block.block_items or []
        for before, loop in zip([None, *items], items):
            try:
                got = isinstance(loop, c_ast.For) and turns(loop, before, fold, bits)
            except (KeyError, AttributeError, TypeError):
                got = None
            if got and not any(
                leaves(n, frozenset({c_ast.Continue}) if got[3] is None else frozenset()) for n in got[2]
            ):
                found[id(loop)] = (loop, *got)
    everywhere = [n for n in c.walk(function.body) if isinstance(n, (c_ast.ID, c_ast.Goto, c_ast.Label))]
    turned = {n: [got for got in found.values() if got[1] == n] for n in {got[1] for got in found.values()}}
    turned = {n: loops for n, loops in turned.items() if alone(n, loops, everywhere)}
    within = {id(n) for loops in turned.values() for *_, body, _ in loops for part in body for n in c.walk(part)}
    kept = {}
    for name, loops in turned.items():
        if not any(id(loop) in within for loop, *_ in loops):
            kept.update((id(loop), (name, values, body)) for loop, _, values, body, _ in loops)
            kept.update((id(dropped), None) for *_, dropped in loops if dropped is not None)
    return kept


def alone(name, loops, everywhere):
    """Whether the ``loops`` that count variable ``name`` are all that touches it, and no jump
    joins their bodies to the rest, of whose names, jumps and labels ``everywhere`` is all."""
    parts = [part for loop, _, _, _, dropped in loops for part in (loop, dropped) if part is not None]
    bodies = [n for _, _, _, body, _ in loops for part in body for n in c.walk(part)]
    labels = {n.name for n in bodies if isinstance(n, c_ast.Label)}
    jumps = [n for n in bodies if isinstance(n, c_ast.Goto)]
    into = sum(isinstance(n, c_ast.Goto) and n.name in labels for n in everywhere)
    named = [
        sum(isinstance(n, c_ast.ID) and n.name == name for n in nodes) for nodes in (everywhere, *map(c.walk, parts))
    ]
    stores = any(name in c.writes(part) for _, _, _, body, _ in loops for part in body)
    return all(n.name in labels for n in jumps) and len(jumps) == into and not stores and named[0] == sum(named[1:])
