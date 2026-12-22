#!/usr/bin/env python3
"""Läser urvalens svenska dokument i mängdläget och räknar dem som läses utan anmärkning.

    python3 scripts/test_set_mode.py [--show 10]

Mängdläget följer Inline XBRL 1.1 och nekar hellre än gissar, så provet visar hur de riktiga rapporterna klarar
specifikationens regler och formatregistren. Varje dokument i sample och sample2 läses för sig (scripts/run.py har
packat upp dem till data/xhtml). Slutkod 0 bara när varje dokument läses utan anmärkning, utom dem som står i
expected/set-exceptions.txt med felkoden och skälet, och ingen krasch.
"""
import argparse
import collections
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import conformance

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"
UNDANTAG = ROT / "expected" / "set-exceptions.txt"


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--show", type=int, default=10, help="hur många oväntade dokument som skrivs ut")
    a = ap.parse_args()
    kanda = {namn: kod for namn, kod, _ in conformance.las_tabell(UNDANTAG)}
    dokument: list[Path] = []
    for sample in ("sample", "sample2"):
        for p in (ROT / "expected" / f"{sample}.txt").read_text(encoding="utf-8").split():
            dokument += sorted((ROT / "data" / "xhtml" / p[:-4]).glob("*.*htm*"))
    if not dokument:
        print("inga dokument i data/xhtml: kör scripts/run.py och scripts/run.py --sample sample2 först", file=sys.stderr)
        return 1
    koder: collections.Counter[str] = collections.Counter()
    ovantade = []
    utan = 0
    with tempfile.TemporaryDirectory() as t:
        ut = Path(t) / "ut.json"
        for d in dokument:
            ut.unlink(missing_ok=True)
            svar = subprocess.run([str(LASARE), "set", str(ut), "prov", str(d)], capture_output=True, timeout=60)
            if svar.returncode == 0:
                fick = ""
                utan += 1
            elif svar.returncode == 1 and ut.exists():
                fick = ",".join(sorted({str(f["code"]) for f in json.loads(ut.read_text(encoding="utf-8"))["errors"]}))
            else:
                fick = f"slutkod {svar.returncode}"
            koder[fick] += 1
            if fick != kanda.get(d.name, ""):
                ovantade.append(f"{d.name}: {fick or 'läses utan anmärkning'}, väntat {kanda.get(d.name) or 'utan anmärkning'}")
    for rad in ovantade[:a.show]:
        print("  " + rad)
    nekade = ", ".join(f"{n} får {k}" for k, n in sorted(koder.items()) if k)
    print(f"mängdläget på svenska dokument: {utan} av {len(dokument)} läses utan anmärkning"
          + (f" ({nekade}, alla med skäl i {UNDANTAG.name})" if nekade and not ovantade else f" ({nekade})" if nekade else ""))
    return 1 if ovantade else 0


if __name__ == "__main__":
    sys.exit(main())
