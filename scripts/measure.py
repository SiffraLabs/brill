#!/usr/bin/env python3
"""Mäter läsarens tid per rapport och minne på ett sample, så som talen i README är mätta.

    python3 scripts/measure.py [--sample sample2] [--reader data/build/brill] [--rounds 7]

Tid: alla urvalets paket, som zip, i en enda process på en tråd (brill extract -j 1, ingen processtart per rapport,
posterna till /dev/null), bästa och median av varven, delat med antalet paket. Minne: processens största minne (max RSS,
/usr/bin/time) för hela körningen, för paketet med mediandokumentet och för det med det största.
"""
import argparse
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from archive import paketets_vag

ROT = Path(__file__).resolve().parent.parent


def minne_kb(lasare: Path, kalla: Path) -> int:
    """Största minnet enligt GNU time. Måttet har ett golv på cirka 1 MB: time själv räknas in före starten."""
    svar = subprocess.run(["/usr/bin/time", "-f", "%M", str(lasare), "extract", "-q", "-j", "1", "-o", "/dev/null",
                           str(kalla)],
                          capture_output=True, text=True)
    if svar.returncode != 0:
        raise SystemExit(f"läsaren gav slutkod {svar.returncode} på {kalla}")
    return int(svar.stderr.split()[-1])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sample", default="sample2")
    ap.add_argument("--reader", type=Path, default=ROT / "data" / "build" / "brill")
    ap.add_argument("--rounds", type=int, default=7)
    ap.add_argument("--jobs", type=int, default=1, help="antal trådar i tidmätningen")
    a = ap.parse_args()
    paket = [paketets_vag(ROT, p) for p in (ROT / "expected" / f"{a.sample}.txt").read_text(encoding="utf-8").split()]
    storlek: list[tuple[int, Path]] = []
    dokument = 0
    for p in paket:
        with zipfile.ZipFile(p) as z:
            stora = [i.file_size for i in z.infolist() if i.filename.lower().endswith((".xhtml", ".html", ".htm"))]
        dokument += len(stora)
        storlek.append((max(stora, default=0), p))
    storlek.sort()
    byte = sum(p.stat().st_size for p in paket)
    with tempfile.TemporaryDirectory() as tmp:
        lista = Path(tmp) / "lista.txt"
        lista.write_text("".join(f"{p}\n" for p in paket), encoding="utf-8")
        tider = []
        for _ in range(a.rounds):
            start = time.perf_counter()
            subprocess.run([str(a.reader), "extract", "-q", "-j", str(a.jobs), "-o", "/dev/null", str(lista)],
                           check=True, capture_output=True)
            tider.append(time.perf_counter() - start)
        median, storst = storlek[len(storlek) // 2], storlek[-1]
        m_alla = min(minne_kb(a.reader, lista) for _ in range(3))
        m_median = min(minne_kb(a.reader, median[1]) for _ in range(3))
        m_storst = min(minne_kb(a.reader, storst[1]) for _ in range(3))
    for namn, t in (("bästa", min(tider)), ("median", statistics.median(tider))):
        print(f"tid på {a.jobs} tråd, {namn} av {a.rounds} varv: {1000 * t / len(paket):.2f} ms per rapport, {byte / t / 1e6:.0f} MB zip per sekund")
    print(f"minne: {m_alla / 1000:.1f} MB för hela körningen, {m_median / 1000:.1f} MB för mediandokumentet "
          f"({median[0] / 1000:.0f} kB), {m_storst / 1000:.1f} MB för det största ({storst[0] / 1e6:.1f} MB)")
    print(f"{len(paket)} paket, {dokument} dokument, {byte / 1e6:.0f} MB zip; läsaren {a.reader.stat().st_size / 1000:.0f} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
