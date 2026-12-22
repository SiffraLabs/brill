#!/usr/bin/env python3
"""Skriver läsarens tabell över vilka attribut varje XHTML-element får och måste ha, ur schemat för Inline XBRL 1.1.

    python3 scripts/xhtml_schema.py            # kontrollerar att tabellen i src/main.rt är den schemat ger
    python3 scripts/xhtml_schema.py --write    # skriver om tabellen i src/main.rt
    python3 scripts/xhtml_schema.py --fetch    # hämtar schemat först, om det saknas

Ett Inline XBRL-dokument ska följa schemat http://www.xbrl.org/2013/inlineXBRL/xhtml-inlinexbrl-1_1.xsd, som är
XHTML i moduler (44 filer) med ix-elementen tillagda. Läsaren har ingen schemakontroll i sig. Skriptet frågar i
stället en riktig schemakontroll (libxml2, genom Pythonpaketet lxml) en gång per element och attribut: får elementet
ha attributet, och vilka attribut måste det ha? Svaren skrivs som en tabell mellan två markeringar i src/main.rt.
Attribut med typerna xs:NMTOKENS och xs:IDREFS (class och headers) får enligt XML Schema inte vara tomma; libxml2
prövar inte det, så de läses ur schemats filer.

Schemakontrollen når bara ett element som står på en plats schemat tillåter. FORFADER säger därför var elementen
prövas (förfäderna från body räknat, eller en mall där @ är elementet); övriga prövas i en div i body och de i I_HEAD
i head. Skriptet stannar om schemakontrollen inte når ett element. Ix-elementen kontrollerar läsaren för sig.

Schemat hämtas till data/xhtmlschema (utanför git) och filerna kontrolleras mot en sha256 över alla. Slutkod 0
bara när tabellen i src/main.rt är exakt den som schemat ger.
"""
import hashlib
import re
import sys
import urllib.parse
from importlib import import_module
from pathlib import Path

import source_block


etree = import_module("lxml.etree")
ROT = Path(__file__).resolve().parent.parent
MAPP = ROT / "data" / "xhtmlschema"
ROTFIL = "http://www.xbrl.org/2013/inlineXBRL/xhtml-inlinexbrl-1_1.xsd"
SHA256 = "4f0472e5a4942843f6d6b9c4756f8a5a92699bd930e4248026df0cb736c46734"
START = "// >>> xhtmlschema: skrivet av scripts/xhtml_schema.py ur schemat för Inline XBRL 1.1, ändra inte för hand"
SLUT = "// <<< xhtmlschema"
XHTML = "http://www.w3.org/1999/xhtml"

I_HEAD = ["base", "link", "meta", "script", "style", "title"]
FORFADER = {
    "area": "div map", "caption": "div table", "col": "div table", "colgroup": "div table", "tbody": "div table",
    "tfoot": "div table", "thead": "div table", "tr": "div table", "td": "div table tr", "th": "div table tr",
    "dd": "div dl", "dt": "div dl", "legend": "div fieldset", "li": "div ul", "optgroup": "div select",
    "option": "div select", "param": "div object", "div": "",
    "rb": "<div><ruby>@<rt/></ruby></div>", "rt": "<div><ruby><rb/>@</ruby></div>",
    "rp": "<div><ruby><rb/>@<rt/><rp/></ruby></div>",
}


