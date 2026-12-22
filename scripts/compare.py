#!/usr/bin/env python3
"""Jämför en läsares fakta med facit: inget faktum får saknas och inget får tillkomma.

    python3 scripts/compare.py <mapp med läsarens json> [--reference data/reference] [--show 5]

Läsaren skriver en fil per paket i samma form som scripts/reference.py. Varje faktum jämförs som det står, med namn,
period, företag, dimensioner, enhet, noggrannhet, tupel och värde, och två likadana fakta räknas som två.
Slutkod 0 bara när alla paket i expected/sample.txt är lika. Skriver antal per paket, aldrig rapporternas innehåll.
"""
import argparse
import collections
import json
import sys
from pathlib import Path

ROT = Path(__file__).resolve().parent.parent


def _fakta(fil: Path) -> collections.Counter[str]:
    d = json.loads(fil.read_text(encoding="utf-8"))
    ut: collections.Counter[str] = collections.Counter()
    for dok in d["dokument"]:
        for f in dok["fakta"]:
            ut[json.dumps([dok["dokument"], f], ensure_ascii=False, sort_keys=True)] += 1
    return ut


def jamfor(lasare: Path, facit: Path, paket: list[str]) -> tuple[int, int, int, list[tuple[str, int, int]]]:
    """Ger (lika paket, fakta som saknas, fakta som tillkommit, olika paket med sina två tal)."""
    lika = saknas = nya = 0
    olika: list[tuple[str, int, int]] = []
    for p in paket:
        namn = p[:-4] + ".json"
        ratt = _fakta(facit / namn)
        try:
            fick = _fakta(lasare / namn)
        except (OSError, ValueError, KeyError, TypeError):
            fick = collections.Counter()
        s = sum((ratt - fick).values())
        n = sum((fick - ratt).values())
        saknas += s
        nya += n
        if s or n:
            olika.append((p, s, n))
        else:
            lika += 1
    return lika, saknas, nya, olika


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("reader", type=Path)
    ap.add_argument("--sample", default="sample", help="urvalets namn; ett annat än sample jämförs med data/reference-<namn>")
    ap.add_argument("--reference", type=Path)
    ap.add_argument("--show", type=int, default=5)
    a = ap.parse_args()
    if a.reference is None:
        a.reference = ROT / "data" / ("reference" if a.sample == "sample" else f"reference-{a.sample}")
    paket = (ROT / "expected" / f"{a.sample}.txt").read_text(encoding="utf-8").split()
    lika, saknas, nya, olika = jamfor(a.reader, a.reference, paket)
    print(f"{lika} av {len(paket)} paket lika; {saknas} fakta saknas, {nya} har tillkommit")
    for p, s, n in olika[:a.show]:
        print(f"  {p}: {s} saknas, {n} tillkommit")
    return 0 if lika == len(paket) else 1


if __name__ == "__main__":
    sys.exit(main())
