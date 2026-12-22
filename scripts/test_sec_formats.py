#!/usr/bin/env python3
"""Prövar läsarens SEC-format (ixt-sec) mot SEC:s egna provfall och mot Arelle med SEC:s tillägg.

    python3 scripts/test_sec_formats.py                    # läsaren mot provfallen och expected/sec-format-tests.txt
    .venv/bin/python scripts/test_sec_formats.py --create  # skriver expected/sec-format-tests.txt på nytt, med Arelles svar

Två domare:

1. SEC:s egna provfall (transform/conf/tests.xml i tillägget EDGAR, hämtad i en bestämd version och kontrollerad
   mot sha256 av scripts/sec_formats.py): varje giltig text ska ge provfallets värde, varje ogiltig ska nekas.
2. Tilläggets funktioner själva, de Arelle kör när tillägget är laddat. Svaren står i expected/sec-format-tests.txt,
   en rad per text: format, text och värdet eller FEL. Texterna är provfallens egna och texter slumpade ur
   tilläggets mönster med ett fast frö: varje land, delstat och börs minst en gång, tal och löptider i ord, tal med
   många siffror (där flyttalens avrundning avgör) och nästan giltiga texter.

Läsaren ska ge samma svar på varje rad. Provet prövar också sig självt (ett ändrat värde i facit ska upptäckas),
och sist får läsaren texter skrivna för att ta tid: den får svara med ett värde eller ett fel, aldrig krascha
eller hänga.
"""
import argparse
import collections
import html
import importlib
import importlib.util
import json
import random
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

import sec_formats

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"
FACIT = ROT / "expected" / "sec-format-tests.txt"
PROVFALL = "{http://xbrl.org/2011/conformance-rendering/transforms}"
TECKEN = list("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .,-'()_") + [
    "\u00a0", "\t", "\n", "\u2011", "\u2013", "\u2610", "\u2611", "\u2612", "é", "É", "ñ", "ü", "’", "²", "\u3000"]
ANTAL = {"numwordsen": 400, "durwordsen": 400, "datequarterend": 300, "entityfilercategoryen": 40,
         "boolballotbox": 30, "yesnoballotbox": 30}
TAL = ["0", "1", "0.5", ".5", "5.", "1.1", "2.3", "0.7", "1.05", "0.25", "0.999999999999999999", "0.9999999999999999",
       "0.99999999999999994", "0.99999999999999995", "1.4999999999999999", "2.675", "0.1", "0.2", "0.3", "-0", "-0.0",
       "-1.5", "+2.5", "  3.25  ", "\n4.75\t", "12345678901234567890", "123456789012345678901234567890.123",
       "9007199254740993", "9007199254740992.5", "4503599627370496.5", "4503599627370497.5", "0.000000000000000000001",
       "1" + "0" * 308, "1" + "0" * 309, "17976931348623157" + "0" * 292, "17976931348623159" + "0" * 292,
       "25685616212318796" + "0" * 291, "0." + "0" * 400 + "1", "0.0833333333333333", "0.0833333333333334",
       "0.083333333333333329", "1.9999999999999998", "1.99999999999999989", "0.142857142857142857", "1e5", "1,5", "",
       " ", "0x10", "٣", "1.2.3", "--1", "1 000", "0.032854209445585215", "0.0328542094455852", "0.98562628336755647",
       "11.999999999999999", "11.9999999999999999", "0.041666666666666664", "0.04166666666666667", "0.9583333333333334"]
ELAKA = [
    ("numwordsen", "one " + "hundred " * 300000),
    ("numwordsen", "nine hundred ninety nine " * 100000 + "thousand"),
    ("durwordsen", "one year " + "x" * 2000000),
    ("durwordsen", "1" * 1000000 + " years"),
    ("datequarterend", "first" + " " * 1000000 + "quarter 2020"),
    ("datequarterend", "2020 first " + "9a" * 500000),
    ("countrynameen", "The Republic Of " * 200000 + "Argentina"),
    ("exchnameen", "The " + "NASDAQ " * 300000),
    ("duryear", "1" * 1000000 + ".5"),
    ("durweek", "0." + "9" * 3000000),
    ("durday", "9" * 3999 + ".5"),
    ("boolballotbox", "\u2610" * 1000000),
    ("stateprovnameen", "New" + "\u00a0" * 1000000 + "York"),
    ("entityfilercategoryen", "Non" + "-" * 1000000 + "Accelerated Filer"),
]


