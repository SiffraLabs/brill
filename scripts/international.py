#!/usr/bin/env python3
"""Det internationella urvalet: riktiga ESEF-rapporter (EU) och SEC-rapporter (USA), hämtade från källan.

    python3 scripts/international.py --select esef          # väljer rapporter ur filings.xbrl.org till expected/international-sources.txt
    python3 scripts/international.py --select sec --sender "<namn> <adress>"   # väljer ur EDGAR:s dagliga index
    python3 scripts/international.py --select esef-fler     # lägger till fler länder och varje lands äldsta rapport
    python3 scripts/international.py --select sec-fler --sender "<namn> <adress>"   # lägger till 10-K, 10-Q och 8-K från 2019 till 2026
    python3 scripts/international.py --fetch [--sender "<namn> <adress>"]    # hämtar paketen till data/international/

Varje rad i expected/international-sources.txt är sha256, paketets namn och adressen det hämtades från.
expected/international.txt är namnen, så att scripts/reference.py, scripts/records.py och scripts/compare.py tar urvalet med
--sample international. Paketen ligger utanför git och hämtas om med --fetch; sha256 visar att det är samma filer.

ESEF: tre rapporter per land ur XBRL Internationals register, de senast tillagda som har ett paket. esef-fler ger
samma tre för länder som saknas och dessutom varje lands äldsta rapport, så att tidiga årgångar och andra program
kommer med.
SEC: paketet <nummer>-xbrl.zip som EDGAR lägger bredvid varje rapport med Inline XBRL, fem per blankett och högst
fyrtio försök per blankett. sec-fler tar 10-K, 10-Q och 8-K jämnt spridda över bolagen i indexet för tio dagar
mellan 2019 och 2026. SEC kräver att program anger
namn och e-postadress (sec.gov/os/webmaster-faq#developers), så SEC-delen körs bara med --sender.
Ett anrop i taget med en sekund emellan, långt under SEC:s tak på tio i sekunden.
"""
import argparse
import hashlib
import http.client
import json
import sys
import time
import urllib.parse
import zipfile
from pathlib import Path

ROT = Path(__file__).resolve().parent.parent
KALLOR = ROT / "expected" / "international-sources.txt"
NAMN = ROT / "expected" / "international.txt"
MAPP = ROT / "data" / "international"
LANDER = ["AT", "BE", "CZ", "DK", "ES", "FI", "FR", "GR", "HU", "IE", "IT", "LU", "NL", "NO", "PL", "PT", "SE"]
PER_LAND = 3
STORST = 60_000_000
BLANKETTER = ["10-K", "10-Q", "8-K", "20-F", "40-F", "6-K", "S-1", "DEF 14A"]
PER_BLANKETT = 5
FORSOK = 40
PROGRAM = "rattle-ixbrl-prov/0.1"
ALLA_LANDER = LANDER + ["BG", "CY", "DE", "EE", "GB", "HR", "IS", "LI", "LT", "LV", "MT", "RO", "SI", "SK", "UA"]
FLER_DAGAR = "20191105,20200806,20210506,20220224,20221103,20230803,20240502,20250220,20251106,20260806"
FLER_BLANKETTER = {"10-K": 34, "10-Q": 33, "8-K": 33}
INLINE = b"http://www.xbrl.org/2013/inlineXBRL"


def hamta(adress: str, avsandare: str = "", tak: int = 0) -> bytes | None:
    """Ett GET över https, tre försök när förbindelsen bryts. Ger None när det inte gick."""
    for _ in range(3):
        try:
            return _hamta(adress, avsandare, tak)
        except (OSError, http.client.HTTPException) as fel:
            print(f"  {adress}: {type(fel).__name__}, försöker igen", file=sys.stderr)
            time.sleep(5.0)
    return None


def _hamta(adress: str, avsandare: str, tak: int) -> bytes | None:
    """Ett GET över https, med omdirigeringar. Ger None när svaret inte är 200 eller är större än taket."""
    for _ in range(5):
        delar = urllib.parse.urlsplit(adress)
        if delar.scheme != "https" or delar.hostname is None:
            return None
        forbindelse = http.client.HTTPSConnection(delar.hostname, timeout=120)
        try:
            vag = delar.path + ("?" + delar.query if delar.query else "")
            forbindelse.request("GET", vag, headers={"User-Agent": avsandare or PROGRAM, "Accept-Encoding": "identity"})
            svar = forbindelse.getresponse()
            if svar.status in (301, 302, 303, 307, 308):
                adress = urllib.parse.urljoin(adress, svar.getheader("Location") or "")
                continue
            langd = int(svar.getheader("Content-Length") or 0)
            if svar.status != 200 or (tak and langd > tak):
                return None
            return svar.read()
        finally:
            forbindelse.close()
            time.sleep(1.0)
    return None


def las_kallor() -> list[tuple[str, str, str]]:
    """Raderna i expected/utland-kallor.txt som (sha256, namn, adress)."""
    if not KALLOR.exists():
        return []
    rader = [rad.split() for rad in KALLOR.read_text(encoding="utf-8").splitlines() if rad.strip()]
    return [(r[0], r[1], r[2]) for r in rader]


