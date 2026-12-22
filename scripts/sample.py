#!/usr/bin/env python3
"""Tar ett fast sample av digitala årsredovisningar ur Siffras lager till data/samples/ (utanför git).

    python3 scripts/sample.py [--count 300] [--seed 3]
    python3 scripts/sample.py --count 20000 --seed 23 --name sample3 --not-in sample,sample2 --no-copy

Filerna är Bolagsverkets offentliga handlingar. Urvalet är samma varje gång för samma frö, så att
mätningar går att göra om. Skriver bara antal, aldrig innehåll.
"""
import argparse
import os
import random
import shutil
from pathlib import Path

from archive import lagret

ROT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--count", type=int, default=300)
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--name", default="sample", help="urvalets namn: listan skrivs till expected/<namn>.txt")
    ap.add_argument("--not-in", default="", help="ta inga paket som står i de här urvalen (komma emellan)")
    ap.add_argument("--no-copy", action="store_true", help="kopiera inte paketen: de läses direkt ur lagret")
    a = ap.parse_args()
    dok_dir = lagret()
    namn = sorted(e.name for e in os.scandir(dok_dir) if e.name.endswith(".zip"))
    tagna: set[str] = set()
    for annat in filter(None, a.not_in.split(",")):
        tagna.update((ROT / "expected" / f"{annat}.txt").read_text(encoding="utf-8").split())
    namn = [n for n in namn if n not in tagna]
    random.seed(a.seed)
    val = random.sample(namn, min(a.count, len(namn)))
    mal = ROT / "data" / "samples"
    for n in [] if a.no_copy else val:
        mal.mkdir(parents=True, exist_ok=True)
        if not (mal / n).exists():
            shutil.copyfile(dok_dir / n, mal / n)
    (ROT / "expected" / f"{a.name}.txt").write_text("\n".join(sorted(val)) + "\n", encoding="utf-8")
    print(f"{len(namn)} i lagret, {len(val)} i urvalet (frö {a.seed})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
