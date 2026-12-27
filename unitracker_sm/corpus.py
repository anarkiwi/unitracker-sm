"""Which lifted players of an archive are the most complex machines, a player a family."""

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sqlite3

import lizard
import numpy as np
from tqdm import tqdm

#: What a lift is measured by, each a count of one component a machine of it must hold.
AXES = ("cells", "streams", "tables", "rules", "patches")
#: The registers of a sound chip, which are no state of the player.
IO = range(0xD000, 0xE000)
#: The files of a case the measures are read from.
MEMORY, SOURCE = "lift.memory.json", "lift.c"


def measure(memory, source):
    """The measures of a lift, by ``AXES``, from its memory evidence and its C.

    A cell is a set of addresses one site reaches (a byte, or one a lane) that the player both
    stores and loads; a stream what one set of pointer targets reads; a table a pair of byte
    tables read as words; a rule a decision of the C; a patch a byte of code the player stores."""
    reach = defaultdict(set)
    for site in memory["sites"]:
        reach[frozenset(site["addresses"])].add(site["store"])
    cells = sum(len(ways) == 2 and not any(a in IO for a in at) for at, ways in reach.items())
    streams = len({frozenset(p["targets"]) for p in memory["pointers"]})
    functions = lizard.analyze_file.analyze_source_code(SOURCE, source).function_list
    rules = sum(f.cyclomatic_complexity - 1 for f in functions)
    return cells, streams, len(memory["splits"]), rules, len(memory["patches"])


def measure_case(case):
    """The measures of the case in directory ``case``."""
    case = Path(case)
    return measure(json.loads((case / MEMORY).read_text()), (case / SOURCE).read_text())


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


def cases(results):
    """``(directory, family, path, interrupt)`` of each lift whose replay wrote what the
    original did, from the archive's table of ``results``."""
    with sqlite3.connect(f"file:{results}?mode=ro", uri=True) as rows:
        for key, payload in rows.execute("select id, payload from results order by id"):
            row = json.loads(payload)
            if (row.get("replay") or {}).get("outcome") == "ok":
                yield key, row["row"]["family"], row["row"]["path"], row["row"]["interrupt"]


def select(found, measures):
    """The players no other is more complex than, of ``found`` cases and their ``measures``.

    A family is stood for by its lift of the highest mean rank over the axes, among all lifts."""
    measures = np.asarray(measures)
    order = measures.argsort(0).argsort(0).mean(1)
    best = {}
    for i, (_, family, _, _) in enumerate(found):
        if family not in best or order[i] > order[best[family]]:
            best[family] = i
    chosen = np.fromiter(best.values(), dtype=np.int64)
    front = fronts(measures[chosen])
    return [
        dict(zip(("case", "family", "path", "interrupt"), found[i]), front=int(f))
        | dict(zip(AXES, map(int, measures[i])))
        for f, i in sorted(zip(front.tolist(), chosen.tolist()))
    ]


def main(argv=None):
    """Measure an archive's lifts and write the players by front."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="the directory the archive's keys are under")
    parser.add_argument("results", type=Path, help="the archive's results.sqlite")
    parser.add_argument("-o", "--out", type=Path, required=True)
    parser.add_argument("-j", "--jobs", type=int, default=None)
    parser.add_argument("--fronts", type=int, default=1, help="how many fronts to keep")
    args = parser.parse_args(argv)
    listed = list(cases(args.results))
    found = [row for row in listed if (args.root / row[0] / MEMORY).exists()]
    with ProcessPoolExecutor(args.jobs) as pool:
        work = pool.map(measure_case, (args.root / key for key, *_ in found), chunksize=16)
        measures = list(tqdm(work, total=len(found), desc="lifts"))
    rows = [dict(r, case=Path(r["case"]).name) for r in select(found, measures) if r["front"] < args.fronts]
    report = {"measured": len(found), "unmeasured": len(listed) - len(found), "players": rows}
    args.out.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
