#!/usr/bin/env python3
"""Skriver läsarens tabell över SEC:s egna format (ixt-sec) ur källkoden till SEC:s tillägg för Arelle.

    python3 scripts/sec_formats.py            # kontrollerar att tabellen i src/main.rt är den tillägget ger
    python3 scripts/sec_formats.py --write    # skriver om tabellen i src/main.rt
    python3 scripts/sec_formats.py --fetch    # hämtar tilläggets filer först, om de saknas
    .venv/bin/python scripts/sec_formats.py --characters   # skriver expected/sec-characters.txt på nytt (kräver paketet regex)

SEC:s register (http://www.sec.gov/inlineXBRL/transformation/2015-08-31) har ingen specifikation med mönster som
XBRL Internationals register har. Det som finns är tillägget EDGAR till Arelle (github.com/Arelle/EDGAR, mappen
transform), skrivet av SEC:s personal och fritt att använda. Där står varje format som ett mönster och en liten
funktion. Skriptet läser mönstren, kodlistorna och talorden ordagrant ur tilläggets källkod och skriver dem som en
tabell mellan två markeringar i src/main.rt. Det som inte står i mönstren, och därför står här: vilket format som
använder vilket mönster och vilken lista (RECEPT), och hur mönstren skrivs om för läsarens mönsterprogram (\\s och
\\w är i Python alla blanktecken och bokstäver i Unicode, inte bara XML:s fyra blanktecken).

Slagen i RECEPT: 1 kryssruta, 2 kod efter vilket namn i listan som stod, 3 löptid ur ett tal, 4 kvartalets sista
dag, 5 fast värde, 6 tal i ord, 7 löptid i ord.

Vilka tecken Pythons paket regex räknar som blanktecken och som ordtecken står i expected/sec-characters.txt, skriven
med --characters. Filen följer paketets Unicode-version och ligger därför i git: kontrollen ska ge samma svar hos den
som har en annan version.

Filerna hämtas till data/edgar (utanför git) från en bestämd version av tillägget och kontrolleras mot sha256.
Slutkod 0 bara när tabellen i src/main.rt är exakt den som filerna ger.
"""
import ast
import hashlib
import re
import sys
from pathlib import Path

import source_block
from format_registry import strang

ROT = Path(__file__).resolve().parent.parent
MAPP = ROT / "data" / "edgar" / "EDGAR" / "transform"
TECKEN = ROT / "expected" / "sec-characters.txt"
VERSION = "7a95251ef0e9e420be22736e54b44afad4f2bd27"
BAS = f"https://raw.githubusercontent.com/Arelle/EDGAR/{VERSION}/transform/"
SUMMOR = {
    "__init__.py": "2296586f945ffd95ab37d3d4147c4e45f42ce4e5f397f61143e053208adefbf1",
    "text2num.py": "6c9b26354320a2fb34fe380cdc71ff7f8d1cc712811e6b10c661e512f0383409",
    "conf/tests.xml": "2371c66075f5def48cd31976b56498d8f8e0e2e36aecce9e9c78cd881b481f68",
}
NAMNRYMD = "http://www.sec.gov/inlineXBRL/transformation/2015-08-31"
START = "// >>> secformats: skrivet av scripts/sec_formats.py ur SEC:s tillägg till Arelle, ändra inte för hand"
SLUT = "// <<< secformats"

RECEPT: dict[str, tuple[int, str, str]] = {
    "boolballotbox": (1, "ballotboxPattern", '("false", "true", "true")'),
    "yesnoballotbox": (1, "ballotboxPattern", '("No", "Yes", "Yes")'),
    "countrynameen": (2, "countryNamePattern", "countryCodes"),
    "stateprovnameen": (2, "stateProvNamePattern", "stateProvCodes"),
    "edgarprovcountryen": (2, "edgarProvCountryNamePattern", "edgarProvCountryCodes"),
    "exchnameen": (2, "exchNamePattern", "exchCodes"),
    "entityfilercategoryen": (2, "entityFilerNamePattern", "entityFilerCodes"),
    "duryear": (3, "decimalValuePattern", "y"),
    "durmonth": (3, "decimalValuePattern", "m"),
    "durweek": (3, "decimalValuePattern", "w"),
    "durday": (3, "decimalValuePattern", "d"),
    "durhour": (3, "decimalValuePattern", "h"),
    "datequarterend": (4, "dateQuarterEndPattern", "2 3 5 6"),
    "numinf": (5, "", "INF"),
    "numneginf": (5, "", "-INF"),
    "numnan": (5, "", "NaN"),
    "numwordsen": (6, "numwordsenPattern", "numwordsNoPattern"),
    "durwordsen": (7, "durwordsenPattern", "durwordZeroNoPattern 2 66 130"),
}


