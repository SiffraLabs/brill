#!/usr/bin/env python3
"""Prov av provsamlingens körning: den ska bli röd när ett fall ger ett annat resultat än det väntade.

    python3 scripts/test_conformance.py [--count 2000]

Tre delar, ingen av dem behöver provsamlingen:
1. Bedömningen får ett eget väntat dokument och svar som skiljer på en sak i taget (ett tal, ett ord, ett faktum,
   ordningen i en tupel, målet, en fotnot, en länk, ett fel som saknas). Varje sådant svar ska underkännas, och det
   rätta godkännas. Ett ogiltigt fall ska underkännas när läsaren ger en annan felkod än den väntade, en kod för
   mycket eller en kod för lite.
2. Läsaren själv läser ett eget litet dokument med två mål, en tupel, ett bråk, uppmärkning, en fortsättning, en
   fotnot och två länkar, och svaret ska vara lika med det väntade dokumentet men inte med ett där ett tal är ändrat.
3. Förstörda dokument (avklippta, bytta byte, trasiga taggar) genom mängdläget: läsaren får svara med fakta eller
   med fel, aldrig krascha eller hänga.
"""
import argparse
import copy
import random
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import conformance

Svar = dict[str, object]

HUVUD = """<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
  xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2010-04-20" xmlns:link="http://www.xbrl.org/2003/linkbase"
  xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xlink="http://www.w3.org/1999/xlink"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
  xmlns:e="http://exempel.se/prov">
<head><title>Prov</title><base href="http://exempel.se/rapport/sida.html"/></head>
<body xml:lang="sv"><div style="display:none"><ix:header>
<ix:hidden><ix:nonNumeric name="e:Dold" contextRef="k1" xsi:nil="true" id="dold"/></ix:hidden>
<ix:references><link:schemaRef xlink:href="prov.xsd" xlink:type="simple"/></ix:references>
<ix:references target="andra"><link:schemaRef xlink:href="prov.xsd" xlink:type="simple"/></ix:references>
<ix:resources>
<xbrli:context id="k1"><xbrli:entity><xbrli:identifier scheme="http://exempel.se">556000-0000</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:unit id="sek"><xbrli:measure>iso4217:SEK</xbrli:measure></xbrli:unit>
<ix:relationship fromRefs="oms" toRefs="n1" order="2"/>
<ix:relationship fromRefs="oms" toRefs="dold" arcrole="http://exempel.se/forklaras-av" linkRole="http://exempel.se/lank"/>
</ix:resources></ix:header></div>
"""
DOKUMENT = HUVUD + """<p>Omsättning <ix:nonFraction name="e:Omsattning" contextRef="k1" unitRef="sek" decimals="-3" scale="3" id="oms"
  format="ixt:numspacecomma" sign="-">1 234,5</ix:nonFraction></p>
<p><ix:nonFraction name="e:Kassa" contextRef="k1" unitRef="sek" decimals="0" target="andra">17</ix:nonFraction></p>
<ix:tuple name="e:Underskrift" tupleID="t1"><ix:nonNumeric name="e:Ort" contextRef="k1" order="2">Vara</ix:nonNumeric>
<ix:nonNumeric name="e:Datum" contextRef="k1" order="1" format="ixt:datelonguk">3 March 2026</ix:nonNumeric></ix:tuple>
<p><ix:fraction name="e:Andel" contextRef="k1" unitRef="sek"><ix:numerator>1</ix:numerator> av
  <ix:denominator format="ixt:numcomma">3,0</ix:denominator></ix:fraction></p>
<p><ix:nonNumeric name="e:Not" contextRef="k1" escape="true" continuedAt="f1">Se <a href="not.html">noten</a>
  <ix:exclude>sidan 4</ix:exclude></ix:nonNumeric></p>
<p><ix:continuation id="f1"> och <b>bilagan</b>.</ix:continuation></p>
<p><ix:footnote id="n1" title="Not 1" footnoteRole="http://exempel.se/not">Utan <i>moms</i>, se <a href="moms.html">här</a>.</ix:footnote></p>
</body></html>
"""
VANTAT = """<?xml version="1.0"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:link="http://www.xbrl.org/2003/linkbase"
  xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xmlns:iso4217="http://www.xbrl.org/2003/iso4217" xmlns:e="http://exempel.se/prov">
<link:schemaRef xlink:href="prov.xsd" xlink:type="simple"/>
<e:Dold contextRef="k1" xsi:nil="true" id="dold"/>
<e:Omsattning contextRef="k1" unitRef="sek" decimals="-3" id="oms">-1234500</e:Omsattning>
<e:Underskrift><e:Datum contextRef="k1">2026-03-03</e:Datum><e:Ort contextRef="k1">Vara</e:Ort></e:Underskrift>
<e:Andel contextRef="k1" unitRef="sek"><xbrli:numerator>1</xbrli:numerator><xbrli:denominator>3</xbrli:denominator></e:Andel>
<e:Not contextRef="k1">Se &lt;a xmlns="http://www.w3.org/1999/xhtml" href="http://exempel.se/rapport/not.html"&gt;noten&lt;/a&gt;
   och &lt;b xmlns="http://www.w3.org/1999/xhtml"&gt;bilagan&lt;/b&gt;.</e:Not>
<xbrli:context id="k1"><xbrli:entity><xbrli:identifier scheme="http://exempel.se">556000-0000</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:unit id="sek"><xbrli:measure>iso4217:SEK</xbrli:measure></xbrli:unit>
<link:footnoteLink xlink:type="extended" xlink:role="http://www.xbrl.org/2003/role/link">
<link:loc xlink:type="locator" xlink:href="#oms" xlink:label="faktum"/>
<link:footnoteArc xlink:type="arc" xlink:from="faktum" xlink:to="not" order="2.0"
  xlink:arcrole="http://www.xbrl.org/2003/arcrole/fact-footnote"/>
<link:footnote xlink:type="resource" xlink:label="not" xlink:role="http://exempel.se/not" xlink:title="Not 1" xml:lang="sv"
  id="n1">Utan <i xmlns="http://www.w3.org/1999/xhtml">moms</i>, se
  <a xmlns="http://www.w3.org/1999/xhtml" href="http://exempel.se/rapport/moms.html">här</a>.</link:footnote>
</link:footnoteLink>
<link:footnoteLink xlink:type="extended" xlink:role="http://exempel.se/lank">
<link:loc xlink:type="locator" xlink:href="#oms" xlink:label="faktum"/>
<link:loc xlink:type="locator" xlink:href="#dold" xlink:label="forklaring"/>
<link:footnoteArc xlink:type="arc" xlink:from="faktum" xlink:to="forklaring" xlink:arcrole="http://exempel.se/forklaras-av"/>
</link:footnoteLink>
</xbrli:xbrl>
"""
VANTAT_ANDRA = """<?xml version="1.0"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
  xmlns:e="http://exempel.se/prov">
<e:Kassa contextRef="k1" unitRef="sek" decimals="0">17</e:Kassa>
<xbrli:context id="k1"><xbrli:entity><xbrli:identifier scheme="http://exempel.se">556000-0000</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:unit id="sek"><xbrli:measure>iso4217:SEK</xbrli:measure></xbrli:unit>
</xbrli:xbrl>
"""
SAKNAD_FORTSATTNING = DOKUMENT.replace('<p><ix:continuation id="f1"> och <b>bilagan</b>.</ix:continuation></p>', "")


