#!/usr/bin/env python3
"""Det brittiska urvalet: årsredovisningar ur en av Companies House dagsfiler, hämtade från källan.

    python3 scripts/uk.py --select     # väljer rapporter ur dagsfilen till expected/uk-sources.txt och expected/uk.txt
    python3 scripts/uk.py --fetch      # hämtar dagsfilen om den saknas och lägger urvalets rapporter i data/uk/

Dagsfilen (Accounts_Bulk_Data-2026-12-12.zip, 128 MB, 15 301 rapporter) är den Companies House lade ut för den
12 december 2026 på https://download.companieshouse.gov.uk/en_accountsdata.html. Dagsfilerna ligger kvar där en
begränsad tid; sha256 nedan visar om en kopia är samma fil.

Urvalet är två slumpade delar med fast frö, så att det går att dra om:
  1 000 rapporter ur hela dagen, och
  250 till av de 762 som skriver formatregistret under adressen från 2008
  (http://www.xbrl.org/2008/inlineXBRL/transformation, Inline XBRL 1.0), utöver dem som redan kom med.

Varje rapport läggs ensam i ett paket, uk-<namn>.zip, utan komprimering och med fast datum, så att paketet blir
samma fil varje gång och resten av proven (scripts/reference.py, scripts/run.py, scripts/records.py, scripts/compare.py,
scripts/checksums.py) tar urvalet med --sample uk. Varje rad i expected/uk-sources.txt är paketets sha256, paketets namn
och rapportens namn i dagsfilen.

Rapporterna ligger utanför git och ska inte läggas dit: de innehåller namn på styrelseledamöter och revisorer.
"""
import argparse
import hashlib
import io
import random
import sys
import urllib.request
import zipfile
from pathlib import Path

ROT = Path(__file__).resolve().parent.parent
KALLOR = ROT / "expected" / "uk-sources.txt"
NAMN = ROT / "expected" / "uk.txt"
MAPP = ROT / "data" / "uk"
DAGSFIL = "Accounts_Bulk_Data-2026-12-12.zip"
ADRESS = "https://download.companieshouse.gov.uk/" + DAGSFIL
SHA256 = "007b6d6ea01a37550c0f7b6d5cabfa4a9d9e6033bd0f5b1f9a11537dc5293e02"
REGISTER_2008 = b"http://www.xbrl.org/2008/inlineXBRL/transformation"
FRO = 2008
SLUMPADE = 1000
MED_2008 = 250


def dagsfilen() -> zipfile.ZipFile | None:
    """Dagsfilen i data/uk/, hämtad från Companies House om den saknas. None när den inte är filen med rätt sha256."""
    fil = MAPP / DAGSFIL
    if not fil.exists():
        MAPP.mkdir(parents=True, exist_ok=True)
        print(f"hämtar {ADRESS}", file=sys.stderr)
        with urllib.request.urlopen(ADRESS, timeout=600) as svar:
            fil.write_bytes(svar.read())
    if hashlib.sha256(fil.read_bytes()).hexdigest() != SHA256:
        print(f"{fil.name} är inte dagsfilen som urvalet drogs ur (sha256 skiljer)", file=sys.stderr)
        return None
    return zipfile.ZipFile(fil)


def paket(namn: str, innehall: bytes) -> bytes:
    """Rapporten ensam i en zip, okomprimerad och med fast datum: samma bytes varje gång."""
    ut = io.BytesIO()
    with zipfile.ZipFile(ut, "w", zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo(namn, (1980, 1, 1, 0, 0, 0)), innehall)
    return ut.getvalue()


def paketnamn(namn: str) -> str:
    return "uk-" + namn.removesuffix(".html") + ".zip"


def valj() -> int:
    dag = dagsfilen()
    if dag is None:
        return 1
    alla = sorted(n for n in dag.namelist() if n.endswith(".html"))
    med = [n for n in alla if REGISTER_2008 in dag.read(n)]
    slump = random.Random(FRO)
    valda = set(slump.sample(alla, SLUMPADE))
    valda |= set(slump.sample([n for n in med if n not in valda], MED_2008))
    rader = [f"{hashlib.sha256(paket(n, dag.read(n))).hexdigest()}  {paketnamn(n)}  {n}" for n in sorted(valda)]
    KALLOR.write_text("\n".join(rader) + "\n", encoding="utf-8")
    NAMN.write_text("\n".join(paketnamn(n) for n in sorted(valda)) + "\n", encoding="utf-8")
    print(f"{len(alla)} rapporter i dagsfilen, {len(med)} med registret från 2008; "
          f"{len(valda)} valda, {sum(1 for n in valda if n in set(med))} av dem med registret från 2008")
    return 0


def hamta() -> int:
    dag = dagsfilen()
    if dag is None:
        return 1
    fel = 0
    rader = [r.split() for r in KALLOR.read_text(encoding="utf-8").splitlines() if r.strip()]
    for summa, namn, rapport in rader:
        fil = MAPP / namn
        if not fil.exists():
            fil.write_bytes(paket(rapport, dag.read(rapport)))
        if hashlib.sha256(fil.read_bytes()).hexdigest() != summa:
            print(f"  {namn}: inte paketet som står i {KALLOR.name}", file=sys.stderr)
            fel += 1
    print(f"{len(rader)} paket i data/uk/, {fel} som inte är de som står i expected/{KALLOR.name}")
    return 1 if fel else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--select", action="store_true", help="dra urvalet ur dagsfilen och skriv expected/uk-sources.txt")
    ap.add_argument("--fetch", action="store_true", help="lägg urvalets rapporter i data/uk/, ett paket per rapport")
    a = ap.parse_args()
    if not (a.select or a.fetch):
        ap.print_help(sys.stderr)
        return 2
    kod = valj() if a.select else 0
    return kod or (hamta() if a.fetch else 0)


if __name__ == "__main__":
    sys.exit(main())