def lokalt(adress: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", adress.partition("://")[2])


def hamta() -> None:
    """Hämtar schemat och de filer det pekar på från http://www.xbrl.org till data/xhtmlschema, om de saknas.
    Hänvisningarna mellan filerna skrivs om till de lokala namnen, så att schemat går att läsa utan nät."""
    if (MAPP / lokalt(ROTFIL)).exists():
        return
    MAPP.mkdir(parents=True, exist_ok=True)
    ko, hamtade = [ROTFIL], {}
    while ko:
        adress = ko.pop()
        if adress in hamtade or " " in adress:
            continue
        hamtade[adress] = source_block.hamta_adress(adress.replace("http://", "https://")).decode("utf-8")
        ko += [urllib.parse.urljoin(adress, m) for m in re.findall(r'schemaLocation="([^"]+)"', hamtade[adress])]
    for adress, text in hamtade.items():
        def lokal(m: re.Match[str], adress: str = adress) -> str:
            mal = urllib.parse.urljoin(adress, m.group(1))
            return f'schemaLocation="{lokalt(mal) if mal in hamtade else m.group(1)}"'
        (MAPP / lokalt(adress)).write_text(re.sub(r'schemaLocation="([^"]+)"', lokal, text), encoding="utf-8")


def filer() -> list[Path]:
    alla = sorted(MAPP.glob("*.xsd"))
    if not alla:
        raise SystemExit(f"{MAPP} saknar schemat: kör scripts/xhtml_schema.py --fetch")
    summa = hashlib.sha256()
    for f in alla:
        summa.update(f.name.encode("utf-8") + b"\0" + f.read_bytes() + b"\0")
    if summa.hexdigest() != SHA256:
        raise SystemExit(f"schemat i {MAPP} har sha256 {summa.hexdigest()}, väntade {SHA256}: inte det schema tabellen skrevs ur")
    return alla


def prov(namn: str, attribut: str) -> object:
    """Ett dokument där elementet står på en plats schemat tillåter, med attributet."""
    sjalv = f"<{namn} {attribut}/>"
    huvud, kropp = "<head><title>t</title></head>", "<body><div>d</div></body>"
    if namn == "html":
        return etree.fromstring(f'<html xmlns="{XHTML}" {attribut}>{huvud}{kropp}</html>')
    if namn == "head":
        huvud = f"<head {attribut}><title>t</title></head>"
    elif namn == "title":
        huvud = f"<head><title {attribut}>t</title></head>"
    elif namn in I_HEAD:
        huvud = f"<head><title>t</title>{sjalv}</head>"
    elif namn == "body":
        kropp = f"<body {attribut}><div>d</div></body>"
    else:
        plats = FORFADER.get(namn, "div")
        if "@" not in plats:
            vag = plats.split()
            plats = "".join(f"<{v}>" for v in vag) + "@" + "".join(f"</{v}>" for v in reversed(vag))
        kropp = "<body>" + plats.replace("@", sjalv) + "</body>"
    return etree.fromstring(f'<html xmlns="{XHTML}">{huvud}{kropp}</html>')


def tabell() -> tuple[list[tuple[str, str, str]], list[str]]:
    """Per element: namnet, attributen det får ha och dem det måste ha. Och attributen som inte får vara tomma."""
    alla = filer()
    schema = etree.XMLSchema(etree.parse(str(MAPP / lokalt(ROTFIL))))
    element: set[str] = set()
    attribut: set[str] = set()
    listor: set[str] = set()
    for f in alla:
        text = f.read_text(encoding="utf-8")
        if 'targetNamespace="http://www.xbrl.org/2013/inlineXBRL"' in text or "XMLSchema" in f.name or f.name.endswith("xml.xsd"):
            continue
        element |= set(re.findall(r'<xs:element[^>]*\bname="([^"]+)"', text))
        attribut |= {a for a in re.findall(r'<xs:attribute[^>]*\bname="([^"]+)"', text) if "." not in a}
        listor |= set(re.findall(r'<xs:attribute[^>]*\bname="([^"]+)"[^>]*\btype="xs:(?:NMTOKENS|IDREFS|ENTITIES)"', text))
    element.add("html")
    rader = []
    for namn in sorted(element):
        def fel(attr: str, namn: str = namn) -> list[str]:
            schema.validate(prov(namn, attr))
            return [str(e.message) for e in schema.error_log if f"Element '{{{XHTML}}}{namn}'" in str(e.message)]
        if not any("attribute 'zzz'" in m for m in fel('zzz="1"')):
            raise SystemExit(f"schemakontrollen når inte elementet {namn}: lägg dess plats i FORFADER")
        far = [a for a in sorted(attribut) if not any(f"attribute '{a}': The attribute '{a}' is not allowed" in m
                                                     for m in fel(f'{a}="1"'))]
        maste = sorted(set(re.findall(r"The attribute '([^']+)' is required but missing", " ".join(fel("")))))
        rader.append((namn, " ".join(far), " ".join(maste)))
    return rader, sorted(listor)


def block() -> str:
    rader, listor = tabell()
    ut = [START,
          "/// XHTML-elementen i schemat: namnet, attributen utan namnrymd som elementet får ha och dem det måste ha.",
          f"const XHTML_ELEMENTS: [(&str, &str, &str); {len(rader)}] = ["]
    for namn, far, maste in rader:
        ut.append(f'    ("{namn}", " {far} ", " {maste} "),')
    ut.append("];")
    ut.append("/// Attribut som är listor av namn (xs:NMTOKENS, xs:IDREFS) och därför inte får vara tomma.")
    ut.append(f'const XHTML_LISTS: &str = " {" ".join(listor)} ";')
    ut.append(SLUT)
    return "\n".join(ut)


def main() -> int:
    def nytt() -> tuple[str, int]:
        text = block()
        return text, text.count('\n    ("')
    return source_block.kor((__doc__ or "").splitlines()[0], "XHTML-schemat", "element", START, SLUT, hamta, nytt)


if __name__ == "__main__":
    sys.exit(main())