def skriv_kallor(kallor: list[tuple[str, str, str]]) -> None:
    kallor = sorted(set(kallor), key=lambda k: k[1])
    KALLOR.write_text("".join(f"{s}  {n}  {a}\n" for s, n, a in kallor), encoding="utf-8")
    NAMN.write_text("".join(f"{n}\n" for _, n, _ in kallor), encoding="utf-8")


def spara(namn: str, adress: str, avsandare: str, vantad: str = "") -> str | None:
    """Hämtar ett paket till data/utland och ger dess sha256, eller None när det inte gick eller inte är samma fil."""
    MAPP.mkdir(parents=True, exist_ok=True)
    fil = MAPP / namn
    if fil.exists():
        summa = hashlib.sha256(fil.read_bytes()).hexdigest()
        if not vantad or summa == vantad:
            return summa
    data = hamta(adress, avsandare, STORST)
    if data is None or not data.startswith(b"PK"):
        return None
    summa = hashlib.sha256(data).hexdigest()
    if vantad and summa != vantad:
        return None
    fil.write_bytes(data)
    return summa


def valj_esef() -> list[tuple[str, str, str]]:
    """Per land: de senast tillagda rapporterna i registret som har ett paket under storleksgränsen."""
    valda: list[tuple[str, str, str]] = []
    for land in LANDER:
        fraga = urllib.parse.urlencode({"filter[country]": land, "sort": "-date_added", "page[size]": "12"})
        svar = hamta("https://filings.xbrl.org/api/filings?" + fraga)
        if svar is None:
            print(f"{land}: registret svarade inte", file=sys.stderr)
            continue
        tagna = 0
        for post in json.loads(svar)["data"]:
            vag = post["attributes"].get("package_url")
            if not vag or tagna == PER_LAND:
                continue
            namn = f"esef-{land.lower()}-{post['id']}.zip"
            adress = "https://filings.xbrl.org" + urllib.parse.quote(vag)
            summa = spara(namn, adress, "")
            if summa is not None:
                valda.append((summa, namn, adress))
                tagna += 1
        print(f"{land}: {tagna} paket", flush=True)
    return valda


def _esef_poster(land: str, ordning: str) -> list[tuple[str, str]]:
    """Registrets rapporter för ett land i den ordningen, som (id, paketets väg). En rapport utan paket hoppas över."""
    fraga = urllib.parse.urlencode({"filter[country]": land, "sort": ordning, "page[size]": "12"})
    svar = hamta("https://filings.xbrl.org/api/filings?" + fraga)
    if svar is None:
        print(f"{land}: registret svarade inte", file=sys.stderr)
        return []
    ut = []
    for post in json.loads(svar)["data"]:
        vag = post["attributes"].get("package_url")
        if isinstance(vag, str) and vag:
            ut.append((str(post["id"]), vag))
    return ut


