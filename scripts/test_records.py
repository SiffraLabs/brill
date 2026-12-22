#!/usr/bin/env python3
"""Prov av zip-läsningen och posterna: egna paket, byggda här, så provet behöver varken urvalet eller Arelle.

    python3 scripts/test_records.py

1. Ett paket med alla tre slagen av deflate-block (opackat, fasta koder, egna koder), en opackad fil, data före
   paketet och en kommentar efter. Posterna ur paketet ska vara lika med posterna ur samma dokument som filer.
2. Posterna som CSV och NDJSON, lästa med Pythons csv och json och omgjorda med scripts/records.py, ska bära samma
   fakta som JSON, varje post ska ha de fasta fälten, och en ändrad rad ska ge ett annat svar.
3. Dubbletterna ska vara märkta equal, rounded, conflicting eller inget, på exakt de fakta som är skrivna så (två tal
   med samma noggrannhet som skiljer en enhet är conflicting, fast deras intervall möts i en punkt), och
   kvalitetsrapporten ska räkna dem. Rapporten i JSON-dokumentet ska vara den som skrivs med --report.
4. Trasiga paket (avklippt, fel kontrollsumma, krypterat, annan packning, inget dokument, inte UTF-8, trasig XML,
   ingen zip, saknad fil) ska ge sin felkod i felfilen och i rapporten, och aldrig stoppa paketen före och efter.
5. En tråd och åtta trådar ska ge samma utskrift, byte för byte, i alla tre format.
6. Ett stort paket (över 4 MB, som en dags rapporter i en zip) delas mellan trådarna dokument för dokument. Posterna
   ska vara de som samma dokument ger som filer, utskriften densamma på 1, 8 och 24 trådar, och ett trasigt dokument
   mitt i paketet ska ge sin felkod och räkna paketet som felaktigt en gång.
"""
import collections
import csv
import json
import struct
import sys
import tempfile
import zlib
from pathlib import Path

import records

LASARE = records.LASARE
LANG_TEXT = " ".join(f"ord{(k * 7919) % 10007}" for k in range(60000))
HUVUD = """<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
  xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
  xmlns:e="http://exempel.se/prov">
<head><title>Prov</title></head><body><div style="display:none"><ix:header><ix:resources>
<xbrli:context id="k1"><xbrli:entity><xbrli:identifier scheme="http://www.bolagsverket.se">556000-0000</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:context id="k1b"><xbrli:entity><xbrli:identifier scheme="http://www.bolagsverket.se">556000-0000</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:context id="k2"><xbrli:entity><xbrli:identifier scheme="http://www.bolagsverket.se">556000-0000</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:instant>2024-02-29</xbrli:instant></xbrli:period></xbrli:context>
<xbrli:context id="k3"><xbrli:entity><xbrli:identifier scheme="http://www.bolagsverket.se">556000-0000</xbrli:identifier>
<xbrli:segment><xbrldi:explicitMember dimension="e:Axel">e:Medlem</xbrldi:explicitMember></xbrli:segment></xbrli:entity>
<xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period></xbrli:context>
<xbrli:unit id="sek"><xbrli:measure>iso4217:SEK</xbrli:measure></xbrli:unit>
<xbrli:unit id="per"><xbrli:divide><xbrli:unitNumerator><xbrli:measure>iso4217:SEK</xbrli:measure></xbrli:unitNumerator>
<xbrli:unitDenominator><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unitDenominator></xbrli:divide></xbrli:unit>
</ix:resources></ix:header></div>
"""
DOKUMENT = HUVUD + """<p><ix:nonFraction name="e:Omsattning" contextRef="k1" unitRef="sek" decimals="-3" scale="3">2570</ix:nonFraction>
<ix:nonFraction name="e:Omsattning" contextRef="k1b" unitRef="sek" decimals="0">2569608</ix:nonFraction>
<ix:nonFraction name="e:Kassa" contextRef="k2" unitRef="sek" decimals="0" sign="-">17</ix:nonFraction>
<ix:nonFraction name="e:Kassa" contextRef="k2" unitRef="sek" decimals="0" sign="-">17</ix:nonFraction>
<ix:nonFraction name="e:Kassa" contextRef="k3" unitRef="sek" decimals="0">17</ix:nonFraction>
<ix:nonFraction name="e:PerAktie" contextRef="k1" unitRef="per" decimals="2">1.50</ix:nonFraction>
<ix:nonFraction name="e:Tom" contextRef="k1" unitRef="sek" xsi:nil="true"/>
<ix:nonFraction name="e:Skuld" contextRef="k1" unitRef="sek" decimals="0">1000</ix:nonFraction>
<ix:nonFraction name="e:Skuld" contextRef="k1b" unitRef="sek" decimals="0">2000</ix:nonFraction>
<ix:nonFraction name="e:Lager" contextRef="k1" unitRef="sek" decimals="0">100</ix:nonFraction>
<ix:nonFraction name="e:Lager" contextRef="k1b" unitRef="sek" decimals="0">101</ix:nonFraction>
<ix:nonNumeric name="e:Firma" contextRef="k1">Exempel, "AB"
och söner</ix:nonNumeric>
<ix:nonNumeric name="e:Firma" contextRef="k1b" xml:lang="sv">Exempel, "AB"
och söner</ix:nonNumeric>
<ix:nonNumeric name="e:Ort" contextRef="k1">Vara</ix:nonNumeric><ix:nonNumeric name="e:Ort" contextRef="k1">Skara</ix:nonNumeric>
<ix:tuple name="e:Underskrift" tupleID="t1"><ix:nonNumeric name="e:Namn" contextRef="k1" order="1">A</ix:nonNumeric></ix:tuple>
<ix:tuple name="e:Underskrift" tupleID="t2"><ix:nonNumeric name="e:Namn" contextRef="k1" order="1">B</ix:nonNumeric></ix:tuple>
<ix:nonNumeric name="e:Not" contextRef="k1">""" + LANG_TEXT + """</ix:nonNumeric></p></body></html>
"""
MARKEN = {("Omsattning", "2570000"): "rounded", ("Omsattning", "2569608"): "rounded", ("Kassa", "-17"): "equal",
          ("Kassa", "17"): "", ("Ort", "Vara"): "conflicting", ("Ort", "Skara"): "conflicting", ("Namn", "A"): "",
          ("Namn", "B"): "", ("Firma", 'Exempel, "AB"\noch söner'): "", ("PerAktie", "1.5"): "", ("Tom", ""): "",
          ("Skuld", "1000"): "conflicting", ("Skuld", "2000"): "conflicting",
          ("Lager", "100"): "conflicting", ("Lager", "101"): "conflicting"}
