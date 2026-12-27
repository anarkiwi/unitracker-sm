"""Which lifted players of a run are the most complex machines, a player a family."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sqlite3

import lizard
import numpy as np
from tqdm import tqdm

#: The roles deity-informant gives a state byte, by the measure that counts them.
ROLES = {
    "cursors": ("cursor",),
    "counters": ("counter",),
    "movers": ("accumulator", "sweep"),
    "held": ("flag", "latch"),
}
#: What a lift is measured by, each a count of one thing a machine of it must hold.
AXES = (*ROLES, "streams", "rules", "patches")
#: The files of a case the measures are read from.
INFO, MEMORY, SOURCE = "info.json", "lift.memory.json", "lift.c"


def rules(source):
    """The decisions of C ``source``: lizard's cyclomatic complexity less one a function."""
    functions = lizard.analyze_file.analyze_source_code(SOURCE, source).function_list
    return sum(f.cyclomatic_complexity - 1 for f in functions)


def measure(moves, memory, source):
    """The measures of a lift, by ``AXES``, from its state moves, memory evidence and C.

    State is counted by role, a voice's bytes once (the least address of the widest set one site
    reaches) and a word once (its high byte left out); a stream is what one set of pointer
    targets reads; a patch a byte of code the player stores."""
    lane = {}
    for site in sorted(memory["sites"], key=lambda s: len(s["addresses"])):
        lane.update(dict.fromkeys(site["addresses"], min(site["addresses"])))
    rows = [(int(at), row) for kind in ("cells", "words", "elements") for at, row in moves[kind].items()]
    seen = {(lane.get(at, at), row["role"]) for at, row in rows if "lows" not in row}
    state = [sum(role in roles for _, role in seen) for roles in ROLES.values()]
    streams = len({frozenset(p["targets"]) for p in memory["pointers"]})
    return (*state, streams, rules(source), len(memory["patches"]))


def measure_case(case):
    """The measures of the case in directory ``case``, or why it has none: ``no view`` of its
    state (a lift of an interrupt) or an ``empty view``."""
    case = Path(case)
    moves = json.loads((case / INFO).read_text()).get("state_moves")
    if moves is None or not (case / MEMORY).exists():
        return "no view"
    if not any(moves[kind] for kind in ("cells", "words", "elements")):
        return "empty view"
    return measure(moves, json.loads((case / MEMORY).read_text()), (case / SOURCE).read_text())


def fronts(points):
    """The front of each row of ``points``: 0 where no row is at least it everywhere and more
    somewhere, else one more than the highest front of the rows that are."""
    points = np.asarray(points)
    more = (points[:, None] >= points[None]).all(2) & (points[:, None] > points[None]).any(2)
    front = np.full(len(points), -1)
    while (front < 0).any():
        left = front < 0
        front[left & ~more[left].any(0)] = front.max() + 1
    return front


def cases(results, stack):
    """The cases of ``stack`` whose replay wrote what the original did, from the run's table."""
    with sqlite3.connect(f"file:{results}?mode=ro", uri=True) as table:
        query = "select tune, row from rows where stack = ? and stage = 'replay' order by tune"
        return [case for case, row in table.execute(query, (stack,)) if json.loads(row)["outcome"] == "ok"]


def select(found, measures):
    """The players of ``found`` cases, ``(case, family, path)``, by front of their ``measures``.

    A family is stood for by its lift of the highest mean rank over the axes, among all lifts."""
    measures = np.asarray(measures)
    order = measures.argsort(0).argsort(0).mean(1)
    best = {}
    for i, (_, family, _) in enumerate(found):
        if family not in best or order[i] > order[best[family]]:
            best[family] = i
    chosen = np.fromiter(best.values(), dtype=np.int64)
    front = fronts(measures[chosen])
    return [
        dict(zip(("case", "family", "path"), found[i]), front=int(f)) | dict(zip(AXES, map(int, measures[i])))
        for f, i in sorted(zip(front.tolist(), chosen.tolist()))
    ]


def main(argv=None):
    """Measure a run's lifts and write its players by front."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="the run: results.sqlite and lifts/STACK/CASE")
    parser.add_argument("stack", help="the stack of the run to read")
    parser.add_argument("catalog", type=Path, help="the catalogue naming each case's path and family")
    parser.add_argument("-o", "--out", type=Path, required=True)
    parser.add_argument("-j", "--jobs", type=int, default=None)
    parser.add_argument("--fronts", type=int, default=1, help="how many fronts to keep")
    args = parser.parse_args(argv)
    files = json.loads(args.catalog.read_text())["files"]
    found = [
        (case, files[case]["family"], files[case]["path"]) for case in cases(args.run / "results.sqlite", args.stack)
    ]
    with ProcessPoolExecutor(args.jobs) as pool:
        work = pool.map(measure_case, (args.run / "lifts" / args.stack / case for case, *_ in found), chunksize=8)
        measures = list(tqdm(work, total=len(found), desc="lifts"))
    kept = [(row, m) for row, m in zip(found, measures) if isinstance(m, tuple)]
    rows = select(*zip(*kept))
    report = {"stack": args.stack, "measured": len(kept), "families": len(rows)}
    report |= {why: measures.count(why) for why in ("no view", "empty view")}
    report["players"] = [r for r in rows if r["front"] < args.fronts]
    args.out.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