def tillaggets_funktioner() -> dict[str, Callable[[str], str]]:
    """Tilläggets funktioner efter formatets namn. Körs med Python ur projektets .venv, där Arelle finns."""
    sec_formats.las_fil("__init__.py")
    sec_formats.las_fil("text2num.py")
    spec = importlib.util.spec_from_file_location("sec_transform", sec_formats.MAPP / "__init__.py",
                                                  submodule_search_locations=[str(sec_formats.MAPP)])
    assert spec is not None and spec.loader is not None
    modul = importlib.util.module_from_spec(spec)
    sys.modules["sec_transform"] = modul
    spec.loader.exec_module(modul)
    tabell: dict[object, Callable[[str], str]] = {}
    modul.loadSECtransforms(tabell)
    return {str(q).rpartition(":")[2]: f for q, f in tabell.items()}


def _attribut(tagg: str, namn: str) -> str:
    """Attributets värde som en XML-tolk ger det: entiteterna utbytta, och radbyten och tabbar som blanksteg."""
    m = re.search(rf"""\s{namn}\s*=\s*(?:"([^"]*)"|'([^']*)')""", tagg)
    if m is None:
        return ""
    return html.unescape(re.sub(r"[\t\n\r]", " ", m.group(1) if m.group(1) is not None else m.group(2)))


def provfall() -> list[tuple[str, str, str]]:
    """SEC:s egna provfall som (format, text, värdet eller FEL). Filen är kontrollerad mot sha256 och läses med
    mönster, så att också projektets .venv kan läsa den; provfall_xml läser samma fil med en XML-tolk, och provet
    är rött om de två inte ger samma fall."""
    ut = []
    kalla = re.sub(r"<!--.*?-->", "", sec_formats.las_fil("conf/tests.xml"), flags=re.S)
    for t in re.finditer(r"<transform\b([^>]*)>(.*?)</transform>", kalla, re.S):
        namn = _attribut(t.group(1), "name").partition(":")[2]
        for v in re.finditer(r"<variation\b([^>]*?)/?>", t.group(2), re.S):
            giltig = _attribut(v.group(1), "result") == "valid"
            ut.append((namn, _attribut(v.group(1), "input"), _attribut(v.group(1), "output") if giltig else "FEL"))
    return ut


def provfall_xml() -> list[tuple[str, str, str]]:
    """Samma provfall lästa med en XML-tolk."""
    tolk = importlib.import_module("defusedxml.ElementTree")
    rot = tolk.fromstring(sec_formats.las_fil("conf/tests.xml").encode("utf-8"))
    ut = []
    for t in rot.iter(PROVFALL + "transform"):
        namn = t.get("name", "").partition(":")[2]
        for v in t.iter(PROVFALL + "variation"):
            ut.append((namn, v.get("input", ""), v.get("output", "") if v.get("result") == "valid" else "FEL"))
    return ut


def _atomens_slut(monster: str, i: int) -> int:
    """Platsen efter ledet som börjar på plats i: en grupp, en klass, ett tecken med omvänt snedstreck eller ett tecken."""
    c = monster[i]
    if c == "[":
        return monster.index("]", i + 2) + 1
    if c == "\\":
        return i + (6 if monster[i + 1] == "u" else 2)
    if c != "(":
        return i + 1
    djup, i_klass, j = 0, False, i
    while True:
        d = monster[j]
        if d == "\\":
            j += 1
        elif i_klass:
            i_klass = d != "]"
        elif d == "[":
            i_klass = True
        elif d == "(":
            djup += 1
        elif d == ")":
            djup -= 1
            if djup == 0:
                return j + 1
        j += 1


def _upprepning(monster: str, j: int) -> tuple[int, int, int]:
    """Hur många gånger ledet före plats j står, minst och högst, och platsen efter upprepningens tecken."""
    if j < len(monster) and monster[j] in "?*+":
        lagst, hogst = {"?": (0, 1), "*": (0, 2), "+": (1, 2)}[monster[j]]
        return lagst, hogst, j + 1
    if j < len(monster) and monster[j] == "{":
        slut = monster.index("}", j)
        delar = monster[j + 1:slut].split(",")
        return int(delar[0]), int(delar[-1] or int(delar[0]) + 2), slut + 1
    return 1, 1, j


