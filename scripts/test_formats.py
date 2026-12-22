#!/usr/bin/env python3
"""Prövar läsarens format ur registren från 2011, 2015, 2020 och 2022 mot registrens mönster och mot Arelle.

    python3 scripts/test_formats.py                 # läsaren mot expected/format-tests.txt och registrens mönster
    .venv/bin/python scripts/test_formats.py --create   # skriver expected/format-tests.txt på nytt, med Arelles svar

Registrens egna provsamlingar är bara för XBRL Internationals medlemmar (gitlab.xbrl.org kräver inloggning). Det
som är öppet är registrens specifikationer, där varje format har ett mönster. Provet har därför två domare:

1. Registrets mönster, läst ur specifikationen av scripts/format_registry.py och kört av Pythons re, säger om en text
   alls är formatets. En text som inte följer mönstret ska läsaren neka.
2. Arelle (FunctionIxt, en annan räknare skriven av andra) säger vilket värde texten ger. Svaren står i
   expected/format-tests.txt, en rad per text: register, format, text och Arelles värde eller FEL.

Texterna är slumpade ur mönstren med ett fast frö (giltiga och nästan giltiga). Läsaren ska ge samma svar som Arelle
på varje rad, utom där expected/format-deviations.txt säger att läsaren med avsikt svarar annorlunda, med skälet.
En rad där som inte behövs gör provet rött. Provet prövar också sig självt: ett ändrat värde i facit ska upptäckas.
Sist får läsaren nio texter skrivna för att ta tid (miljoner tecken): den får svara med ett värde eller ett fel,
aldrig krascha eller hänga.
"""
import argparse
import collections
import json
import random
import re
import subprocess
import sys
import tempfile
from importlib import import_module
from pathlib import Path
from xml.sax.saxutils import escape

import format_registry
from swedish import svenska

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"
FACIT = ROT / "expected" / "format-tests.txt"
AVVIKELSER = ROT / "expected" / "format-deviations.txt"
PER_FORMAT = 30
ANNAT = [" ", ".", ",", "-", "/", "'", "\u00a0", "a", "x", "I", "v", "de", "th", ". ", "é", "年", "月", "の", "र", "，", "．"]

Rad = tuple[int, str, str, str]
Avvikelse = tuple[int, str, str, str, str]


def python_monster(monster: str) -> str:
    """Registrets mönster (XML Schema) som ett mönster för Pythons re: \\s är där bara blanksteg, tabb och radbyten."""
    ut, i, i_klass = "", 0, False
    while i < len(monster):
        c = monster[i]
        if c == "\\" and i + 1 < len(monster):
            nasta = monster[i + 1]
            if nasta == "s":
                ut += " \\t\\n\\r" if i_klass else "[ \\t\\n\\r]"
            elif nasta == "S":
                ut += "[^ \\t\\n\\r]"
            else:
                ut += c + nasta
            i += 2
            continue
        if c == "[":
            i_klass = True
        elif c == "]":
            i_klass = False
        ut += c
        i += 1
    return ut


def slumpa(monster: str, r: random.Random) -> str:
    """En text som följer mönstret, slumpad led för led. Tal är oftast små, så att dagar och månader finns."""
    def ur_klass(klass: str) -> str:
        if re.fullmatch(klass, "5"):
            kandidater = [c for c in "0123456789０１９०१९" if re.fullmatch(klass, c)]
        else:
            kandidater = [c for c in ANNAT + list("0123456789") if re.fullmatch(klass + "+", c)]
        return r.choice(kandidater) if kandidater else ""

    def antal(upprepning: str) -> int:
        if upprepning == "":
            return 1
        if upprepning == "?":
            return r.randrange(2)
        if upprepning in "*+":
            return r.choice([0, 1, 1, 1, 2, 3]) + (upprepning == "+")
        delar = upprepning[1:-1].split(",")
        lagst = int(delar[0])
        hogst = lagst if len(delar) == 1 else (lagst + 3 if delar[1] == "" else int(delar[1]))
        return r.randrange(lagst, hogst + 1)

    ut = ""
    for del_ in format_registry.led(monster):
        m = re.fullmatch(r"(.*?)([?*+]|\{[0-9,]+\})?", del_, re.S)
        assert m is not None
        atom, upprepning = m.group(1), m.group(2) or ""
        if atom.startswith("("):
            for _ in range(antal(upprepning)):
                ut += slumpa(r.choice(format_registry.alternativ(atom)), r)
        elif atom.startswith("["):
            klass = python_monster(atom)
            n = antal(upprepning)
            if upprepning == "{1,2}" and re.fullmatch(klass, "5") and r.random() < 0.7:
                tal = str(r.randrange(1, 13))
                ut += tal if r.random() < 0.6 else tal.zfill(2)
            else:
                ut += "".join(ur_klass(klass) for _ in range(n))
        else:
            ut += (atom[1:] if atom.startswith("\\") else atom) * antal(upprepning)
    return ut


