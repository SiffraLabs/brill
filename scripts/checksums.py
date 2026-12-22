#!/usr/bin/env python3
"""Kontrollerar att ett urvals paket och facit på disken är de som står i git.

    python3 scripts/checksums.py international

Paketen och Arelles facit ligger utanför git (i data/), och jämförelsen mot facit säger bara något om de är samma
filer som när facit skrevs. Skriptet räknar sha256 för varje paket i expected/<sample>-sources.txt och för varje
facitfil i expected/checksums-<sample>.txt. Slutkod 0 bara när alla finns och är lika.
"""
import hashlib
import sys
from pathlib import Path

from archive import paketets_vag

ROT = Path(__file__).resolve().parent.parent


def main() -> int:
    if len(sys.argv) != 2:
        print((__doc__ or "").strip(), file=sys.stderr)
        return 2
    sample = sys.argv[1]
    namn = (ROT / "expected" / f"{sample}.txt").read_text(encoding="utf-8").split()
    kallor = {r.split()[1]: r.split()[0] for r in (ROT / "expected" / f"{sample}-sources.txt").read_text(encoding="utf-8").splitlines() if r.strip()}
    summor = {r.split()[-1]: r.split()[0] for r in (ROT / "expected" / f"checksums-{sample}.txt").read_text(encoding="utf-8").splitlines() if r.strip()}
    fel = []
    if sorted(namn) != sorted(kallor) or sorted(namn) != sorted(summor):
        fel.append(f"expected/{sample}.txt, expected/{sample}-sources.txt och expected/checksums-{sample}.txt har inte samma paket")
    for paket in namn:
        fil = paketets_vag(ROT, paket)
        if not fil.exists() or hashlib.sha256(fil.read_bytes()).hexdigest() != kallor.get(paket):
            fel.append(f"{paket}: paketet saknas eller är inte det som står i expected/{sample}-sources.txt")
        facit = ROT / "data" / f"reference-{sample}" / (paket[:-4] + ".json")
        if not facit.exists() or hashlib.sha256(facit.read_bytes()).hexdigest() != summor.get(paket):
            fel.append(f"{paket}: facit saknas eller är inte det som står i expected/checksums-{sample}.txt")
    for rad in fel[:10]:
        print("  " + rad)
    print(f"{sample}: {len(namn)} paket och deras facit, {len(fel)} som inte är de som står i git")
    return 1 if fel else 0


if __name__ == "__main__":
    sys.exit(main())
