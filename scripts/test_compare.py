#!/usr/bin/env python3
"""Prov av jämförelsen: den ska bli röd för ett faktum som saknas, ett som ändrats, ett som tillkommit och en fil som saknas.

    python3 scripts/test_compare.py

Bygger ett litet facit i en tillfällig mapp, så provet behöver varken Arelle eller urvalet.
"""
import json
import sys
import tempfile
from pathlib import Path

import compare

A = {"namn": "{n}Nettoomsattning", "tal": "2164000", "decimaler": "-3", "period": {"slag": "tidsrymd"}}
B = {"namn": "{n}Firma", "varde": "Exempel AB", "period": {"slag": "tidpunkt"}}


def _skriv(mapp: Path, fakta: list[dict[str, object]]) -> None:
    mapp.mkdir(parents=True, exist_ok=True)
    (mapp / "a.json").write_text(json.dumps({"paket": "a.zip", "dokument": [{"dokument": "a.xhtml", "fakta": fakta}]}))


def main() -> int:
    fall = [
        ("samma fakta i annan ordning är lika", [B, A, A], (1, 0, 0)),
        ("ett faktum saknas", [A, B], (0, 1, 0)),
        ("ett tal är ändrat", [A, {**A, "tal": "2164001"}, B], (0, 1, 1)),
        ("noggrannheten är ändrad", [A, {**A, "decimaler": "0"}, B], (0, 1, 1)),
        ("ett faktum har tillkommit", [A, A, B, B], (0, 0, 1)),
    ]
    fel = 0
    with tempfile.TemporaryDirectory() as t:
        rot = Path(t)
        _skriv(rot / "facit", [A, A, B])
        for i, (namn, fakta, vantat) in enumerate(fall):
            _skriv(rot / f"l{i}", fakta)
            lika, saknas, nya, _ = compare.jamfor(rot / f"l{i}", rot / "facit", ["a.zip"])
            ok = (lika, saknas, nya) == vantat
            fel += not ok
            print(("ok  " if ok else "FEL ") + namn + ("" if ok else f": fick {(lika, saknas, nya)}, väntade {vantat}"))
        lika, saknas, nya, _ = compare.jamfor(rot / "finns-inte", rot / "facit", ["a.zip"])
        ok = (lika, saknas, nya) == (0, 3, 0)
        fel += not ok
        print(("ok  " if ok else "FEL ") + "läsarens fil saknas: allt räknas som saknat")
    print(f"{len(fall) + 1 - fel} av {len(fall) + 1}")
    return 1 if fel else 0


if __name__ == "__main__":
    sys.exit(main())