def stor(text: str, r: random.Random) -> str:
    """Texten med ett litet fel: ett tecken borta, ett till, två bytta eller ett annat."""
    if not text:
        return r.choice(ANNAT)
    i = r.randrange(len(text))
    tecken = r.choice(ANNAT + list("0123456789"))
    return r.choice([text[:i] + text[i + 1:], text[:i] + tecken + text[i:], text[:i] + tecken + text[i + 1:],
                     text[:i] + text[i:i + 2][::-1] + text[i + 2:], text + tecken, tecken + text])


def texter(nr: int, namn: str, monster: str | None) -> list[str]:
    """Provtexterna för ett format: två av tre följer mönstret, resten är nästan rätt. Samma varje gång."""
    r = random.Random(f"{nr} {namn}")
    ut: dict[str, None] = {}
    if monster is None:
        return ["", "x", "0", "ja nej"]
    forsok = 0
    while len(ut) < PER_FORMAT and forsok < PER_FORMAT * 20:
        forsok += 1
        text = slumpa(monster, r)
        if forsok % 3 == 0:
            text = stor(text, r)
        ut[" ".join(re.split(r"[ \t\n\r]+", text)).strip(" ")] = None
    return list(ut)


def las_facit() -> list[Rad]:
    ut = []
    for rad in FACIT.read_text(encoding="utf-8").splitlines():
        if rad and not rad.startswith("#"):
            nr, namn, text, varde = rad.split("\t")
            ut.append((int(nr), namn, json.loads(text), json.loads(varde) if varde != "FEL" else "FEL"))
    return ut


def las_avvikelser() -> list[Avvikelse]:
    """Raderna i expected/format-deviations.txt: register, ett mönster för formatets namn, ett för texterna, läsarens
    svar (ett värde som json, FEL eller GILTIG) och skälet."""
    ut = []
    for nr, rad in enumerate(AVVIKELSER.read_text(encoding="utf-8").splitlines(), 1):
        if rad.strip() and not rad.startswith("#"):
            delar = rad.split("\t")
            if len(delar) != 5 or not delar[4].strip():
                raise SystemExit(f"{AVVIKELSER.name} rad {nr}: fem fält med tabbsteg emellan väntas, det sista är skälet")
            ut.append((int(delar[0]), delar[1], delar[2], delar[3], delar[4]))
    return ut


def skapa() -> int:
    """Skriver expected/format-tests.txt med Arelles svar. Körs med Python ur projektets .venv, där Arelle finns."""
    funktion_ixt = import_module("arelle.FunctionIxt")
    nekar = (ValueError, KeyError, TypeError, AttributeError, IndexError, AssertionError, ArithmeticError, NameError,
             import_module("arelle.formula.XPathContext").FunctionArgType)
    rader = ["# Provtexter för formaten i registren från 2011, 2015, 2020 och 2022, med Arelles svar (FunctionIxt, Arelle "
             "2.49.0).",
             "# Skrivs av scripts/test_formats.py --create: register, format, texten och värdet (json) eller FEL. Ändra inte för hand."]
    antal = 0
    for nr, datum, _, _ in format_registry.REGISTER:
        funktioner = funktion_ixt.ixtNamespaceFunctions[f"http://www.xbrl.org/inlineXBRL/transformation/{datum}"]
        for namn, (monster, _) in sorted(format_registry.las(nr).items()):
            for text in texter(nr, namn, monster):
                try:
                    varde = json.dumps(funktioner[namn](text), ensure_ascii=False)
                except nekar:
                    varde = "FEL"
                rader.append(f"{nr}\t{namn}\t{json.dumps(text, ensure_ascii=False)}\t{varde}")
                antal += 1
    FACIT.write_text("\n".join(rader) + "\n", encoding="utf-8")
    print(f"{FACIT.name}: {antal} texter med Arelles svar")
    return 0


def dokument(nr: int, rader: list[tuple[int, str, str]]) -> str:
    """Ett dokument med en text per faktum, alla med format ur register nr. Faktumets namn är radens nummer."""
    datum = next(r[1] for r in format_registry.REGISTER if r[0] == nr)
    fakta = "\n".join(f'<p><ix:nonNumeric name="e:v{k}" contextRef="k" format="ixt:{namn}">{escape(text)}</ix:nonNumeric></p>'
                      for k, namn, text in rader)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
  xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/{datum}" xmlns:link="http://www.xbrl.org/2003/linkbase"
  xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:e="http://exempel.se/prov">