def valj_esef_fler(har: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """Per land: de tre senast tillagda om landet saknas i urvalet, och landets äldsta rapport (tidigaste period).
    Ett land som redan har sina tre senaste och sin äldsta får inga fler, så valet går att köra om."""
    valda: list[tuple[str, str, str]] = []
    for land in ALLA_LANDER:
        tagna = {n for _, n, _ in har if n.startswith(f"esef-{land.lower()}-")}
        for ordning, antal in (("-date_added", 0 if tagna else PER_LAND), ("period_end", 0 if len(tagna) > PER_LAND else 1)):
            nya = 0
            for nummer, vag in _esef_poster(land, ordning) if antal else []:
                namn = f"esef-{land.lower()}-{nummer}.zip"
                if nya == antal or namn in tagna:
                    continue
                adress = "https://filings.xbrl.org" + urllib.parse.quote(vag)
                summa = spara(namn, adress, "")
                if summa is not None:
                    valda.append((summa, namn, adress))
                    tagna.add(namn)
                    nya += 1
        print(f"{land}: {len(tagna)} paket", flush=True)
    return valda


def _har_inline(namn: str) -> bool:
    """Sant när paketet har ett dokument som nämner Inline XBRL: äldre rapporter har bara en XBRL-fil utan sida."""
    try:
        with zipfile.ZipFile(MAPP / namn) as z:
            return any(INLINE in z.read(n) for n in z.namelist() if n.lower().endswith((".htm", ".html", ".xhtml")))
    except (OSError, zipfile.BadZipFile):
        return False


def valj_sec_fler(avsandare: str, dagar: list[str], har: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """Per blankett och dag: rapporter jämnt spridda över dagens index (som står i bolagens bokstavsordning), tills
    blankettens antal är nått. Ett paket utan Inline XBRL tas bort igen."""
    valda: list[tuple[str, str, str]] = []
    finns = {n for _, n, _ in har}
    index = {dag: _sec_dag(dag, avsandare) for dag in dagar}
    for blankett, antal in FLER_BLANKETTER.items():
        tagna = 0
        for nr, dag in enumerate(dagar):
            kandidater = [(cik, nummer) for slag, cik, nummer in index[dag] if slag == blankett]
            vill = (antal - tagna + len(dagar) - nr - 1) // (len(dagar) - nr)
            steg = max(1, len(kandidater) // max(1, vill))
            provade = fick = 0
            for start in range(steg):
                for cik, nummer in kandidater[start::steg]:
                    namn = f"sec-{nummer}-xbrl.zip"
                    if fick == vill or provade == FORSOK or namn in finns:
                        continue
                    provade += 1
                    adress = f"https://www.sec.gov/Archives/edgar/data/{cik}/{nummer.replace('-', '')}/{nummer}-xbrl.zip"
                    summa = spara(namn, adress, avsandare)
                    if summa is not None and not _har_inline(namn):
                        (MAPP / namn).unlink()
                        summa = None
                    if summa is not None:
                        valda.append((summa, namn, adress))
                        finns.add(namn)
                        fick += 1
            tagna += fick
            print(f"{blankett} {dag}: {fick} paket av {len(kandidater)} rapporter", flush=True)
    return valda


def _sec_dag(dag: str, avsandare: str) -> list[tuple[str, str, str]]:
    """Rapporterna i EDGAR:s index för en dag som (blankett, cik, nummer)."""
    kvartal = (int(dag[4:6]) - 1) // 3 + 1
    svar = hamta(f"https://www.sec.gov/Archives/edgar/daily-index/{dag[:4]}/QTR{kvartal}/form.{dag}.idx", avsandare)
    if svar is None:
        return []
    ut = []
    for rad in svar.decode("latin-1").splitlines():
        delar = rad.split()
        if len(delar) < 4 or not delar[-1].startswith("edgar/data/"):
            continue
        blankett = rad[:12].strip()
        _, _, cik, fil = delar[-1].split("/")
        ut.append((blankett, cik, fil.removesuffix(".txt")))
    return ut


def valj_sec(avsandare: str, dagar: list[str]) -> list[tuple[str, str, str]]:
    """Per blankett: de första rapporterna i dagens index som har ett paket med Inline XBRL."""
    valda: list[tuple[str, str, str]] = []
    for blankett in BLANKETTER:
        tagna = 0
        provade = 0
        for dag in dagar:
            for slag, cik, nummer in _sec_dag(dag, avsandare):
                if slag != blankett or tagna == PER_BLANKETT or provade == FORSOK:
                    continue
                provade += 1
                namn = f"sec-{nummer}-xbrl.zip"
                adress = f"https://www.sec.gov/Archives/edgar/data/{cik}/{nummer.replace('-', '')}/{nummer}-xbrl.zip"
                summa = spara(namn, adress, avsandare)
                if summa is not None:
                    valda.append((summa, namn, adress))
                    tagna += 1
        print(f"{blankett}: {tagna} paket", flush=True)
    return valda


def hamta_alla(avsandare: str) -> int:
    """Hämtar varje paket i expected/utland-kallor.txt som saknas. Slutkod 1 om något inte är samma fil som då."""
    fel = 0
    for summa, namn, adress in las_kallor():
        if namn.startswith("sec-") and not avsandare:
            print(f"{namn}: hoppas över utan --sender", file=sys.stderr)
            fel += 1
        elif spara(namn, adress, avsandare, summa) is None:
            print(f"{namn}: gick inte att hämta eller är inte samma fil", file=sys.stderr)
            fel += 1
    print(f"{len(las_kallor())} paket i urvalet, {fel} saknas")
    return 1 if fel else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--select", choices=["esef", "sec", "esef-fler", "sec-fler"])
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--sender", default="", help="namn och e-postadress som SEC kräver av program")
    ap.add_argument("--days", default="20261201,20261202,20261203", help="dagar i EDGAR:s index, ååååmmdd")
    a = ap.parse_args()
    if a.select == "esef":
        skriv_kallor([k for k in las_kallor() if not k[1].startswith("esef-")] + valj_esef())
    elif a.select == "sec":
        if not a.sender:
            print("SEC kräver --sender med namn och e-postadress", file=sys.stderr)
            return 2
        skriv_kallor([k for k in las_kallor() if not k[1].startswith("sec-")] + valj_sec(a.sender, a.days.split(",")))
    elif a.select == "esef-fler":
        skriv_kallor(las_kallor() + valj_esef_fler(las_kallor()))
    elif a.select == "sec-fler":
        if not a.sender:
            print("SEC kräver --sender med namn och e-postadress", file=sys.stderr)
            return 2
        dagar = str(FLER_DAGAR if a.days == ap.get_default("dagar") else a.days)
        skriv_kallor(las_kallor() + valj_sec_fler(a.sender, dagar.split(","), las_kallor()))
    if a.fetch:
        return hamta_alla(a.sender)
    return 0


if __name__ == "__main__":
    sys.exit(main())