DUBBLETTER = {"equal": {"facts": 4, "rows": 8, "documents": 4}, "rounded": {"facts": 4, "rows": 8, "documents": 4},
              "conflicting": {"facts": 12, "rows": 24, "documents": 4, "numeric_facts": 8, "text_facts": 4}}
PER_DOKUMENT = 20


def deflate(data: bytes, niva: int, strategi: int) -> bytes:
    """En ren deflate-ström, utan zlibs huvud."""
    c = zlib.compressobj(niva, zlib.DEFLATED, -15, 9, strategi)
    return c.compress(data) + c.flush()


def zippa(filer: list[tuple[str, bytes, bytes, int]], fore: bytes = b"", kommentar: bytes = b"", flagga: int = 0x800,
          summa_fel: int = 0) -> bytes:
    """Ett zip-paket för hand: (namn, innehåll, packat, metod) per fil. Pythons zipfile kan inte välja blockslag."""
    ut = bytearray(fore)
    forteckning = bytearray()
    for namn, innehall, packat, metod in filer:
        n = namn.encode("utf-8")
        falt = struct.pack("<HHHHHIII", 20, flagga, metod, 0, 0x21, zlib.crc32(innehall) ^ summa_fel, len(packat), len(innehall))
        forteckning += b"PK\x01\x02" + struct.pack("<H", 20) + falt + struct.pack("<HHHHHII", len(n), 0, 0, 0, 0, 0,
                                                                                    len(ut) - len(fore)) + n
        ut += b"PK\x03\x04" + falt + struct.pack("<HH", len(n), 0) + n + packat
    start = len(ut) - len(fore)
    ut += forteckning + b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, len(filer), len(filer), len(forteckning), start,
                                                    len(kommentar)) + kommentar
    return bytes(ut)


def fil(namn: str, innehall: bytes, niva: int = 9, strategi: int = zlib.Z_DEFAULT_STRATEGY, metod: int = 8) -> tuple[str, bytes, bytes, int]:
    return namn, innehall, innehall if metod != 8 else deflate(innehall, niva, strategi), metod