<head><title>Format</title></head><body><div style="display:none"><ix:header>
<ix:references><link:schemaRef xlink:href="prov.xsd" xlink:type="simple"/></ix:references>
<ix:resources><xbrli:context id="k"><xbrli:entity><xbrli:identifier scheme="http://exempel.se">1</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context></ix:resources></ix:header></div>
{fakta}
</body></html>
"""


def kor(mapp: Path, nr: int, rader: list[tuple[int, str, str]]) -> dict[str, object]:
    (mapp / "in.html").write_text(dokument(nr, rader), encoding="utf-8")
    ut = mapp / "ut.json"
    ut.unlink(missing_ok=True)
    svar = subprocess.run([str(LASARE), "set", str(ut), "format", str(mapp / "in.html")], capture_output=True, timeout=120)
    if svar.returncode not in (0, 1) or not ut.exists():
        raise SystemExit(f"läsaren gav slutkod {svar.returncode} på formatprovet: {svar.stderr.decode('utf-8', 'replace')[:300]}")
    last = svenska(json.loads(ut.read_text(encoding="utf-8")))
    assert isinstance(last, dict)
    return last


def lasarens_svar(rader: list[Rad]) -> list[str]:
    """Läsarens svar på varje rad: värdet, FEL när den nekar texten, eller felkoden när den nekar av annat skäl.
    Ett fel fäller hela dokumentet, så först tas de nekade texterna reda på och sedan läses resten om."""
    svar = [""] * len(rader)
    with tempfile.TemporaryDirectory() as t:
        for nr in sorted({r[0] for r in rader}):
            kvar = [(k, r[1], r[2]) for k, r in enumerate(rader) if r[0] == nr]
            fel = kor(Path(t), nr, kvar).get("fel")
            for f in fel if isinstance(fel, list) else []:
                k = int(str(f["om"]).rpartition("}v")[2].split(":")[0]) if "}v" in str(f["om"]) else -1
                if k < 0:
                    raise SystemExit(f"läsaren anmälde ett fel som inte hör till en text: {f}")
                svar[k] = "FEL" if f["kod"] == "InvalidDataType" else str(f["kod"])
            kvar = [x for x in kvar if svar[x[0]] == ""]
            sist = kor(Path(t), nr, kvar)
            if sist.get("fel"):
                raise SystemExit(f"läsaren anmälde fel också utan de nekade texterna: {str(sist.get('fel'))[:300]}")
            mal = sist["mal"]
            assert isinstance(mal, list)
            for f in mal[0]["fakta"]:
                svar[int(str(f["namn"]).rpartition("}v")[2])] = json.dumps(f["varde"], ensure_ascii=False)
    return svar


def bedom(rader: list[Rad], svar: list[str], avvikelser: list[Avvikelse]) -> tuple[list[str], set[int], int]:
    """Ger raderna där läsaren svarar fel, vilka avvikelser som användes, och hur många texter Arelle tar emot fast
    registrets mönster nekar dem. Rätt svar är Arelles, med två undantag. En text som inte följer registrets mönster
    ska alltid nekas, vad Arelle än svarar. Och där en rad i expected/format-deviations.txt täcker texten gäller radens
    svar: ett värde, FEL, eller GILTIG, som betyder att texten följer registrets mönster och får ge ett värde fast
    Arelle nekar den."""
    monster = {nr: format_registry.las(nr) for nr in {r[0] for r in rader}}
    fel = []
    anvanda: set[int] = set()
    bara_arelle = 0
    for (nr, namn, text, arelle), fick in zip(rader, svar, strict=True):
        vantat = arelle if arelle == "FEL" else json.dumps(arelle, ensure_ascii=False)
        m = monster[nr][namn][0]
        if m is not None and not re.fullmatch(python_monster(m), text, re.S):
            bara_arelle += vantat != "FEL"
            if fick != "FEL":
                fel.append(f"register {nr}, {namn}, {text!r}: texten följer inte registrets mönster men läsaren gav {fick}")
            continue
        for k, (a_nr, a_namn, a_monster, a_svar, _) in enumerate(avvikelser):
            if a_nr == nr and re.fullmatch(a_namn, namn) and re.fullmatch(a_monster, text, re.S):
                if a_svar == "GILTIG":
                    if vantat != "FEL" or fick == "FEL":
                        continue
                    a_svar = fick
                if fick == a_svar and fick != vantat:
                    anvanda.add(k)
                vantat = a_svar
                break
        if fick != vantat:
            fel.append(f"register {nr}, {namn}, {text!r}: läsaren gav {fick}, väntat {vantat}")
    return fel, anvanda, bara_arelle


ELAKA = [
    (5, "date-day-monthname-year-en", "1 " + "Jan " * 400000 + "2020"),
    (5, "date-day-monthname-year-en", "1" + "x" * 2000000 + "2020"),
    (3, "numdotdecimal", "1" + ",000" * 300000),
    (5, "num-dot-decimal", "1" * 3000000 + ".5"),
    (3, "numunitdecimalin", "1,00,000" + " x" * 500000 + "5"),
    (5, "date-ind-day-monthname-year-hi", "1 C" + "a" * 1000000 + "ait 21"),
    (4, "date-day-monthroman-year", "1 " + "I" * 1000000 + " 2020"),
    (2, "numunitdecimal", "1" + ",000" * 100000 + " x 5"),
    (5, "date-jpn-era-year-month-day", "明治" + " " * 1000000 + "1年1月1日"),
]


def elaka() -> int:
    """Hur många av de elaka texterna som får läsaren att krascha eller hänga. Ett värde eller ett fel är båda rätt."""
    daliga = 0
    with tempfile.TemporaryDirectory() as t:
        for nr, namn, text in ELAKA:
            (Path(t) / "in.html").write_text(dokument(nr, [(0, namn, text)]), encoding="utf-8")
            try:
                kod = subprocess.run([str(LASARE), "set", str(Path(t) / "ut.json"), "elak", str(Path(t) / "in.html")],
                                     capture_output=True, timeout=20).returncode
            except subprocess.TimeoutExpired:
                kod = -1
            if kod not in (0, 1):
                print(f"  register {nr}, {namn}, {len(text)} tecken: läsaren {'hängde' if kod == -1 else 'kraschade'}")
                daliga += 1
    return daliga


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--create", action="store_true", help="skriv expected/format-tests.txt på nytt med Arelles svar")
    ap.add_argument("--show", type=int, default=15, help="hur många rader som inte stämmer som skrivs ut")
    a = ap.parse_args()
    if a.create:
        return skapa()
    rader = las_facit()
    egna = [(nr, namn, text) for nr, _, _, _ in format_registry.REGISTER
            for namn, (monster, _) in sorted(format_registry.las(nr).items()) for text in texter(nr, namn, monster)]
    if egna != [r[:3] for r in rader]:
        print(f"{FACIT.name} har inte de texter skriptet slumpar: kör .venv/bin/python scripts/test_formats.py --create")
        return 1
    avvikelser = las_avvikelser()
    svar = lasarens_svar(rader)
    fel, anvanda, bara_arelle = bedom(rader, svar, avvikelser)
    for rad in fel[:a.show]:
        print("  " + rad)
    onodiga = [avvikelser[k] for k in range(len(avvikelser)) if k not in anvanda]
    for nr, namn, m, _, _ in onodiga:
        print(f"  {AVVIKELSER.name}: raden för register {nr}, {namn}, {m} behövs inte: ta bort den")
    sjalv = 0
    giltig = next(k for k, r in enumerate(rader) if r[3] != "FEL" and svar[k] != "FEL")
    nekad = next(k for k, r in enumerate(rader) if r[3] == "FEL" and svar[k] == "FEL")
    for k, nytt in ((giltig, str(rader[giltig][3]) + "9"), (nekad, "FEL"), (giltig, "FEL")):
        andrat = list(rader)
        andrat[k] = (*rader[k][:3], nytt)
        andrat_svar = list(svar)
        if k == nekad:
            andrat_svar[k] = '"2025-01-02"'
        if len(bedom(andrat, andrat_svar if k == nekad else svar, avvikelser)[0]) != len(fel) + 1:
            print(f"  provet upptäckte inte att facit ändrats på rad {k}")
            sjalv += 1
    daliga = elaka()
    per = collections.Counter(r[0] for r in rader)
    nekade = sum(s == "FEL" for s in svar)
    print(f"formaten: {len(rader) - len(fel)} av {len(rader)} texter rätt ({nekade} nekas, {bara_arelle} av dem tar "
          f"Arelle emot fast registrets mönster nekar dem, {len(anvanda)} av {len(avvikelser)} rader med avvikelser från "
          f"Arelle används), " + ", ".join(f"register {n}: {per[n]}" for n in sorted(per))
          + f"; {len(ELAKA) - daliga} av {len(ELAKA)} elaka texter utan krasch eller häng")
    return 1 if fel or onodiga or sjalv or daliga else 0


if __name__ == "__main__":
    sys.exit(main())