def _slumpat_led(atom: str, r: random.Random) -> str:
    """En text som följer ett led i mönstret."""
    if atom.startswith("("):
        inre = atom[3:-1] if atom.startswith("(?:") else atom[1:-1]
        return slumpa(r.choice(sec_formats.toppalternativ("(" + inre + ")")), r)
    if atom == "\\s":
        return r.choice([" ", " ", " ", " ", "  ", "\u00a0", "\n", "\t"])
    if atom == "\\w":
        return r.choice("aQ7_é")
    if atom == ".":
        return r.choice("(x) ")
    if atom.startswith("[") or atom.startswith("\\u"):
        kandidater = [t for t in TECKEN if re.fullmatch(atom, t)]
        return r.choice(kandidater) if kandidater else ""
    return atom[-1]


def slumpa(monster: str, r: random.Random) -> str:
    """En text som följer ett av tilläggets mönster (Pythons regex), slumpad led för led."""
    delar = sec_formats.toppalternativ("(" + monster + ")")
    if len(delar) > 1:
        return slumpa(r.choice(delar), r)
    ut = ""
    i = 0
    while i < len(monster):
        j = _atomens_slut(monster, i)
        atom = monster[i:j]
        lagst, hogst, i = _upprepning(monster, j)
        if atom in "^$" or atom.startswith("(?!"):
            continue
        for _ in range(r.randint(lagst, hogst)):
            ut += _slumpat_led(atom, r)
    return ut


def stor(text: str, r: random.Random) -> str:
    """Texten med ett litet fel eller en liten ändring: ett tecken borta, ett till, ett annat eller två bytta."""
    if not text:
        return r.choice(TECKEN)
    i = r.randrange(len(text))
    t = r.choice(TECKEN)
    return r.choice([text[:i] + text[i + 1:], text[:i] + t + text[i:], text[:i] + t + text[i + 1:],
                     text[:i] + text[i:i + 2][::-1] + text[i + 2:], text + t, t + text, text.upper(), text.lower()])


def texter() -> list[tuple[str, str]]:
    """Provtexterna som (format, text): provfallens, och slumpade ur mönstren. Samma varje gång."""
    monster = sec_formats.kallans_varden()[0]
    ut: dict[tuple[str, str], None] = {(namn, text): None for namn, text, _ in provfall()}
    for namn, (slag, monsternamn, _) in sorted(sec_formats.RECEPT.items()):
        r = random.Random(f"sec {namn}")
        egna: dict[str, None] = {}
        if slag == 5:
            egna = dict.fromkeys(["", "x", "0", "INF", "not a number"])
        elif slag == 3:
            egna = dict.fromkeys(TAL)
            while len(egna) < len(TAL) + 250:
                siffror = "".join(r.choice("0123456789") for _ in range(r.choice([1, 1, 2, 3, 5, 9, 16, 17, 18, 19, 25])))
                plats = r.randrange(len(siffror) + 1)
                egna[r.choice(["", "", "", "-", "+"]) + siffror[:plats] + r.choice([".", ".", ""]) + siffror[plats:]] = None
        else:
            m = monster[monsternamn]
            if slag == 2:
                for alternativ in sec_formats.toppalternativ(m):
                    egna[slumpa(alternativ, r)] = None
                    egna[slumpa(alternativ, r)] = None
            mal = len(egna) + ANTAL.get(namn, 120)
            forsok = 0
            while len(egna) < mal and forsok < mal * 20:
                forsok += 1
                text = slumpa(m, r)
                if forsok % 3 == 0:
                    text = stor(text, r)
                egna[text] = None
        for text in egna:
            ut[(namn, text.replace("\r", " "))] = None
    return list(ut)


def las_facit() -> list[tuple[str, str, str]]:
    ut = []
    for rad in FACIT.read_text(encoding="utf-8").splitlines():
        if rad and not rad.startswith("#"):
            namn, text, varde = rad.split("\t")
            ut.append((namn, json.loads(text), json.loads(varde) if varde != "FEL" else "FEL"))
    return ut