def hamta() -> None:
    """Hämtar tilläggets tre filer i den bestämda versionen till data/edgar, om de saknas."""
    for namn in SUMMOR:
        fil = MAPP / namn
        if not fil.exists():
            fil.parent.mkdir(parents=True, exist_ok=True)
            fil.write_bytes(source_block.hamta_adress(BAS + namn))


def las_fil(namn: str) -> str:
    fil = MAPP / namn
    if not fil.exists():
        raise SystemExit(f"{fil} saknas: kör scripts/sec_formats.py --fetch")
    data = fil.read_bytes()
    summa = hashlib.sha256(data).hexdigest()
    if summa != SUMMOR[namn]:
        raise SystemExit(f"{fil} har sha256 {summa}, väntade {SUMMOR[namn]}: inte den version tabellen skrevs ur")
    return data.decode("utf-8")


def kallans_varden() -> tuple[dict[str, str], dict[str, tuple[str, ...]], dict[str, int], dict[str, int], str, str]:
    """Ur tilläggets källkod: mönstren och kodlistorna efter sina namn, de små talorden, storleksorden, mönstret
    som delar en text i ord och mönstret för komma och "and"."""
    kalla = las_fil("__init__.py")
    monster: dict[str, str] = {}
    listor: dict[str, tuple[str, ...]] = {}
    for sats in ast.parse(kalla).body:
        if not isinstance(sats, ast.Assign) or len(sats.targets) != 1 or not isinstance(sats.targets[0], ast.Name):
            continue
        namn, varde = sats.targets[0].id, sats.value
        if isinstance(varde, ast.Call) and getattr(varde.func, "id", "") == "re_compile":
            monster[namn] = ast.literal_eval(varde.args[0])
        elif isinstance(varde, ast.Tuple):
            listor[namn] = tuple(ast.literal_eval(varde))
    registrerade = sorted(re.findall(r'qname\(ixtSEC, "ixt-sec:(\w+)"\)', kalla))
    if registrerade != sorted(RECEPT):
        raise SystemExit(f"tillägget har formaten {registrerade}, skriptet har recept för {sorted(RECEPT)}")
    for namn, (slag, _, extra) in RECEPT.items():
        if slag == 1 and f"return {extra}[ord(" not in kalla:
            raise SystemExit(f"{namn}: tillägget ger inte längre värdena {extra}")
        if slag == 5 and f'def {namn}(arg):\n    return "{extra}"' not in kalla:
            raise SystemExit(f"{namn}: tillägget ger inte längre värdet {extra}")
    sma: dict[str, int] = {}
    stora: dict[str, int] = {}
    dela = ""
    for sats in ast.parse(las_fil("text2num.py")).body:
        if isinstance(sats, ast.Assign) and isinstance(sats.targets[0], ast.Name):
            namn = sats.targets[0].id
            if namn == "Small":
                sma = ast.literal_eval(sats.value)
            elif namn == "Magnitude":
                stora = ast.literal_eval(sats.value)
            elif namn == "wordSplitPattern" and isinstance(sats.value, ast.Call):
                dela = ast.literal_eval(sats.value.args[0])
    if not sma or not stora or not dela or "commaAndPattern" not in monster:
        raise SystemExit("tilläggets text2num.py har inte Small, Magnitude och wordSplitPattern")
    return monster, listor, sma, stora, dela, monster["commaAndPattern"]


def skriv_om(monster: str) -> tuple[str, dict[int, int]]:
    """Ett mönster för Pythons regex som ett mönster för läsarens mönsterprogram, och Pythons gruppnummer som
    läsarens. Läsaren prövar alltid hela texten, så ^ tas bort och $ blir \\z (slutet, eller före ett sista
    radbyte). \\s blir \\h (Pythons blanktecken), en punkt blir allt utom radbyte, och \\uXXXX blir tecknet. Läsaren
    räknar också grupperna (?: och (?!, så numren flyttas."""
    ut = ""
    grupper: dict[int, int] = {}
    pythons = lasarens = 0
    i = 0
    i_klass = False
    while i < len(monster):
        c = monster[i]
        if c == "\\":
            nytt, langd = _omskrivet_tecken(monster, i)
            ut += nytt
            i += langd
            continue
        if i_klass:
            i_klass = c != "]"
            ut += c
        elif c == "[":
            i_klass = True
            ut += c
            if monster[i + 1] == "^":
                ut += "^"
                i += 1
        elif c == "(":
            lasarens += 1
            if monster[i + 1] != "?":
                pythons += 1
                grupper[pythons] = lasarens
            elif monster[i + 2] not in ":!":
                raise SystemExit(f"mönstret har (?{monster[i + 2]}, som skriptet inte kan skriva om")
            ut += c
        elif c == "^":
            if i > 0 and monster[i - 1] != "(":
                raise SystemExit("mönstret har ^ mitt i, som skriptet inte kan skriva om")
        elif c == "$":
            ut += "\\z"
        elif c == ".":
            ut += "[^\n]"
        else:
            ut += c
        i += 1
    return ut, grupper