def _mal(svar: Svar, mal: str | None) -> list[dict[str, object]]:
    """Faktalistan för ett mål i läsarens svar: den som ändringarna skriver i."""
    alla = svar["mal"]
    assert isinstance(alla, list)
    for m in alla:
        if m["mal"] == mal:
            return m["fakta"]
    raise KeyError(mal)


def _faktum(svar: Svar, mal: str | None, namn: str) -> dict[str, object]:
    for f in _mal(svar, mal):
        if str(f["namn"]).endswith("}" + namn):
            return f
    raise KeyError(namn)


def _steg(plats: object, steg: str | int) -> object:
    if isinstance(plats, dict) and isinstance(steg, str):
        return plats[steg]
    if isinstance(plats, list) and isinstance(steg, int):
        return plats[steg]
    raise KeyError(steg)


def _satt(namn: str, vag: list[str | int], varde: object) -> Callable[[Svar], None]:
    """En ändring som sätter ett värde djupt i ett faktum i målet utan namn."""
    def andra(svar: Svar) -> None:
        plats: object = _faktum(svar, None, namn)
        for steg in vag[:-1]:
            plats = _steg(plats, steg)
        sist = vag[-1]
        if isinstance(plats, dict) and isinstance(sist, str):
            plats[sist] = varde
        elif isinstance(plats, list) and isinstance(sist, int):
            plats[sist] = varde
        else:
            raise KeyError(sist)
    return andra