def skapa() -> int:
    """Skriver expected/sec-format-tests.txt med tilläggets svar."""
    funktioner = tillaggets_funktioner()
    nekar = (importlib.import_module("arelle.formula.XPathContext").FunctionArgType, NameError, ArithmeticError, TypeError)
    rader = ["# Provtexter för SEC:s format (ixt-sec) med svaren från SEC:s tillägg till Arelle (EDGAR/transform, version",
             f"# {sec_formats.VERSION}). Skrivs av scripts/test_sec_formats.py --create: format, texten och",
             "# värdet (json) eller FEL. Ändra inte för hand."]
    alla = texter()
    for namn, text in alla:
        try:
            varde = json.dumps(funktioner[namn](text), ensure_ascii=False)
        except nekar:
            varde = "FEL"
        rader.append(f"{namn}\t{json.dumps(text, ensure_ascii=False)}\t{varde}")
    FACIT.write_text("\n".join(rader) + "\n", encoding="utf-8")
    print(f"{FACIT.name}: {len(alla)} texter med tilläggets svar")
    return 0


def dokument(rader: list[tuple[int, str, str]]) -> str:
    """Ett dokument med en text per faktum. Faktumets namn är radens nummer."""
    fakta = "\n".join(f'<p><ix:nonNumeric name="e:v{k}" contextRef="k" format="ixt-sec:{namn}">'
                      f'{escape(text).replace(chr(13), "&#13;")}</ix:nonNumeric></p>' for k, namn, text in rader)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
  xmlns:ixt-sec="{sec_formats.NAMNRYMD}" xmlns:link="http://www.xbrl.org/2003/linkbase"
  xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:e="http://exempel.se/prov">
