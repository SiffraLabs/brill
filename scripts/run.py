#!/usr/bin/env python3
"""Kör läsaren på urvalets paket och skriver dess fakta till data/output/, en fil per paket.

    python3 scripts/run.py [--only 5]

Ger varje paket som det ligger, som zip, till data/build/brill: läsaren packar upp det i minnet och skriver posterna
som JSON (brill extract -f json), och scripts/records.py gör om dem till facits form. Paketet tas ur data/samples, ur
data/utland, eller direkt ur Siffras lager när urvalet inte är kopierat dit.
Skriver antal paket, hur många läsaren inte kunde köra, hur många som hade något dokument den inte kunde läsa
(de läsbara dokumentens fakta skrivs ändå, och jämförelsen mot facit avgör) och tiden per paket för läsaren själv.
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

import records
from archive import paketets_vag

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", type=int, default=0)
    ap.add_argument("--sample", default="sample", help="urvalets namn; ett annat än sample skrivs till data/output-<namn>")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.out is None:
        a.out = ROT / "data" / ("output" if a.sample == "sample" else f"output-{a.sample}")
    paket = (ROT / "expected" / f"{a.sample}.txt").read_text(encoding="utf-8").split()
    if a.only:
        paket = paket[:a.only]
    a.out.mkdir(parents=True, exist_ok=True)
    fel = 0
    oftast = 0
    tid = 0.0
    for p in paket:
        ut = a.out / (p[:-4] + ".json")
        ut.unlink(missing_ok=True)
        start = time.perf_counter()
        svar = subprocess.run([str(LASARE), "extract", "-q", "-j", "1", "-f", "json", "-o", str(a.out / "post.json"),
                               str(paketets_vag(ROT, p))], capture_output=True, text=True)
        tid += time.perf_counter() - start
        if svar.returncode == 1:
            oftast += 1
        elif svar.returncode != 0:
            fel += 1
            if fel <= 5:
                print(f"  fel {p}: slutkod {svar.returncode} {svar.stderr.strip()[:200]}", file=sys.stderr)
            continue
        records.till_json(a.out / "post.json", a.out, [p], "json")
    (a.out / "post.json").unlink(missing_ok=True)
    print(f"{len(paket)} paket, {fel} med fel, {oftast} med något dokument som inte gick att läsa, "
          f"{1000 * tid / max(1, len(paket)):.1f} ms per paket")
    return 1 if fel else 0


if __name__ == "__main__":
    sys.exit(main())