def _byt_i_not(gammalt: str, nytt: str) -> Callable[[Svar], None]:
    def andra(svar: Svar) -> None:
        f = _faktum(svar, None, "Not")
        f["varde"] = str(f["varde"]).replace(gammalt, nytt)
    return andra


def _vand_tupeln(svar: Svar) -> None:
    barn = _faktum(svar, None, "Underskrift")["barn"]
    assert isinstance(barn, list)
    barn.reverse()


def _utan_nil(svar: Svar) -> None:
    del _faktum(svar, None, "Dold")["nil"]


def _utan_andel(svar: Svar) -> None:
    fakta = _mal(svar, None)
    fakta[:] = [f for f in fakta if not str(f["namn"]).endswith("}Andel")]


def _dubbel_omsattning(svar: Svar) -> None:
    _mal(svar, None).append(copy.deepcopy(_faktum(svar, None, "Omsattning")))


def _kassan_i_fel_mal(svar: Svar) -> None:
    flytt = _faktum(svar, "andra", "Kassa")
    _mal(svar, "andra").remove(flytt)
    _mal(svar, None).append(flytt)


def _utan_andra_malet(svar: Svar) -> None:
    alla = svar["mal"]
    assert isinstance(alla, list)
    alla[:] = [m for m in alla if m["mal"] != "andra"]


def _med_fel(svar: Svar) -> None:
    svar["fel"] = [{"kod": "DanglingContinuation"}]


def _i_malet(nyckel: str, nr: int, falt: str, varde: object) -> Callable[[Svar], None]:
    """En ändring av en länk eller en fotnot i målet utan namn."""
    def andra(svar: Svar) -> None:
        alla = svar["mal"]
        assert isinstance(alla, list)
        for m in alla:
            if m["mal"] is None:
                if varde is None:
                    del m[nyckel][nr][falt]
                else:
                    m[nyckel][nr][falt] = varde
    return andra


def _utan_lank(svar: Svar) -> None:
    alla = svar["mal"]
    assert isinstance(alla, list)
    for m in alla:
        if m["mal"] is None:
            del m["lankar"][1]