def _omskrivet_tecken(monster: str, i: int) -> tuple[str, int]:
    """Det som står efter ett omvänt snedstreck på plats i, skrivet för läsaren, och hur många tecken det tog."""
    n = monster[i + 1]
    if n == "u":
        return chr(int(monster[i + 2:i + 6], 16)), 6
    if n in "tnr":
        return {"t": "\t", "n": "\n", "r": "\r"}[n], 2
    if n not in "sw.":
        raise SystemExit(f"mönstret har \\{n}, som skriptet inte kan skriva om")
    return ("\\h" if n == "s" else "\\" + n), 2


def toppalternativ(monster: str) -> list[str]:
    """Alternativen i mönstrets yttersta grupp, i ordning."""
    borjan = monster.index("(")
    djup, i, i_klass, start = 0, borjan, False, borjan + 1
    ut = []
    while True:
        c = monster[i]
        if c == "\\":
            i += 1
        elif i_klass:
            i_klass = c != "]"
        elif c == "[":
            i_klass = True
        elif c == "(":
            djup += 1
        elif c == ")":
            djup -= 1
            if djup == 0:
                ut.append(monster[start:i])
                return ut
        elif c == "|" and djup == 1:
            ut.append(monster[start:i])
            start = i + 1
        i += 1


def koder(namn: str, monster: str, lista: tuple[str, ...]) -> list[str]:
    """Koden för vart och ett av mönstrets alternativ, räknad som tillägget räknar (funktionen codeIndex): mönstret
    delas vid ")|", och koden är numret på den del där alternativets första parentes står."""
    delar = monster.split(")|")
    borjan = monster.index("(") + 1
    ut = []
    plats = borjan
    for alternativ in toppalternativ(monster):
        if not alternativ.startswith("("):
            raise SystemExit(f"{namn}: ett alternativ står utan egen parentes, och då ger tillägget ingen kod")
        fore = monster[:plats]
        del_nr = fore.count(")|")
        if del_nr >= len(lista):
            raise SystemExit(f"{namn}: alternativ {len(ut)} har ingen kod i listan")
        ut.append(lista[del_nr])
        plats += len(alternativ) + 1
    if len(delar) != len(ut) or len(ut) != len(lista):
        raise SystemExit(f"{namn}: {len(ut)} alternativ, {len(delar)} delar och {len(lista)} koder: de ska vara lika många")
    if any("|" in kod or not kod for kod in ut):
        raise SystemExit(f"{namn}: en kod är tom eller har tecknet |")
    return ut


