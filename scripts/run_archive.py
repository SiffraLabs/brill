#!/usr/bin/env python3
"""Läser hela Siffras lager i en körning och skriver tid, minne och kvalitetsrapporten.

    python3 scripts/run_archive.py --jobs 1    # en kärna, posterna till /dev/null
    python3 scripts/run_archive.py             # alla kärnor: det är de två körningarna tiderna i README kommer ur
    python3 scripts/run_archive.py --check     # posterna genom ett rör till Pythons csv, som räknar och kontrollerar dem

Paketen läses som de ligger i lagret, som zip, av en enda process (brill extract <mappen>). Felen skrivs till
data/archive.fel och rapporten till data/archive-<jobb>.rapport. Med --check skrivs raderna aldrig till disk (de är
cirka 30 GB): varje rad läses med csv, ska ha de fasta kolumnerna, och antalet rader och märkta dubbletter ska vara
detsamma som i läsarens rapport.
"""
import argparse
import collections
import csv
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import records
from archive import lagret

ROT = Path(__file__).resolve().parent.parent


def rakna(ror: Path, ut: dict[str, int]) -> None:
    """Läser raderna ur röret med csv: antal, bredd och märken."""
    marken: collections.Counter[str] = collections.Counter()
    fel_bredd = 0
    antal = 0
    with ror.open(newline="", encoding="utf-8") as f:
        lasare = csv.reader(f)
        rubrik = next(lasare)
        bredd = len(records.KOLUMNER)
        plats = records.KOLUMNER.index("duplicate")
        for rad in lasare:
            antal += 1
            if len(rad) != bredd:
                fel_bredd += 1
            else:
                marken[rad[plats]] += 1
    ut.update({"rader": antal, "fel bredd": fel_bredd, "rätt rubrik": int(rubrik == records.KOLUMNER),
               "annat märke": antal - fel_bredd - sum(marken[m] for m in records.MARKEN)}
              | {m: marken[m] for m in records.MARKEN[1:]})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--jobs", type=int, default=0, help="antal trådar; 0 är alla kärnor")
    ap.add_argument("--format", default="csv", choices=records.FORMAT)
    ap.add_argument("--reader", type=Path, default=records.LASARE)
    ap.add_argument("--dir", type=Path, help="en annan mapp med paket än Siffras lager")
    a = ap.parse_args()
    namn = "lagret" if a.dir is None else "mapp"
    rapportfil = ROT / "data" / f"{namn}-{a.jobs or 'alla'}.rapport"
    raknat: dict[str, int] = {}
    with tempfile.TemporaryDirectory() as tmp:
        mal = Path("/dev/null")
        trad = None
        if a.check:
            mal = Path(tmp) / "rader"
            os.mkfifo(mal)
            trad = threading.Thread(target=rakna, args=(mal, raknat))
            trad.start()
        start = time.perf_counter()
        svar = subprocess.run(["/usr/bin/time", "-f", "%M kB %U s %S s", str(a.reader), "extract", "-f", a.format,
                               "-o", str(mal), "-e", str(ROT / "data" / f"{namn}.fel"), "-r", str(rapportfil),
                               *(["-j", str(a.jobs)] if a.jobs else []), str(a.dir or lagret())],
                              capture_output=True, text=True)
        tid = time.perf_counter() - start
        if trad is not None:
            trad.join()
    minne, anvandare, _, system, _ = svar.stderr.strip().splitlines()[-1].replace(" kB", "").split()
    rapport = json.loads(rapportfil.read_text(encoding="utf-8"))
    print(json.dumps({k: v for k, v in rapport.items() if k != "errors"} | {"errors": rapport["errors"]["by_code"]},
                     ensure_ascii=False))
    print(f"slutkod {svar.returncode}; {a.jobs or os.cpu_count()} trådar som {a.format}; {tid / 60:.1f} minuter ({tid:.0f} s, "
          f"varav {anvandare} s i läsaren och {system} s i systemet); "
          f"{rapport['sources']['read'] / tid:.0f} paket i sekunden; största minne {int(minne) / 1000:.0f} MB")
    if not a.check:
        return svar.returncode
    dubbletter = rapport["duplicates"]
    ratt = (raknat["rader"] == rapport["facts"]["total"] and raknat["fel bredd"] == 0 and raknat["annat märke"] == 0
            and raknat["rätt rubrik"] == 1 and all(raknat[m] == dubbletter[m]["rows"] for m in records.MARKEN[1:]))
    print(f"csv läste {raknat['rader']} rader, {raknat['fel bredd']} med fel antal kolumner; märkta "
          + ", ".join(f"{m} {raknat[m]}" for m in records.MARKEN[1:])
          + f": {'samma som läsarens rapport' if ratt else 'STÄMMER INTE med läsarens rapport'}")
    return 0 if ratt and svar.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
