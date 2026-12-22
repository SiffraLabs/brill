"""Det skripten som skriver tabeller i src/main.rt delar: hämtning från xbrl.org och bytet av ett block i källkoden."""
import argparse
import http.client
import sys
import urllib.parse
from collections.abc import Callable
from pathlib import Path

KALLA = Path(__file__).resolve().parent.parent / "src" / "main.rt"


def hamta_adress(adress: str) -> bytes:
    """Innehållet på en https-adress, eller ett stopp med adressen och svaret när den inte går att hämta."""
    delar = urllib.parse.urlsplit(adress)
    forbindelse = http.client.HTTPSConnection(delar.netloc, timeout=120)
    try:
        forbindelse.request("GET", delar.path, headers={"User-Agent": "Mozilla/5.0"})
        svar = forbindelse.getresponse()
        if svar.status != 200:
            raise SystemExit(f"{adress} svarade {svar.status}: gick inte att hämta")
        return svar.read()
    finally:
        forbindelse.close()


def kor(beskrivning: str, vad: str, enhet: str, start: str, slut: str, hamta: Callable[[], None],
        block: Callable[[], tuple[str, int]]) -> int:
    """Kommandoraden för ett tabellskript: kontrollerar blocket mellan start och slut i src/main.rt, eller skriver
    om det med --write. block ger det nya blocket och hur många rader tabellen har."""
    ap = argparse.ArgumentParser(description=beskrivning)
    ap.add_argument("--fetch", action="store_true", help="hämta underlaget först, om det saknas")
    ap.add_argument("--write", action="store_true", help="skriv om tabellen i src/main.rt")
    a = ap.parse_args()
    if a.fetch:
        hamta()
    nytt, antal = block()
    kalla = KALLA.read_text(encoding="utf-8")
    if start not in kalla or slut not in kalla:
        print(f"{KALLA.name} saknar markeringarna för tabellen", file=sys.stderr)
        return 1
    fore, _, rest = kalla.partition(start)
    gammalt, _, efter = rest.partition(slut)
    if start + gammalt + slut == nytt:
        print(f"{vad}: tabellen i src/main.rt är den som underlaget ger, {antal} {enhet}")
        return 0
    if a.write:
        KALLA.write_text(fore + nytt + efter, encoding="utf-8")
        print(f"{vad}: tabellen i src/main.rt är skriven om, {antal} {enhet}")
        return 0
    print(f"{vad}: tabellen i src/main.rt är inte den som underlaget ger: kör med --write")
    return 1