def tecken() -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Blanktecknen och ordtecknen i expected/sec-characters.txt som (från, till)."""
    blanka: list[tuple[int, int]] = []
    ord_: list[tuple[int, int]] = []
    for rad in TECKEN.read_text(encoding="utf-8").splitlines():
        if rad and not rad.startswith("#"):
            slag, a, b = rad.split()
            (blanka if slag == "s" else ord_).append((int(a, 16), int(b, 16)))
    return blanka, ord_


def skriv_tecken() -> int:
    """Skriver expected/sec-characters.txt: vilka tecken paketet regex tar som \\s och \\w."""
    import regex
    rader = [f"# Tecknen som Pythons paket regex {regex.__version__} tar som \\s (s) och \\w (w), som intervall i hex.",
             "# Skrivs av scripts/sec_formats.py --characters. Ändra inte för hand."]
    for slag, monster in (("s", regex.compile(r"\s")), ("w", regex.compile(r"\w"))):
        start = -1
        for kod in range(0x110001):
            ar = kod < 0x110000 and monster.fullmatch(chr(kod)) is not None
            if ar and start < 0:
                start = kod
            elif not ar and start >= 0:
                rader.append(f"{slag} {start:x} {kod - 1:x}")
                start = -1
    TECKEN.write_text("\n".join(rader) + "\n", encoding="utf-8")
    print(f"{TECKEN.name}: {len(rader) - 2} intervall")
    return 0


def block() -> tuple[str, int]:
    monster, listor, sma, stora, dela, komma_and = kallans_varden()
    if komma_and != r",|\sand\s":
        raise SystemExit(f"tillägget byter inte längre komma och and mot blanksteg med mönstret ,|\\sand\\s: {komma_and}")
    m = re.fullmatch(r"\[\\s((?:\\u[0-9A-Fa-f]{4})+)-\]\+", dela)
    if m is None:
        raise SystemExit(f"tillägget delar inte längre ord vid blanktecken och streck: {dela}")
    streck = "".join(chr(int(x, 16)) for x in re.findall(r"\\u([0-9A-Fa-f]{4})", m.group(1))) + "-"
    blanka, ordtecken = tecken()
    tabell: list[str] = []
    rader = []
    for namn, (slag, monsternamn, extra) in sorted(RECEPT.items()):
        plats = "NONE"
        if monsternamn:
            nytt, grupper = skriv_om(monster[monsternamn])
            if nytt not in tabell:
                tabell.append(nytt)
            plats = str(tabell.index(nytt))
            if slag == 2:
                extra = "|".join(koder(namn, monster[monsternamn], listor[extra]))
            elif slag == 4:
                extra = " ".join(str(grupper[int(g)]) for g in extra.split())
            elif slag == 6:
                annat = skriv_om(monster[extra])[0]
                tabell.append(annat)
                extra = str(tabell.index(annat))
            elif slag == 7:
                forsta, *nummer = extra.split()
                annat = skriv_om(monster[forsta])[0]
                tabell.append(annat)
                extra = " ".join([str(tabell.index(annat))] + [str(grupper[int(g)]) for g in nummer])
            elif slag == 1:
                extra = "|".join(ast.literal_eval(extra))
        rader.append(f"    ({strang(namn)}, {slag}, {plats}, {strang(extra)}),")
    ut = [START,
          f'const REGISTER_SEC: &str = "{NAMNRYMD}";',
          "/// SEC:s format: (namn, slag, mönstrets plats i SEC_PATTERNS eller NONE, och det slaget behöver: koderna i",
          "/// alternativens ordning, grupperna eller det fasta värdet). Slagen står vid `sec_format`.",
          f"const SEC_FORMATS: [(&str, u8, usize, &str); {len(rader)}] = [", *rader, "];",
          "/// Tilläggets mönster, skrivna om för läsarens mönsterprogram: \\h är Pythons blanktecken, \\w ordtecken",
          "/// och \\z textens slut.",
          f"const SEC_PATTERNS: [&str; {len(tabell)}] = [", *[f"    {strang(t)}," for t in tabell], "];",
          "/// Talorden upp till nittio och storleksorden med sitt antal nollor (text2num.py i tillägget).",
          f"const SEC_SMALL: [(&str, u32); {len(sma)}] = [", *[f"    ({strang(k)}, {v})," for k, v in sma.items()], "];",
          f"const SEC_LARGE: [(&str, u32); {len(stora)}] = [",
          *[f"    ({strang(k)}, {len(str(v)) - 1})," for k, v in stora.items()], "];",
          "/// Strecken som delar ord, och tecknen som Pythons regex tar som blanktecken och som ordtecken.",
          f"const SEC_DASHES: &str = {strang(streck)};",
          f"const SEC_SPACE: [(u32, u32); {len(blanka)}] = [", *[f"    ({a}, {b})," for a, b in blanka], "];",
          f"const SEC_WORD: [(u32, u32); {len(ordtecken)}] = ["]
    for k in range(0, len(ordtecken), 8):
        ut.append("    " + " ".join(f"({a}, {b})," for a, b in ordtecken[k:k + 8]))
    ut += ["];", SLUT]
    if any(str(v) != "1" + "0" * (len(str(v)) - 1) for v in stora.values()):
        raise SystemExit("ett storleksord i tillägget är inte en etta följd av nollor")
    return "\n".join(ut), len(rader)


def main() -> int:
    if "--characters" in sys.argv:
        return skriv_tecken()
    return source_block.kor((__doc__ or "").splitlines()[0], "SEC:s format", "format", START, SLUT, hamta, block)


if __name__ == "__main__":
    sys.exit(main())