def fakta(*svar: Path) -> collections.Counter[str]:
    ut: collections.Counter[str] = collections.Counter()
    for fil in svar:
        d = json.loads(fil.read_text(encoding="utf-8"))
        ut.update(json.dumps([dok["dokument"], f], ensure_ascii=False, sort_keys=True)
                  for dok in d["dokument"] for f in dok["fakta"])
    return ut


def prov_json(t: Path, paket: Path, dok: bytes) -> list[tuple[str, bool]]:
    """Del 1: posterna ur paketet mot posterna ur samma dokument som filer."""
    namn = ["a-opackat-block", "b-fasta", "c-egna", "d-opackad"]
    for n in namn:
        (t / f"{n}.xhtml").write_bytes(dok)
    ur_zip, _ = records.kor("json", t / "zip.json", t / "zip.fel", t / "zip.rapport", str(paket))
    ur_filer, _ = records.kor("json", t / "filer.json", t / "filer.fel", t / "filer.rapport",
                            *(str(t / f"{n}.xhtml") for n in namn))
    records.till_json(t / "zip.json", t / "ur-zip", ["prov.zip"], "json")
    records.till_json(t / "filer.json", t / "ur-filer", [f"{n}.zip" for n in namn], "json")
    zip_fakta = fakta(t / "ur-zip" / "prov.json")
    lika = ur_zip == 0 and ur_filer == 0 and zip_fakta == fakta(*(t / "ur-filer" / f"{n}.json" for n in namn))
    return [("posterna ur zip är lika med posterna ur filer", lika),
            ("fyra dokument med tjugo fakta var", sum(zip_fakta.values()) == 4 * PER_DOKUMENT)]


def prov_rader(t: Path, paket: Path) -> list[tuple[str, bool]]:
    """Del 2 och 3: CSV och NDJSON mot JSON, de fasta fälten, en ändrad rad, dubbletternas märken och rapporten."""
    kod, rapport = records.kor("csv", t / "r.csv", t / "r.fel", t / "r.rapport", str(paket))
    records.kor("ndjson", t / "r.ndjson", t / "n.fel", t / "n.rapport", str(paket))
    with (t / "r.csv").open(newline="", encoding="utf-8") as f:
        ratt_bredd = all(len(rad) == len(records.KOLUMNER) for rad in csv.reader(f))
    alla = list(records.las_rader(t / "r.csv"))
    records.till_json(t / "r.csv", t / "ur-rader", ["prov.zip"])
    records.till_json(t / "r.ndjson", t / "ur-ndjson", ["prov.zip"], "ndjson")
    ur_zip = fakta(t / "ur-zip" / "prov.json")
    andrad = (t / "r.csv").read_text(encoding="utf-8").replace(",2569608,", ",2569609,", 1)
    (t / "andrad.csv").write_text(andrad, encoding="utf-8")
    records.till_json(t / "andrad.csv", t / "ur-andrad", ["prov.zip"])
    marken = all(MARKEN.get((str(r["concept"]).split("}")[1], r["value"] or r["text"]), "") == r["duplicate"] for r in alla)
    noten = [r for r in alla if str(r["concept"]).endswith("}Not")]
    i_dokumentet = json.loads((t / "zip.json").read_text(encoding="utf-8"))["report"]
    return [
        ("körningen går igenom", kod == 0 and rapport["sources"] == {"read": 1, "with_errors": 0, "documents": 4}),
        ("varje rad har de fasta kolumnerna", ratt_bredd and len(alla) == 4 * PER_DOKUMENT),
        ("raderna bär samma fakta som JSON", fakta(t / "ur-rader" / "prov.json") == ur_zip),
        ("NDJSON bär samma fakta som JSON", fakta(t / "ur-ndjson" / "prov.json") == ur_zip),
        ("en ändrad rad ger ett annat svar", fakta(t / "ur-andrad" / "prov.json") != ur_zip),
        ("dubbletterna är märkta equal, rounded, conflicting eller inte alls", marken and len(alla) == 4 * PER_DOKUMENT),
        ("rapporten räknar dubbletterna", rapport["duplicates"] == DUBBLETTER),
        ("rapporten räknar fakta", rapport["facts"] == {"total": 80, "numeric": 44, "text": 28, "tuples": 8, "nil": 4}),
        ("rapporten i JSON-dokumentet är den som skrivs för sig", i_dokumentet == rapport),
        ("en lång text kommer oskadd genom uppackningen", len(noten) == 4 and all(r["text"] == LANG_TEXT for r in noten)),
    ]