<head><title>Format</title></head><body><div style="display:none"><ix:header>
<ix:references><link:schemaRef xlink:href="prov.xsd" xlink:type="simple"/></ix:references>
<ix:resources><xbrli:context id="k"><xbrli:entity><xbrli:identifier scheme="http://exempel.se">1</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context></ix:resources></ix:header></div>
{fakta}
</body></html>
"""


def kor(mapp: Path, rader: list[tuple[int, str, str]]) -> dict[str, object]:
    (mapp / "in.html").write_text(dokument(rader), encoding="utf-8")
    ut = mapp / "ut.json"
    ut.unlink(missing_ok=True)
    svar = subprocess.run([str(LASARE), "set", str(ut), "format", str(mapp / "in.html")], capture_output=True, timeout=300)
    if svar.returncode not in (0, 1) or not ut.exists():
        raise SystemExit(f"läsaren gav slutkod {svar.returncode} på formatprovet: {svar.stderr.decode('utf-8', 'replace')[:300]}")
    last = json.loads(ut.read_text(encoding="utf-8"))
    assert isinstance(last, dict)
    return last


def lasarens_svar(rader: list[tuple[str, str]]) -> list[str]:
    """Läsarens svar på varje rad: värdet som json, FEL när den nekar texten, eller felkoden vid annat fel.
    Ett fel fäller hela dokumentet, så först tas de nekade texterna reda på och sedan läses resten om."""
    svar = [""] * len(rader)
    with tempfile.TemporaryDirectory() as t:
        kvar = [(k, namn, text) for k, (namn, text) in enumerate(rader)]
        fel = kor(Path(t), kvar).get("errors")
        for f in fel if isinstance(fel, list) else []:
            om = str(f["message"])
            if "}v" not in om:
                raise SystemExit(f"läsaren anmälde ett fel som inte hör till en text: {f}")
            k = int(om.rpartition("}v")[2].split(":")[0])
            svar[k] = "FEL" if f["code"] == "InvalidDataType" else str(f["code"])
        kvar = [x for x in kvar if svar[x[0]] == ""]
        sist = kor(Path(t), kvar)
        if sist.get("errors"):
            raise SystemExit(f"läsaren anmälde fel också utan de nekade texterna: {str(sist.get('errors'))[:300]}")
        mal = sist["targets"]
        assert isinstance(mal, list)
        for f in mal[0]["facts"]:
            svar[int(str(f["name"]).rpartition("}v")[2])] = json.dumps(f["text"], ensure_ascii=False)
    return svar


def bedom(vantat: list[str], fick: list[str], rader: list[tuple[str, str]], vad: str) -> list[str]:
    return [f"{vad}, {namn}, {text[:80]!r}: läsaren gav {f[:80]}, väntat {v[:80]}"
            for (namn, text), v, f in zip(rader, vantat, fick, strict=True) if v != f]


def elaka() -> int:
    """Hur många av de elaka texterna som får läsaren att krascha eller hänga. Ett värde eller ett fel är båda rätt."""
    daliga = 0
    with tempfile.TemporaryDirectory() as t:
        for namn, text in ELAKA:
            (Path(t) / "in.html").write_text(dokument([(0, namn, text)]), encoding="utf-8")
            try:
                kod = subprocess.run([str(LASARE), "set", str(Path(t) / "ut.json"), "elak", str(Path(t) / "in.html")],
                                     capture_output=True, timeout=30).returncode
            except subprocess.TimeoutExpired:
                kod = -1
            if kod not in (0, 1):
                print(f"  {namn}, {len(text)} tecken: läsaren {'hängde' if kod == -1 else 'kraschade'}")
                daliga += 1
    return daliga


def som_json(varde: str) -> str:
    return varde if varde == "FEL" else json.dumps(varde, ensure_ascii=False)


def prova(visa: int = 15) -> dict[str, object]:
    """Kör provet och ger talen, med nyckeln passed som säger om allt gick igenom."""
    facit = las_facit()
    if texter() != [r[:2] for r in facit]:
        print(f"{FACIT.name} har inte de texter skriptet slumpar: kör .venv/bin/python scripts/test_sec_formats.py --create")
        return {"passed": False}
    egna = provfall()
    if egna != provfall_xml():
        print("SEC:s provfall blir inte desamma lästa med mönster som med en XML-tolk")
        return {"passed": False}
    rader = [r[:2] for r in facit] + [r[:2] for r in egna]
    svar = lasarens_svar(rader)
    vantat = [som_json(r[2]) for r in facit]
    fel = bedom(vantat, svar[:len(facit)], rader[:len(facit)], "mot tillägget")
    fel_egna = bedom([som_json(r[2]) for r in egna], svar[len(facit):], rader[len(facit):], "SEC:s provfall")
    for rad in (fel + fel_egna)[:visa]:
        print("  " + rad)
    sjalv = 0
    giltig = next(k for k, v in enumerate(vantat) if v != "FEL" and svar[k] == v)
    nekad = next(k for k, v in enumerate(vantat) if v == "FEL" and svar[k] == v)
    for k, nytt in ((giltig, json.dumps("X")), (nekad, json.dumps("US")), (giltig, "FEL")):
        andrat = list(vantat)
        andrat[k] = nytt
        if len(bedom(andrat, svar[:len(facit)], rader[:len(facit)], "")) != len(fel) + 1:
            print(f"  provet upptäckte inte att facit ändrats på rad {k}")
            sjalv += 1
    daliga = elaka()
    per = collections.Counter(r[0] for r in facit)
    nekade = sum(v == "FEL" for v in vantat)
    print(f"SEC:s format: {len(facit) - len(fel)} av {len(facit)} texter som tillägget ({nekade} nekas, {len(per)} format), "
          f"{len(egna) - len(fel_egna)} av {len(egna)} av SEC:s egna provfall; "
          f"{len(ELAKA) - daliga} av {len(ELAKA)} elaka texter utan krasch eller häng")
    return {"passed": not (fel or fel_egna or sjalv or daliga), "formats": len(per), "texts": len(facit),
            "as_the_sec_extension": len(facit) - len(fel), "rejected": nekade, "sec_test_cases": len(egna),
            "sec_test_cases_correct": len(egna) - len(fel_egna), "hostile_texts": len(ELAKA),
            "hostile_texts_without_crash_or_hang": len(ELAKA) - daliga, "extension_commit": sec_formats.VERSION,
            "extension_files_sha256": dict(sec_formats.SUMMOR)}


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--create", action="store_true", help="skriv expected/sec-format-tests.txt på nytt med tilläggets svar")
    ap.add_argument("--show", type=int, default=15, help="hur många rader som inte stämmer som skrivs ut")
    a = ap.parse_args()
    if a.create:
        return skapa()
    return 0 if prova(a.show)["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