ANDRINGAR: list[tuple[str, Callable[[Svar], None]]] = [
    ("ett tal är ändrat", _satt("Omsattning", ["tal"], "-1234501")),
    ("noggrannheten är ändrad", _satt("Omsattning", ["decimaler"], "0")),
    ("enheten är en annan", _satt("Omsattning", ["enhet", "tal"], ["{http://www.xbrl.org/2003/iso4217}EUR"])),
    ("perioden är en annan", _satt("Omsattning", ["kontext", "period", "till"], "2025-12-30")),
    ("företaget är ett annat", _satt("Omsattning", ["kontext", "foretag", 1], "556000-0001")),
    ("ett ord i en text är ändrat", _satt("Underskrift", ["barn", 1, "varde"], "Skara")),
    ("tupelns barn står i fel ordning", _vand_tupeln),
    ("bråkets nämnare är ändrad", _satt("Andel", ["brak", "namnare"], "4")),
    ("en adress i uppmärkningen är inte fullständig", _byt_i_not("rapport/not.html", "not.html")),
    ("det uteslutna står kvar", _byt_i_not("</a>", "</a> sidan 4")),
    ("nil har fallit bort", _utan_nil),
    ("ett faktum saknas", _utan_andel),
    ("ett faktum har tillkommit", _dubbel_omsattning),
    ("ett faktum ligger i fel mål", _kassan_i_fel_mal),
    ("ett mål saknas", _utan_andra_malet),
    ("läsaren anmäler fel på ett giltigt fall", _med_fel),
    ("ett ord i en fotnot är ändrat", _i_malet("fotnoter", 0, "varde", "Med moms")),
    ("en adress i en fotnot är inte fullständig", _i_malet(
        "fotnoter", 0, "varde", 'Utan <i xmlns="http://www.w3.org/1999/xhtml">moms</i>, se '
        '<a xmlns="http://www.w3.org/1999/xhtml" href="moms.html">här</a>.')),
    ("fotnotens språk är ett annat", _i_malet("fotnoter", 0, "sprak", "en")),
    ("fotnotens roll är en annan", _i_malet("fotnoter", 0, "roll", "http://www.xbrl.org/2003/role/footnote")),
    ("fotnotens rubrik saknas", _i_malet("fotnoter", 0, "titel", None)),
    ("länkens ordning är en annan", _i_malet("lankar", 0, "ordning", "3")),
    ("länkens bågroll är en annan", _i_malet("lankar", 1, "bagroll", "http://www.xbrl.org/2003/arcrole/fact-footnote")),
    ("länkens länkroll är en annan", _i_malet("lankar", 1, "lankroll", "http://www.xbrl.org/2003/role/link")),
    ("länken går från ett annat faktum", _i_malet("lankar", 0, "fran", ["dold"])),
    ("länken går till ett faktum som inte finns", _i_malet("lankar", 1, "till", ["borta"])),
    ("en länk saknas", _utan_lank),
]

LIKA = {("xbrl.core.xml.SchemaValidationError.cvc-complex-type_4", "AttributeMissing")}
KODPROV: list[tuple[str, list[str], list[str], list[str], bool]] = [
    ("samma kod", ["DanglingContinuation"], ["DanglingContinuation"], [], True),
    ("en annan kod", ["DanglingContinuation"], ["UnreferencedContinuation"], [], False),
    ("den väntade koden och en till", ["DanglingContinuation"], ["DanglingContinuation", "DuplicateId"], [], False),
    ("den väntade koden och ett följdfel som står i tabellen", ["DanglingContinuation"],
     ["DanglingContinuation", "DuplicateId"], ["DuplicateId"], True),
    ("bara den ena av två väntade koder", ["DuplicateId", "TupleCycle"], ["TupleCycle"], [], False),
    ("läsarens namn på samma regel, ur tabellen", ["xbrl.core.xml.SchemaValidationError.cvc-complex-type_4"],
     ["AttributeMissing"], [], True),
    ("läsarens namn på en annan regel", ["xbrl.core.xml.SchemaValidationError.cvc-complex-type_3_2_2"],
     ["AttributeMissing"], [], False),
    ("inget fel alls", ["DanglingContinuation"], [], [], False),
    ("ett fel utan kod", ["DanglingContinuation"], ["utan kod"], [], False),
]

