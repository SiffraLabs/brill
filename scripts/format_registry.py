#!/usr/bin/env python3
"""Skriver läsarens tabell över formaten i registren från 2011, 2015, 2020 och 2022 ur registrens egna specifikationer.

    python3 scripts/format_registry.py            # kontrollerar att tabellen i src/main.rt är den registren ger
    python3 scripts/format_registry.py --write    # skriver om tabellen i src/main.rt
    python3 scripts/format_registry.py --fetch    # hämtar specifikationerna först, om de saknas

Registren (Inline XBRL Transformation Registry 2 till 5) är XBRL Internationals och ligger öppet på xbrl.org. Varje
format har där ett mönster (xs:pattern i registrets schema) som säger vilka texter formatet tar emot. Skriptet läser
mönstren ordagrant ur de fyra dokumenten, sätter parenteser om dag, månad och år där registret inte har dem, och
skriver tabellen mellan två markeringar i src/main.rt. Det som inte står i registrens mönster, och därför står här: vilket
månadsnamn som är vilken månad, och vilken del av mönstret som är dag, månad och år (ur formatets namn).

Registret från 2020 har ett skrivfel i ett formats beskrivning (date-ind-day-monthname-year-hi): namnet och typen
står kvar från ett utkast, och dokumentet säger själv "Renamed transform and input type". Registrets schema och
innehållsförteckning har det rätta namnet, och RATTAT rättar det. I registret från 2015 tar ett hindiskt format
månaden som namn eller tal; då är gruppen i gruppen namnen och nästa grupp talet. Månadsnamn jämförs med små
bokstäver och hopsatta accenter, eftersom registret skriver ett grekiskt namn med lös accent.

Dokumenten hämtas till data/registries (utanför git) och kontrolleras mot sha256. Slutkod 0 bara när tabellen i
src/main.rt är exakt den som dokumenten ger.
"""
import hashlib
import html
import re
import sys
import unicodedata
from pathlib import Path

import source_block

ROT = Path(__file__).resolve().parent.parent
MAPP = ROT / "data" / "registries"
VARD = "www.xbrl.org"
BAS = "/Specification/inlineXBRL-transformationRegistry/"
START = "// >>> formatregister: skrivet av scripts/format_registry.py ur registrens specifikationer, ändra inte för hand"
SLUT = "// <<< formatregister"

REGISTER = [
    (2, "2011-07-31", "REC-2011-07-31+errata-2019-04-17/inlineXBRL-transformationRegistry-REC-2011-07-31+corrected-errata-2019-04-17.html",
     "14c9309b67eb3edb64d0e4dc91ccf43674b852eef22a53312a02a4acdcdcf7b1"),
    (3, "2015-02-26", "REC-2015-02-26+errata-2019-04-17/inlineXBRL-transformationRegistry-REC-2015-02-26+corrected-errata-2019-04-17.html",
     "dcfceac9bb8342f04fa4f5f41a79c945887802816860d7f5b56d2765e5751b34"),
    (4, "2020-02-12", "REC-2020-02-12/inlineXBRL-transformationRegistry-REC-2020-02-12.html",
     "9594a64a938387ab66989d911d691b25ceb9dc4e472fd1c67d8892f874f148e4"),
    (5, "2022-02-16", "REC-2022-02-16/inlineXBRL-transformationRegistry-REC-2022-02-16.html",
     "5b7c2bd9e109ecee6430b8bc0e236ef64b6a5ecfc7e32ef3b4c0e80b87c84a95"),
]

FASTA = {"booleanfalse": "false", "booleantrue": "true", "nocontent": "", "fixed-false": "false", "fixed-true": "true",
         "fixed-empty": "", "fixed-zero": "0"}

TAL = {
    "numcommadecimal": (10, ",. \u00a0", 0), "numdotdecimal": (10, "., \u00a0", 0), "numdotdecimalin": (10, "., \u00a0", 0),
    "numunitdecimal": (11, ".,\uff0c", 0), "numunitdecimalin": (11, ", \u00a0", 0),
    "num-comma-decimal": (10, ",. \u00a0", 1), "num-dot-decimal": (10, "., \u00a0", 1),
    "num-unit-decimal": (11, ".,\uff0c", 1),
    "num-comma-decimal-apos": (10, ",. \u00a0'`\u00b4\u2019\u2032", 1), "num-dot-decimal-apos": (10, "., \u00a0'`\u00b4\u2019\u2032", 1),
    "num-unit-decimal-apos": (11, ".,\uff0c'`\u00b4\u2019\u2032\uff07", 1),
}