def prov_tradar(t: Path, paket: Path) -> list[tuple[str, bool]]:
    """Del 5: tvåhundra paket på en tråd och på åtta ska ge samma poster, samma fel och samma rapport."""
    (t / "trasig.zip").write_bytes(b"ingen zip")
    (t / "manga.txt").write_text("".join(f"{paket if k % 7 else t / 'trasig.zip'}\n" for k in range(200)), encoding="utf-8")
    lika = True
    for form in records.FORMAT:
        for jobb in (1, 8):
            records.kor(form, t / f"m{jobb}.{form}", t / f"m{jobb}.fel", t / f"m{jobb}.rapport", str(t / "manga.txt"), jobb=jobb)
        lika = lika and all((t / f"m1.{andelse}").read_bytes() == (t / f"m8.{andelse}").read_bytes()
                            for andelse in (form, "fel", "rapport"))
    antal = sum(1 for _ in records.las_rader(t / "m8.csv"))
    return [("en tråd och åtta trådar ger samma utskrift", lika),
            ("alla paket är lästa på åtta trådar", antal == 171 * 4 * PER_DOKUMENT)]


def prov_trasiga(t: Path, paket: Path, dok: bytes) -> list[tuple[str, bool]]:
    """Del 4: varje trasigt paket ger sin felkod, och paketen före och efter läses ändå."""
    hel = paket.read_bytes()
    en = [fil("a.xhtml", dok)]
    trasiga = {
        "avklippt": (hel[:len(hel) // 2], "BadZip"),
        "summa": (zippa(en, summa_fel=1), "ZipChecksum"),
        "krypterat": (zippa(en, flagga=0x801), "Unsupported"),
        "packning": (zippa([fil("a.xhtml", dok, metod=12)]), "Unsupported"),
        "tomt": (zippa([fil("lasmig.txt", b"hej")]), "NoDocuments"),
        "latin1": (zippa([fil("a.xhtml", dok.replace("söner".encode(), "söner".encode("latin-1")))]), "NotUtf8"),
        "xml": (zippa([fil("a.xhtml", dok[:len(dok) // 2])]), "BadXml"),
        "ingenzip": (b"det har ar ingen zip" * 5, "BadZip"),
        "strom": (zippa([("a.xhtml", dok, deflate(dok, 9, zlib.Z_DEFAULT_STRATEGY)[:-40] + b"\xff" * 40, 8)]), "BadZip"),
    }
    lista = [str(paket)]
    for namn, (innehall, _) in trasiga.items():
        (t / f"{namn}.zip").write_bytes(innehall)
        lista.append(str(t / f"{namn}.zip"))
    lista += [str(t / "saknas.zip"), str(paket)]
    (t / "lista.txt").write_text("\n".join(lista) + "\n", encoding="utf-8")
    kod, rapport = records.kor("csv", t / "t.csv", t / "t.fel", t / "t.rapport", str(t / "lista.txt"))
    with (t / "t.fel").open(newline="", encoding="utf-8") as f:
        fel = {r["package"]: r["code"] for r in csv.DictReader(f)}
    vantat = {namn: kod for namn, (_, kod) in trasiga.items()} | {"saknas": "Unreadable"}
    hela = sum(1 for r in records.las_rader(t / "t.csv") if r["package"] == "prov")
    per_kod = dict(collections.Counter(vantat.values()))
    listade = {f["package"]: f["code"] for f in rapport["errors"]["first"]}
    return [
        ("trasiga paket stoppar inte körningen", kod == 1 and rapport["sources"]["with_errors"] == len(vantat)),
        ("varje trasigt paket får sin felkod", fel == vantat),
        ("rapporten räknar felen per kod och visar dem", rapport["errors"]["by_code"] == per_kod and listade == vantat),
        ("paketen före och efter de trasiga är lästa", hela == 2 * 4 * PER_DOKUMENT),
    ]


def prov_stort(t: Path, paket: Path, dok: bytes) -> list[tuple[str, bool]]:
    """Del 6: ett stort paket mellan två små, på 1, 8 och 24 trådar, mot samma dokument som filer.

    Vart fjärde dokument ligger opackat, så att paketet blir större än gränsen för att delas. I summa.zip har ett
    dokument fel kontrollsumma, på båda ställena där den står i paketet."""
    mapp = t / "filer"
    mapp.mkdir()
    filer = []
    for k in range(70):
        namn = f"d{k:03}.xhtml"
        filer.append(fil(namn, dok, metod=0) if k % 4 == 0 else fil(namn, dok))
        (mapp / namn).write_bytes(dok)
    trasig = dok[:len(dok) // 2]
    filer[33] = fil("d033.xhtml", trasig)
    (mapp / "d033.xhtml").write_bytes(trasig)
    stort = zippa(filer + [fil("lasmig.txt", b"hej")])
    summa = struct.pack("<I", zlib.crc32(dok))
    fel_summa = bytearray(stort)
    for plats in (stort.find(b"d050.xhtml") - 16, stort.rfind(b"d050.xhtml") - 30):
        assert bytes(fel_summa[plats:plats + 4]) == summa
        fel_summa[plats] ^= 1
    (t / "stort.zip").write_bytes(stort)
    (t / "summa.zip").write_bytes(bytes(fel_summa))
    (t / "stora.txt").write_text(f"{paket}\n{t / 'stort.zip'}\n{paket}\n{t / 'summa.zip'}\n{paket}\n", encoding="utf-8")
    lika = True
    for form in records.FORMAT:
        for jobb in (1, 8, 24):
            records.kor(form, t / f"s{jobb}.{form}", t / f"s{jobb}.fel", t / f"s{jobb}.rapport", str(t / "stora.txt"), jobb=jobb)
        lika = lika and all((t / f"s1.{andelse}").read_bytes() == (t / f"s{jobb}.{andelse}").read_bytes()
                            for andelse in (form, "fel", "rapport") for jobb in (8, 24))
    records.kor("csv", t / "f.csv", t / "f.fel", t / "f.rapport", str(mapp), jobb=24)
    utan_paket = lambda r: {k: v for k, v in r.items() if k != "package"}
    ur_zip = [r for r in records.las_rader(t / "s24.csv")]
    ur_filer = [utan_paket(r) for r in records.las_rader(t / "f.csv")]
    rapport = json.loads((t / "s24.rapport").read_text(encoding="utf-8"))
    with (t / "s24.fel").open(newline="", encoding="utf-8") as f:
        fel = [(r["package"], r["document"], r["code"]) for r in csv.DictReader(f)]
    i_summa = [utan_paket(r) for r in ur_zip if r["package"] == "summa"]
    return [
        ("ett stort paket ger samma utskrift på 1, 8 och 24 trådar", lika and len(stort) > 4 << 20),
        ("det stora paketets poster är filernas", [utan_paket(r) for r in ur_zip if r["package"] == "stort"] == ur_filer
         and len(ur_filer) == 69 * PER_DOKUMENT),
        ("ett trasigt dokument i det stora paketet ger sin felkod",
         fel == [("stort", "d033.xhtml", "BadXml"), ("summa", "d033.xhtml", "BadXml"), ("summa", "d050.xhtml", "ZipChecksum")]),
        ("dokumenten omkring det trasiga är lästa", i_summa == [r for r in ur_filer if r["document"] != "d050.xhtml"]),
        ("det stora paketet räknas som en källa med fel",
         rapport["sources"] == {"read": 5, "with_errors": 2, "documents": 3 * 4 + 69 + 68}),
        ("paketen före, mellan och efter är lästa", sum(1 for r in ur_zip if r["package"] == "prov") == 3 * 4 * PER_DOKUMENT),
    ]


def main() -> int:
    dok = DOKUMENT.encode("utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        paket = t / "prov.zip"
        paket.write_bytes(zippa([fil("a-opackat-block.xhtml", dok, niva=0), fil("b-fasta.xhtml", dok, strategi=zlib.Z_FIXED),
                                 fil("d-opackad.xhtml", dok, metod=0), fil("c-egna.xhtml", dok), fil("lasmig.txt", b"hej")],
                                fore=b"#!/bin/sh\n" * 7, kommentar=b"en kommentar"))
        utfall = prov_json(t, paket, dok) + prov_rader(t, paket) + (prov_trasiga(t, paket, dok) + prov_tradar(t, paket)
                  + prov_stort(t, paket, dok))
    for namn, ok in utfall:
        if not ok:
            print(f"  FEL: {namn}", file=sys.stderr)
    bra = sum(1 for _, ok in utfall if ok)
    print(f"{bra} av {len(utfall)}")
    return 0 if bra == len(utfall) else 1


if __name__ == "__main__":
    sys.exit(main())