BYTESORD = [b"ix:nonFraction", b"ix:nonNumeric", b"ix:tuple", b"ix:fraction", b"ix:continuation", b"ix:exclude",
            b"ix:numerator", b"ix:denominator", b"ix:header", b"ix:resources", b"xbrli:context", b"continuedAt",
            b"contextRef", b"escape", b"target", b"tupleID", b"order", b"scale", b"href", b"id="]
SKRAP = [b"<", b">", b"&", b"'", b'"', b"</", b"<![CDATA[", b"<!--", b"\x00"]
SKALOR = [10**9, -10**9, 401, -401, 2**31]


def _bytta_byte(b: bytes, r: random.Random) -> bytes:
    ut = bytearray(b)
    for _ in range(r.randrange(1, 20)):
        ut[r.randrange(len(ut))] = r.randrange(256)
    return bytes(ut)


def forstor(b: bytes, r: random.Random) -> bytes:
    """Ett dokument med ett slumpat fel av sju slag: avklippt, skräp instucket, ett ix-ord bytt mot ett annat, ett
    stycke borta, ett stycke upprepat, en orimlig skala eller bytta byte."""
    i, j = r.randrange(len(b)), r.randrange(len(b))
    slut = min(len(b), i + r.randrange(1, 400))
    slag = [
        lambda: b[:i],
        lambda: b[:i] + r.choice(SKRAP) + b[i:],
        lambda: b.replace(r.choice(BYTESORD), r.choice(BYTESORD), r.randrange(1, 3)),
        lambda: b[:min(i, j)] + b[max(i, j):],
        lambda: b[:i] + b[i:slut] * r.randrange(2, 4) + b[slut:],
        lambda: b.replace(b'scale="3"', b'scale="' + str(r.choice(SKALOR)).encode() + b'"'),
        lambda: _bytta_byte(b, r),
    ]
    return r.choice(slag)()


def _slutkod(dokument: list[Path], ut: Path) -> int | None:
    """Läsarens slutkod i mängdläget, eller None när den hängde."""
    try:
        return subprocess.run([str(conformance.LASARE), "set", str(ut), "prov", *map(str, dokument)],
                              capture_output=True, timeout=5).returncode
    except subprocess.TimeoutExpired:
        return None


def forstorda(rot: Path, antal: int, fro: int) -> tuple[int, int, int]:
    """Kör förstörda dokument genom mängdläget, vart fjärde som en mängd med två dokument så att också reglerna
    mellan dokument möts. Ger (lästes ändå, gav fel, kraschade eller hängde)."""
    r = random.Random(fro)
    kalla = DOKUMENT.encode("utf-8")
    utfall = {0: 0, 1: 0}
    daliga = 0
    fil = rot / "trasigt.html"
    for nr in range(antal):
        b = kalla
        for _ in range(r.randrange(1, 4)):
            b = forstor(b, r) or b"<"
        fil.write_bytes(b)
        kod = _slutkod([fil] + ([rot / "ogiltigt.html"] if nr % 4 == 0 else []), rot / "ut.json")
        if kod in (0, 1):
            utfall[kod] += 1
            continue
        daliga += 1
        if daliga <= 5:
            spar = conformance.ROT / "data" / "malformed"
            spar.mkdir(parents=True, exist_ok=True)
            (spar / f"mangd-{nr}.html").write_bytes(b)
            print(f"  fall {nr}: {kod} (sparat i data/malformed/mangd-{nr}.html)", file=sys.stderr)
    return utfall[0], utfall[1], daliga


class Raknare:
    """Räknar proven och skriver en rad per prov."""

    def __init__(self) -> None:
        self.antal = 0
        self.fel = 0

    def prov(self, namn: str, ok: bool, mer: str = "") -> None:
        self.antal += 1
        self.fel += not ok
        print(("ok  " if ok else "FEL ") + namn + ("" if ok or not mer else ": " + mer))