MANADER = {
    "en": "january|jan february|feb march|mar april|apr may june|jun july|jul august|aug september|sep october|oct november|nov december|dec",
    "bg": "ян фев мар апр май|маи юни юли авг сеп окт ное дек",
    "cs": "ledna|leden|lednu|led února|unora|únoru|unoru|únor|unor|úno|uno března|brezna|březen|brezen|březnu|breznu|bře|bre "
          "dubna|duben|dubnu|dub května|kvetna|květen|kveten|květnu|kvetnu|kvě|kve června|cervna|červnu|cervnu|červen|cerven|čvn|cvn "
          "července|cervence|červenec|cervenec|červenci|cervenci|čvc|cvc srpna|srpen|srpnu|srp září|zari|zář|zar "
          "října|rijna|říjnu|rijnu|říjen|rijen|říj|rij listopadu|listopad|lis prosince|prosinec|prosinci|pro",
    "cy": "ion chwe maw|faw ebr mai|fai meh|feh gor|ngor aws med|fed|fedi hyd tach|dach|nhach|thach rhag|rag",
    "da": "jan feb mar apr maj jun jul aug sep okt nov dec",
    "de": "jan|jän|jaen feb mär|maer|mar apr mai jun jul aug sep okt nov dez",
    "el": "ιαν|ίαν|iαν φεβ μάρ|μαρ απρ|άπρ|aπρ|αρίλ|άρίλ|αριλ|άριλ|aρίλ|aριλ μαΐ|μαι|μάι|μαϊ|μάϊ|μαΐ́ "
          "ιούν|ίούν|ίουν|ιουν|iούν|iουν ιούλ|ίούλ|ίουλ|ιουλ|iούλ|iουλ αύγ|αυγ σεπ οκτ|όκτ|oκτ νοέ|νοε δεκ",
    "es": "ene feb mar abr may jun jul ago sep oct nov dic",
    "et": "jaan veebr märts|marts apr mai juuni juuli aug sept okt nov dets",
    "fi": "tam hel maa huh tou kes hei elo syy lok mar jou",
    "fr": "janv févr|fevr mars avr mai juin juil août|aout sept oct nov déc|dec",
    "hr": "sij velj ožu|ozu tra svi lip srp kol ruj lis stu pro",
    "hu": "jan feb márc|marc ápr|apr máj|maj jún|jun júl|jul aug szept okt nov dec",
    "it": "gen feb mar apr mag giu lug ago set ott nov dic",
    "lt": "sau vas kov bal geg bir lie rugp|rgp rugs|rgs spa|spl lap gru|grd",
    "lv": "janv febr marts apr maijs jūn|jun jūl|jul aug sept okt nov dec",
    "nl": "jan feb maa|mrt apr mei jun jul aug sep okt nov dec",
    "no": "jan feb mar apr mai jun jul aug sep okt nov des",
    "pl": "sty lut mar kwi maj cze lip sie wrz paź|paz lis gru",
    "pt": "jan fev mar abr mai jun jul ago set out nov dez",
    "ro": "ian feb mar apr mai iun iul aug sep oct noi|nov dec",
    "sk": "jan feb mar apr máj|maj jún|jun júl|jul aug sep okt nov dec",
    "sl": "jan feb mar apr maj jun jul avg sep okt nov dec",
    "hi": "जनवरी फरवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर",
}
SPRAK = {"dk": "da", "sv": "da", "in": "hi"}
RATTAT = {(4, "date-ind-day-month-year-hi"): ("date-ind-day-monthname-year-hi", "dateIndDayMonthnameYearHiType")}

Rad = tuple[int, str, str | None, int, int, int, int, int, str]


def hamta() -> None:
    """Hämtar de fyra specifikationerna från https://www.xbrl.org till data/registries, om de saknas."""
    MAPP.mkdir(parents=True, exist_ok=True)
    for nr, _, vag, _ in REGISTER:
        fil = MAPP / f"register-{nr}.html"
        if fil.exists():
            continue
        fil.write_bytes(source_block.hamta_adress(f"https://{VARD}{BAS}{vag}"))


def las(nr: int) -> dict[str, tuple[str | None, str]]:
    """Registrets format: namn -> (mönstret eller inget, typen på det som kommer ut)."""
    fil = MAPP / f"register-{nr}.html"
    if not fil.exists():
        raise SystemExit(f"{fil} saknas: kör scripts/format_registry.py --fetch")
    summa = hashlib.sha256(fil.read_bytes()).hexdigest()
    vantad = next(r[3] for r in REGISTER if r[0] == nr)
    if summa != vantad:
        raise SystemExit(f"{fil} har sha256 {summa}, väntade {vantad}: inte den specifikation tabellen skrevs ur")
    text = html.unescape(re.sub(r"<[^>]+>", "", fil.read_text(encoding="utf-8")))
    typer: dict[str, str] = {}
    for m in re.finditer(r'<xs:simpleType\s+name="([^"]+)"\s*>(.*?)</xs:simpleType>', text, re.S):
        monster = re.findall(r'<xs:pattern\s+value="([^"]*)"', m.group(2))
        uppraknat = re.findall(r'<xs:enumeration\s+value="([^"]*)"', m.group(2))
        if len(monster) == 1:
            typer[m.group(1)] = html.unescape(monster[0])
        elif uppraknat:
            typer[m.group(1)] = "(" + "|".join(dict.fromkeys(re.escape(html.unescape(u)) for u in uppraknat)) + ")"
    ut: dict[str, tuple[str | None, str]] = {}
    for m in re.finditer(r'<signature\s+name="ixt:([^"]+)"\s*>\s*<input\s+name="[^"]*"\s+type="([^"]+)"\s*/?>.*?<output\s+type="([^"]+)"',
                         text, re.S):
        namn, in_typ, ut_typ = m.group(1), m.group(2).partition(":")[2], m.group(3).partition(":")[2]
        namn, in_typ = RATTAT.get((nr, namn), (namn, in_typ))
        if namn not in FASTA and in_typ not in typer:
            raise SystemExit(f"register {nr}: formatet {namn} har typen {in_typ} utan mönster")
        ut[namn] = (None if namn in FASTA else typer[in_typ], ut_typ)
    return ut


def led(monster: str) -> list[str]:
    """Mönstrets led på översta nivån: ett tecken, en klass eller en grupp, med sin upprepning."""
    ut = []
    i = 0
    while i < len(monster):
        j = i
        if monster[i] == "(":
            djup = 0
            while True:
                if monster[j] == "\\":
                    j += 1
                elif monster[j] == "[":
                    j = monster.index("]", j + 2)
                elif monster[j] == "(":
                    djup += 1
                elif monster[j] == ")":
                    djup -= 1
                    if djup == 0:
                        break
                j += 1
        elif monster[i] == "[":
            j = monster.index("]", i + 2)
        elif monster[i] == "\\":
            j = i + 1
        j += 1
        if j < len(monster) and monster[j] in "?*+":
            j += 1
        elif j < len(monster) and monster[j] == "{":
            j = monster.index("}", j) + 1
        ut.append(monster[i:j])
        i = j
    return ut


def alternativ(grupp: str) -> list[str]:
    """Alternativen i en grupp (med parenteserna): delat vid | på gruppens egen nivå."""
    ut, djup, start = [], 0, 1
    i = 1
    while i < len(grupp) - 1:
        c = grupp[i]
        if c == "\\":
            i += 1
        elif c == "[":
            i = grupp.index("]", i + 2)
        elif c == "(":
            djup += 1
        elif c == ")":
            djup -= 1
        elif c == "|" and djup == 0:
            ut.append(grupp[start:i])
            start = i + 1
        i += 1
    ut.append(grupp[start:len(grupp) - 1])
    return ut


def gruppnummer(monster: str, plats: int) -> int:
    """Numret på gruppen som börjar på plats: grupper räknas efter sin vänsterparentes, från 1."""
    nr, i = 0, 0
    while i <= plats:
        c = monster[i]
        if c == "\\":
            i += 1
        elif c == "[":
            i = monster.index("]", i + 2)
        elif c == "(":
            nr += 1
        i += 1
    return nr


def manadsbokstaver(namn: str, sprak: str, grupp: str) -> str:
    """En bokstav per alternativ i en grupp med månadsnamn: a för januari till l för december."""
    tabell: dict[str, int] = {}
    for nr, former in enumerate(MANADER[sprak].split(), 1):
        for form in former.split("|"):
            tabell[unicodedata.normalize("NFC", form)] = nr
    ut = ""
    for alt in alternativ(grupp):
        form = unicodedata.normalize("NFC", alt.lower())
        if form not in tabell:
            raise SystemExit(f"{namn}: månadsnamnet {alt!r} står inte i MANADER[{sprak!r}]")
        ut += chr(ord("a") + tabell[form] - 1)
    return ut