def prova_lasaren(rot: Path, r: Raknare) -> None:
    """Läsaren själv mot det egna väntade dokumentet, och sedan bedömningen: en ändring i taget av det rätta svaret."""
    (rot / "in.html").write_text(DOKUMENT, encoding="utf-8")
    (rot / "ogiltigt.html").write_text(SAKNAD_FORTSATTNING, encoding="utf-8")
    (rot / "v1.xml").write_text(VANTAT, encoding="utf-8")
    (rot / "v2.xml").write_text(VANTAT_ANDRA, encoding="utf-8")
    (rot / "v1-andrat.xml").write_text(VANTAT.replace("-1234500", "-1234000"), encoding="utf-8")
    andra_malet: tuple[str | None, conformance.Dokument] = ("andra", conformance.Dokument(rot / "v2.xml"))
    vantat: conformance.Vantat = [(None, conformance.Dokument(rot / "v1.xml")), andra_malet]
    andrat: conformance.Vantat = [(None, conformance.Dokument(rot / "v1-andrat.xml")), andra_malet]

    svar = conformance.kor([rot / "in.html"], rot / "ut.json")
    skillnad = conformance.bedom(True, svar, vantat)
    r.prov("läsaren ger det väntade på det egna dokumentet", skillnad == "", skillnad)
    r.prov("samma svar underkänns mot ett väntat dokument med ett ändrat tal", conformance.bedom(True, svar, andrat) != "")
    ogiltigt = conformance.kor([rot / "ogiltigt.html"], rot / "ut.json")
    kod = ["DanglingContinuation"]
    skillnad_ogiltigt = conformance.bedom(False, ogiltigt, [], kod)
    r.prov("läsaren ger koden DanglingContinuation på en fortsättning som inte finns", skillnad_ogiltigt == "",
           skillnad_ogiltigt)
    r.prov("samma svar underkänns när en annan felkod väntas", conformance.bedom(False, ogiltigt, [], ["TupleCycle"]) != "")
    r.prov("ett ogiltigt fall utan väntad felkod underkänns", conformance.bedom(False, ogiltigt, []) != "")
    r.prov("ett svar utan fel underkänns på ett fall som ska vara ogiltigt", conformance.bedom(False, svar, [], kod) != "")
    r.prov("en läsare som kraschat underkänns på ett giltigt fall", conformance.bedom(True, None, vantat) != "")
    r.prov("en läsare som kraschat underkänns också på ett ogiltigt fall", conformance.bedom(False, None, [], kod) != "")
    for namn, vantade, fick, foljdfel, igenom in KODPROV:
        utfall = conformance.bedom_koder(vantade, fick, LIKA, foljdfel)[0]
        r.prov(("godkänt" if igenom else "underkänt") + " när läsaren ger " + namn, (utfall == "") == igenom, utfall)
    if svar is None or skillnad:
        r.prov("bedömningen kunde inte provas utan ett rätt svar", False)
        return
    for namn, andra in ANDRINGAR:
        kopia = copy.deepcopy(svar)
        andra(kopia)
        r.prov("underkänt när " + namn, conformance.bedom(True, kopia, vantat) != "")
    kopia = copy.deepcopy(svar)
    _satt("Omsattning", ["tal"], "-1234500.00")(kopia)
    r.prov("samma tal skrivet med decimaler är lika", conformance.bedom(True, kopia, vantat) == "")


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--count", type=int, default=2000, help="hur många förstörda dokument som provas")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    r = Raknare()
    with tempfile.TemporaryDirectory() as t:
        rot = Path(t)
        prova_lasaren(rot, r)
        lastes, gav_fel, daliga = forstorda(rot, a.count, a.seed)
        r.prov(f"{a.count} förstörda dokument i mängdläget: {lastes} lästes ändå, {gav_fel} gav fel, "
               f"{daliga} kraschade eller hängde", daliga == 0)
    print(f"{r.antal - r.fel} av {r.antal}")
    return 1 if r.fel else 0


if __name__ == "__main__":
    sys.exit(main())