def datum(nr: int, namn: str, monster: str, ut_typ: str) -> Rad:
    """Ett datumformat: mönstret med parenteser om dag, månad och år, och vilka grupper de är."""
    ordning = re.findall(r"era|year|monthname|monthroman|month|day", namn)
    saka = namn in ("calindaymonthyear", "date-ind-day-monthname-year-hi")
    sista = namn.rpartition("-")[2] if "-" in namn else namn[-2:]
    sprak = SPRAK.get(sista, sista)
    delar = led(monster)
    varden = []
    for k, d in enumerate(delar):
        if re.match(r"\(?\[[0-9０०]", d) or (d.startswith("(") and not re.fullmatch(r"\((年|月|日)\)", d)):
            varden.append(k)
    if len(varden) != len(ordning):
        raise SystemExit(f"register {nr}, {namn}: {len(ordning)} delar i namnet men {len(varden)} i mönstret {monster}")
    for k in varden:
        if not delar[k].startswith("("):
            delar[k] = "(" + delar[k] + ")"
    nytt = "".join(delar)
    grupp = {}
    plats = 0
    for k, d in enumerate(delar):
        if k in varden:
            grupp[ordning[varden.index(k)]] = (gruppnummer(nytt, plats), d)
        plats += len(d)
    manad_nr, manad = grupp.get("monthname") or grupp.get("monthroman") or grupp.get("month") or (0, "")
    manader, extra = "", 0
    if saka:
        manader = "#alt"
    elif "monthroman" in grupp:
        manader = "#rom"
    elif manad.startswith("((") and sprak == "hi":
        inre = alternativ(manad)
        manader, extra, manad_nr = manadsbokstaver(namn, sprak, inre[0]), manad_nr + 2, manad_nr + 1
    elif manad and not re.match(r"\(\[", manad):
        manader = manadsbokstaver(namn, sprak, manad)
    slag = 5 if saka else 4 if "era" in grupp else {"date": 2, "gMonthDay": 1, "gYearMonth": 3}[ut_typ]
    if "era" in grupp:
        extra = grupp["era"][0]
    return (nr, namn, nytt, slag, grupp.get("day", (0, ""))[0], manad_nr, grupp.get("year", (0, ""))[0], extra, manader)


def tabell() -> list[Rad]:
    rader: list[Rad] = []
    for nr, _, _, _ in REGISTER:
        for namn, (monster, ut_typ) in sorted(las(nr).items()):
            if namn in FASTA:
                rader.append((nr, namn, None, 0, 0, 0, 0, 0, FASTA[namn]))
            elif namn == "zerodash":
                rader.append((nr, namn, monster, 0, 0, 0, 0, 0, "0"))
            elif namn in TAL:
                slag, tecken, utan_nollor = TAL[namn]
                rader.append((nr, namn, monster, slag, utan_nollor, 0, 0, 0, tecken))
            elif ut_typ in ("date", "gMonthDay", "gYearMonth") and monster is not None:
                rader.append(datum(nr, namn, monster, ut_typ))
            else:
                raise SystemExit(f"register {nr}: formatet {namn} ({ut_typ}) har inget recept i scripts/format_registry.py")
    return rader


def strang(text: str) -> str:
    """En sträng i källkoden. Allt utom vanliga tecken skrivs som \\u{..}, så att filen går att läsa överallt."""
    ut = '"'
    for c in text:
        if c in '"\\':
            ut += "\\" + c
        elif " " <= c <= "~":
            ut += c
        else:
            ut += "\\u{%x}" % ord(c)
    return ut + '"'


def block() -> str:
    rader = tabell()
    monster = list(dict.fromkeys(r[2] for r in rader if r[2] is not None))
    ut = [START]
    for nr, datum_, _, _ in REGISTER:
        ut.append(f'const REGISTER{nr}: &str = "http://www.xbrl.org/inlineXBRL/transformation/{datum_}";')
    ut.append("/// Formaten: (register, namn, mönstrets plats i PATTERNS eller NONE, slag, grupperna för dag, månad och år,")
    ut.append("/// en grupp till, och månadernas bokstäver eller tecknen formatet tar bort). Slagen står vid `later_format`.")
    ut.append(f"const FORMATS: [(u8, &str, usize, u8, u8, u8, u8, u8, &str); {len(rader)}] = [")
    for nr, namn, m, slag, a, b, c, e, text in rader:
        plats = "NONE" if m is None else str(monster.index(m))
        ut.append(f"    ({nr}, {strang(namn)}, {plats}, {slag}, {a}, {b}, {c}, {e}, {strang(text)}),")
    ut.append("];")
    ut.append("/// Registrens mönster, ordagrant, med parenteser tillagda om dag, månad och år.")
    ut.append(f"const PATTERNS: [&str; {len(monster)}] = [")
    for m in monster:
        ut.append(f"    {strang(m)},")
    ut.append("];")
    ut.append(SLUT)
    return "\n".join(ut)


def main() -> int:
    def nytt() -> tuple[str, int]:
        text = block()
        return text, text.count("\n    (")
    return source_block.kor((__doc__ or "").splitlines()[0], "formatregistren", "format", START, SLUT, hamta, nytt)


if __name__ == "__main__":
    sys.exit(main())
