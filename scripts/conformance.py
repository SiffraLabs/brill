#!/usr/bin/env python3
"""Kör XBRL Internationals provsamling för Inline XBRL 1.1 mot läsaren och skriver hur många fall som går igenom.

    python3 scripts/conformance.py [--fetch] [--show 20] [--only <del av namnet>] [--list] [--results <fil>]

Facit är provsamlingens eget väntade resultat, inte Arelle. Ett fall som ska vara giltigt går igenom när läsaren
inte anmäler något fel och varje måldokument är lika med provsamlingens väntade dokument. Fakta: namn, företag,
period, segment och scenario, enhet, noggrannhet, värde, bråk, nil, id, övriga attribut och tuplernas innehåll i
ordning. Länkar från fakta till fotnoter och till andra fakta: länkroll, bågroll, ordning, vilka fakta länken går
från och till, och fotnotens roll, språk, rubrik, övriga attribut och innehåll. Tal jämförs som tal och text med
blanktecknen hopslagna, eftersom de väntade dokumenten är omindenterade. Hänvisningarna till taxonomin (schemaRef,
roleRef) jämförs inte.

Ett fall som ska vara ogiltigt går igenom bara när läsaren ger just de felkoder provsamlingen väntar sig: varje
väntad kod ska ges, som den är eller genom en rad i expected/error-codes.txt (läsarens namn på samma regel, med skälet),
och läsaren får inte ge någon kod därutöver, utom dem som står för fallet i expected/error-codes-consequential.txt.

Provsamlingen får kopieras men inte ändras (https://www.xbrl.org/legal), så den ligger i data/conformance utanför
git. --fetch hämtar den från xbrl.org och kontrollerar filens sha256. Slutkod 0 bara när alla fall går igenom,
utom dem som står i expected/conformance-exceptions.txt med skälet.
"""
import argparse
import collections
import hashlib
import http.client
import json
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Collection
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree.ElementTree import Element, ParseError

from defusedxml import ElementTree

from swedish import svenska

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"
NAMN = "inlineXBRL-1.1-conformanceSuite-2020-04-08"
VARD = "www.xbrl.org"
VAG = f"/2020/{NAMN}.zip"
SHA256 = "7fdea8cc03dd42cecb83d7617cfe139eb0537e3088629964ad70c8aeca016e93"
MAPP = ROT / "data" / "conformance"
UNDANTAG = ROT / "expected" / "conformance-exceptions.txt"
LIKA = ROT / "expected" / "error-codes.txt"
FOLJDFEL = ROT / "expected" / "error-codes-consequential.txt"

FALL = "{http://xbrl.org/2008/conformance}"
XBRLI = "{http://www.xbrl.org/2003/instance}"
LINK = "{http://www.xbrl.org/2003/linkbase}"
XBRLDI = "{http://xbrl.org/2006/xbrldi}"
XSI = "{http://www.w3.org/2001/XMLSchema-instance}"
XLINK = "{http://www.w3.org/1999/xlink}"
XMLLANG = "{http://www.w3.org/XML/1998/namespace}lang"
EGNA = {"contextRef", "unitRef", "decimals", "precision", "id", XSI + "nil"}

Faktum = dict[str, object]
Ettfall = tuple[str, bool, list[Path], list[tuple[str | None, Path]], list[str]]


def hamta() -> None:
    """Hämtar provsamlingen från https://www.xbrl.org till data/conformance och packar upp den, om filen är den väntade."""
    MAPP.mkdir(parents=True, exist_ok=True)
    arkiv = MAPP / f"{NAMN}.zip"
    if not arkiv.exists():
        forbindelse = http.client.HTTPSConnection(VARD, timeout=120)
        try:
            forbindelse.request("GET", VAG, headers={"User-Agent": "Mozilla/5.0"})
            svar = forbindelse.getresponse()
            if svar.status != 200:
                raise SystemExit(f"https://{VARD}{VAG} svarade {svar.status}: provsamlingen gick inte att hämta")
            arkiv.write_bytes(svar.read())
        finally:
            forbindelse.close()
    summa = hashlib.sha256(arkiv.read_bytes()).hexdigest()
    if summa != SHA256:
        raise SystemExit(f"{arkiv} har sha256 {summa}, väntade {SHA256}: filen är inte den provsamling proven skrevs mot")
    with zipfile.ZipFile(arkiv) as z:
        z.extractall(MAPP)


def _qnamn(text: str | None, rymder: dict[str, str]) -> str:
    """Ett namn med prefix i elementinnehåll blir {namnrymd}lokalnamn."""
    prefix, _, lokalt = (text or "").strip().rpartition(":")
    return "{" + rymder.get(prefix, "") + "}" + lokalt


def _tal(text: str) -> str:
    """Talet i en enda skrivning, så att 1.50 och 1.5 är lika. Det som inte är ett tal står kvar som det är."""
    try:
        v = Decimal(text.strip())
    except InvalidOperation:
        return "inte ett tal: " + text
    if not v.is_finite():
        return "inte ett tal: " + text
    s = format(v.normalize(), "f")
    return "0" if s in ("-0", "") else s


def _hop(text: str) -> str:
    """Blanktecken i följd som ett mellanslag, och inga i början eller slutet."""
    return " ".join(text.split())


def _trad(e: Element, hop: bool = False) -> object:
    """Ett element som jämförbart träd: namn, attribut i ordning, text och barn."""
    f = _hop if hop else str
    return [e.tag, sorted(e.attrib.items()), f(e.text or ""), [[_trad(b, hop), f(b.tail or "")] for b in e]]


def _uppmarkt(text: str) -> object:
    """Ett värde som bär uppmärkning jämförs som träd, så att citattecken och attributens ordning inte spelar in."""
    try:
        return _trad(ElementTree.fromstring("<r>" + text + "</r>"), hop=True)
    except ParseError:
        return None


def _varden_lika(a: str, b: str) -> bool:
    """Textvärden jämförs med blanktecknen hopslagna: provsamlingens väntade dokument är omindenterade, så samma
    textnod har inte samma indrag där som i källan."""
    if _hop(a) == _hop(b):
        return True
    if "<" not in a or "<" not in b:
        return False
    ta, tb = _uppmarkt(a), _uppmarkt(b)
    return ta is not None and ta == tb


def _text(e: Element | None) -> str:
    return ((e.text if e is not None else "") or "").strip()


def _nyckel(f: object) -> str:
    return json.dumps(f, ensure_ascii=False, sort_keys=True)


def _innehall(e: Element) -> object:
    """En fotnots innehåll som jämförbart träd: texten och barnen, utan fotnotselementet självt."""
    trad = _trad(e, hop=True)
    return trad[2:] if isinstance(trad, list) else trad


def _fotnot(ident: object, roll: object, sprak: object, titel: object, attribut: object, innehall: object) -> str:
    """En fotnot i jämförbar form."""
    return _nyckel({"fotnot": ident, "roll": roll, "sprak": sprak, "titel": titel, "attribut": attribut,
                    "innehall": innehall})


def _ordning(text: str | None) -> str | None:
    return None if text is None else _tal(text)


class Dokument:
    """Ett väntat måldokument: dess fakta och länkar i jämförbar form."""

    def __init__(self, fil: Path) -> None:
        self.rymder: dict[int, dict[str, str]] = {}
        stack: list[dict[str, str]] = [{}]
        rotter: list[Element] = []
        nya: dict[str, str] = {}
        for handelse, sak in ElementTree.iterparse(fil, events=("start-ns", "start", "end")):
            if handelse == "start-ns":
                nya[sak[0]] = sak[1]
            elif handelse == "start":
                stack.append({**stack[-1], **nya})
                nya = {}
                self.rymder[id(sak)] = stack[-1]
                rotter.append(sak)
            else:
                stack.pop()
        if not rotter:
            raise ParseError(f"{fil} har inget element")
        rot = rotter[0]
        self.kontexter = {k.get("id", ""): self._kontext(k) for k in rot.iter(XBRLI + "context")}
        self.enheter = {u.get("id", ""): self._enhet(u) for u in rot.iter(XBRLI + "unit")}
        self.fakta = [self._faktum(e) for e in rot if not e.tag.startswith((LINK, XBRLI))]
        self.lankar = sorted(self._lankar(rot))

    def _lankar(self, rot: Element) -> list[str]:
        """Varje båge i dokumentets footnoteLink, en rad per par av faktum och det bågen pekar på."""
        med_id = {e.get("id") for e in rot.iter() if e.get("id") is not None}
        ut = []
        for lank in rot.iter(LINK + "footnoteLink"):
            etiketter: dict[str | None, list[str]] = collections.defaultdict(list)
            for plats in lank.findall(LINK + "loc"):
                ident = (plats.get(XLINK + "href") or "").rpartition("#")[2]
                etiketter[plats.get(XLINK + "label")].append("faktum " + ident if ident in med_id else "okänt id " + ident)
            for not_ in lank.findall(LINK + "footnote"):
                ovriga = {k: v for k, v in not_.attrib.items() if not k.startswith(XLINK) and k not in ("id", XMLLANG)}
                etiketter[not_.get(XLINK + "label")].append(_fotnot(
                    not_.get("id"), not_.get(XLINK + "role"), not_.get(XMLLANG), not_.get(XLINK + "title"), ovriga,
                    _innehall(not_)))
            for bage in lank.findall(LINK + "footnoteArc"):
                for fran in etiketter[bage.get(XLINK + "from")]:
                    for till in etiketter[bage.get(XLINK + "to")]:
                        ut.append(_nyckel([lank.get(XLINK + "role"), bage.get(XLINK + "arcrole"),
                                           _ordning(bage.get("order")), fran, till]))
        return ut

    def _medlemmar(self, hallare: Element | None) -> list[list[str]]:
        ut = []
        for m in (hallare if hallare is not None else []):
            r = self.rymder[id(m)]
            if m.tag == XBRLDI + "explicitMember":
                ut.append(["uttalad", _qnamn(m.get("dimension"), r), _qnamn(m.text, r)])
            elif m.tag == XBRLDI + "typedMember":
                ut.append(["typad", _qnamn(m.get("dimension"), r), "".join(m.itertext())])
            else:
                ut.append(["annat", json.dumps(_trad(m))])
        return ut

    def _kontext(self, k: Element) -> Faktum:
        ident = k.find(f"{XBRLI}entity/{XBRLI}identifier")
        tid = k.find(f"{XBRLI}period/{XBRLI}instant")
        period: dict[str, str]
        if tid is not None:
            period = {"slag": "tidpunkt", "tid": _text(tid)}
        elif k.find(f"{XBRLI}period/{XBRLI}forever") is not None:
            period = {"slag": "alltid"}
        else:
            period = {"slag": "tidsrymd", "fran": _text(k.find(f"{XBRLI}period/{XBRLI}startDate")),
                      "till": _text(k.find(f"{XBRLI}period/{XBRLI}endDate"))}
        d: Faktum = {"foretag": [ident.get("scheme") if ident is not None else None, _text(ident)], "period": period}
        segment = self._medlemmar(k.find(f"{XBRLI}entity/{XBRLI}segment"))
        scenario = self._medlemmar(k.find(XBRLI + "scenario"))
        if segment:
            d["segment"] = segment
        if scenario:
            d["scenario"] = scenario
        return d

    def _enhet(self, u: Element) -> dict[str, list[str]]:
        r = self.rymder
        delat = u.find(XBRLI + "divide")
        if delat is None:
            return {"tal": sorted(_qnamn(m.text, r[id(m)]) for m in u.findall(XBRLI + "measure")), "namnare": []}
        return {"tal": sorted(_qnamn(m.text, r[id(m)]) for m in delat.findall(f"{XBRLI}unitNumerator/{XBRLI}measure")),
                "namnare": sorted(_qnamn(m.text, r[id(m)]) for m in delat.findall(f"{XBRLI}unitDenominator/{XBRLI}measure"))}

    def _faktum(self, e: Element) -> Faktum:
        d: Faktum = {"namn": e.tag}
        if e.get("id") is not None:
            d["id"] = e.get("id")
        ovriga = {k: v for k, v in e.attrib.items() if k not in EGNA}
        if ovriga:
            d["attribut"] = ovriga
        nil = e.get(XSI + "nil") in ("true", "1")
        if nil:
            d["nil"] = True
        kontext = e.get("contextRef")
        if kontext is None:
            d["arTupel"] = True
            d["barn"] = [self._faktum(b) for b in e]
            return d
        d["kontext"] = self.kontexter.get(kontext, "okänd kontext " + kontext)
        enhet = e.get("unitRef")
        if enhet is None:
            if not nil:
                d["varde"] = "".join(e.itertext())
            return d
        d["enhet"] = self.enheter.get(enhet, "okänd enhet " + enhet)
        for attribut, nyckel in (("decimals", "decimaler"), ("precision", "precision")):
            if e.get(attribut) is not None:
                d[nyckel] = e.get(attribut, "").strip()
        taljare, namnare = e.find(XBRLI + "numerator"), e.find(XBRLI + "denominator")
        if taljare is not None or namnare is not None:
            d["brak"] = {"taljare": _tal(taljare.text or "") if taljare is not None else None,
                         "namnare": _tal(namnare.text or "") if namnare is not None else None}
            for del_, nyckel in ((taljare, "taljarensAttribut"), (namnare, "namnarensAttribut")):
                if del_ is not None and del_.attrib:
                    d[nyckel] = dict(del_.attrib)
        elif not nil:
            d["tal"] = _tal(e.text or "")
        return d


Vantat = list[tuple[str | None, Dokument]]


def _utan_varden(f: object) -> tuple[object, list[str]]:
    """Faktumet utan sina textvärden, och värdena för sig: de får vara lika som uppmärkning."""
    if not isinstance(f, dict):
        return f, []
    varden: list[str] = []
    ut: Faktum = {}
    for k, v in f.items():
        if k == "varde":
            varden.append(v if isinstance(v, str) else json.dumps(v))
        elif k == "barn":
            barn = []
            for b in v if isinstance(v, list) else []:
                skal, bv = _utan_varden(b)
                barn.append(skal)
                varden.extend(bv)
            ut[k] = barn
        elif k == "tal" and isinstance(v, str):
            ut[k] = _tal(v)
        elif k == "brak" and isinstance(v, dict):
            ut[k] = {n: (_tal(t) if isinstance(t, str) else t) for n, t in v.items()}
        else:
            ut[str(k)] = v
    return ut, varden


def fakta_lika(fick: list[object], vantat: list[Faktum]) -> tuple[int, int]:
    """Ger (fakta som saknas, fakta som tillkommit). Ordningen på översta nivån spelar ingen roll, i tupler gör den det."""
    kvar: dict[str, list[list[str]]] = collections.defaultdict(list)
    for f in vantat:
        skal, varden = _utan_varden(f)
        kvar[_nyckel(skal)].append(varden)
    nya = 0
    for f in fick:
        skal, varden = _utan_varden(f)
        kandidater = kvar.get(_nyckel(skal), [])
        for i, v in enumerate(kandidater):
            if len(v) == len(varden) and all(_varden_lika(a, b) for a, b in zip(varden, v, strict=True)):
                del kandidater[i]
                break
        else:
            nya += 1
    return sum(len(v) for v in kvar.values()), nya


def _lista(sak: object) -> list[object]:
    return sak if isinstance(sak, list) else []


def _mal(svar: dict[str, object]) -> dict[str | None, dict[str, object]]:
    """Läsarens mål med sina fakta, länkar och fotnoter, ur dess json."""
    ut: dict[str | None, dict[str, object]] = {}
    for m in _lista(svar.get("mal")):
        if isinstance(m, dict):
            namn = m.get("mal")
            ut[namn if isinstance(namn, str) else None] = m
    return ut


def _alla_id(fakta: list[object]) -> set[str]:
    """Id på fakta i ett mål, också dem som ligger i tupler."""
    ut: set[str] = set()
    for f in fakta:
        if isinstance(f, dict):
            if isinstance(f.get("id"), str):
                ut.add(str(f["id"]))
            ut |= _alla_id(_lista(f.get("barn")))
    return ut


def lasarens_lankar(mal: dict[str, object]) -> list[str]:
    """Läsarens länkar för ett mål i samma form som Dokument.lankar."""
    med_id = _alla_id(_lista(mal.get("fakta")))
    fotnoter: dict[str, str] = {}
    for f in _lista(mal.get("fotnoter")):
        if not isinstance(f, dict):
            continue
        try:
            innehall = _innehall(ElementTree.fromstring("<r>" + str(f.get("varde", "")) + "</r>"))
        except ParseError:
            innehall = "fotnotens innehåll går inte att läsa: " + str(f.get("varde"))
        attribut = f.get("attribut")
        fotnoter[str(f.get("id"))] = _fotnot(
            str(f.get("id")), f.get("roll"), f.get("sprak"), f.get("titel"),
            attribut if isinstance(attribut, dict) else {}, innehall)
    ut = []
    for lank in _lista(mal.get("lankar")):
        if not isinstance(lank, dict):
            continue
        ordning = lank.get("ordning")
        for fran in _lista(lank.get("fran")):
            for till in _lista(lank.get("till")):
                mot = fotnoter.get(str(till)) or ("faktum " + str(till) if till in med_id else "okänt id " + str(till))
                ut.append(_nyckel([lank.get("lankroll"), lank.get("bagroll"),
                                   _ordning(ordning) if isinstance(ordning, str) else None,
                                   "faktum " + str(fran) if fran in med_id else "okänt id " + str(fran), mot]))
    return sorted(ut)


def las_tabell(fil: Path) -> list[tuple[str, str, str]]:
    """En tabell i expected/ med tre fält per rad, skilda med tabbsteg. Rader som börjar med # är förklaring."""
    ut = []
    for nr, rad in enumerate(fil.read_text(encoding="utf-8").splitlines(), 1):
        if rad.strip() and not rad.startswith("#"):
            delar = rad.split("\t")
            if len(delar) != 3 or not all(d.strip() for d in delar):
                raise SystemExit(f"{fil.name} rad {nr}: tre fält med tabbsteg emellan väntas, det sista är skälet")
            ut.append((delar[0].strip(), delar[1].strip(), delar[2].strip()))
    return ut


def lasarens_koder(svar: dict[str, object]) -> list[str]:
    """Felkoderna i läsarens svar, var och en en gång."""
    koder = {str(f.get("kod")) if isinstance(f, dict) else "utan kod" for f in _lista(svar.get("fel"))}
    return sorted(koder)


def bedom_koder(vantade: Collection[str], fick: Collection[str], lika: Collection[tuple[str, str]] = (),
                foljdfel: Collection[str] = ()) -> tuple[str, set[tuple[str, str]], set[str]]:
    """Jämför läsarens felkoder med de väntade. lika är par (provsamlingens kod, läsarens kod) som betyder samma
    regel, foljdfel de koder läsaren får ge därutöver i det här fallet. Ger ("" eller vad som skiljer, paren som
    användes, följdfelen som användes)."""
    if not vantade:
        return "fallet har ingen väntad felkod att jämföra med", set(), set()
    if not fick:
        return "läsaren anmälde inget fel på ett fall som ska vara ogiltigt", set(), set()
    tackta: set[str] = set()
    anvanda: set[tuple[str, str]] = set()
    anvanda_foljdfel: set[str] = set()
    utover = []
    for kod in sorted(fick):
        genom = {(v, l) for v, l in lika if l == kod and v in vantade}
        if kod in vantade or genom:
            tackta |= {kod} & set(vantade) | {v for v, _ in genom}
            anvanda |= genom
        elif kod in foljdfel:
            anvanda_foljdfel.add(kod)
        else:
            utover.append(kod)
    saknas = sorted(set(vantade) - tackta)
    skillnader = []
    if saknas:
        skillnader.append("väntad felkod saknas: " + ", ".join(saknas))
    if utover:
        skillnader.append("läsaren ger en kod som inte väntas: " + ", ".join(utover))
    if skillnader:
        skillnader.append("läsaren gav " + ", ".join(sorted(fick)))
    return "; ".join(skillnader), anvanda, anvanda_foljdfel


def bedom(vantat_giltigt: bool, svar: dict[str, object] | None, vantade: Vantat, koder: Collection[str] = (),
          lika: Collection[tuple[str, str]] = (), foljdfel: Collection[str] = ()) -> str:
    """Ger "" när fallet går igenom, annars vad som skiljer. svar är läsarens json, eller None när den gav upp.
    koder är felkoderna som väntas av ett ogiltigt fall."""
    if svar is None:
        return "läsaren kraschade eller hängde"
    fel = svar.get("fel")
    if not vantat_giltigt:
        return bedom_koder(koder, lasarens_koder(svar), lika, foljdfel)[0]
    if fel:
        return "läsaren anmälde fel på ett giltigt fall: " + json.dumps(fel, ensure_ascii=False)[:300]
    mal = _mal(svar)
    skillnader = []
    for namn, dokument in vantade:
        if namn not in mal:
            skillnader.append(f"målet {namn or 'utan namn'} saknas")
            continue
        fick = mal.pop(namn)
        saknas, nya = fakta_lika(_lista(fick.get("fakta")), dokument.fakta)
        if saknas or nya:
            skillnader.append(f"målet {namn or 'utan namn'}: {saknas} fakta saknas, {nya} har tillkommit")
        lankar = collections.Counter(lasarens_lankar(fick))
        vantade_lankar = collections.Counter(dokument.lankar)
        if lankar != vantade_lankar:
            skillnader.append(f"målet {namn or 'utan namn'}: {sum((vantade_lankar - lankar).values())} länkar till "
                              f"fotnoter eller fakta saknas, {sum((lankar - vantade_lankar).values())} har tillkommit")
    skillnader += [f"målet {namn or 'utan namn'} finns inte i det väntade resultatet" for namn in mal]
    return "; ".join(skillnader)


def alla_fall(rot: Path) -> list[Ettfall]:
    """Provsamlingens fall: (namn, ska vara giltigt, dokumenten, väntade måldokument med målets namn)."""
    ut: list[Ettfall] = []
    for t in ElementTree.parse(rot / "index.xml").getroot().iter("testcase"):
        namn = t.get("uri", "")
        fil = rot / "tests" / namn
        for v in ElementTree.parse(fil).getroot().findall(FALL + "variation"):
            resultat = v.find(FALL + "result")
            if resultat is None:
                continue
            dokument = [fil.parent / _text(i) for i in v.findall(f"{FALL}data/{FALL}instance")]
            vantade = [(i.get("target"), fil.parent / _text(i)) for i in resultat.findall(FALL + "instance")]
            koder = sorted({_text(e) for e in resultat.findall(FALL + "error")})
            ut.append((namn[:-4], resultat.get("expected") == "valid", dokument, vantade, koder))
    return ut


def kor(dokument: list[Path], ut: Path) -> dict[str, object] | None:
    """Läsarens svar på en mängd dokument: dess json, felen vid slutkod 1, eller None när den kraschade eller hängde."""
    ut.unlink(missing_ok=True)
    try:
        svar = subprocess.run([str(LASARE), "set", str(ut), "fall", *map(str, dokument)], capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        return None
    if svar.returncode not in (0, 1):
        return None
    try:
        last = svenska(json.loads(ut.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        last = None
    if svar.returncode == 1:
        if isinstance(last, dict) and last.get("fel"):
            return last
        return {"fel": [{"kod": "utan kod", "om": svar.stderr.decode("utf-8", "replace").strip() or "slutkod 1"}]}
    return last if isinstance(last, dict) else None


def undantag() -> dict[str, str]:
    """Fallen som inte går igenom, med skälet: en rad per fall, namnet, ett tabbsteg och skälet."""
    ut = {}
    if UNDANTAG.exists():
        for rad in UNDANTAG.read_text(encoding="utf-8").splitlines():
            if rad.strip() and not rad.startswith("#"):
                namn, _, skal = rad.partition("\t")
                ut[namn.strip()] = skal.strip()
    return ut


def kor_alla(fall: list[Ettfall]) -> tuple[dict[str, dict[str, list[int]]], list[tuple[str, str]], list[str]]:
    """Kör fallen. Ger talen per område ({område: {"giltiga": [går igenom, antal], "ogiltiga": [...]}}), fallen som
    inte går igenom med vad som skiljer, och rader i tabellerna som inget fall behövde."""
    lika = las_tabell(LIKA)
    foljdfel = las_tabell(FOLJDFEL)
    par = {(v, l) for v, l, _ in lika}
    omraden: dict[str, dict[str, list[int]]] = {}
    inte: list[tuple[str, str]] = []
    anvanda_par: set[tuple[str, str]] = set()
    anvanda_foljdfel: set[tuple[str, str]] = set()
    with tempfile.TemporaryDirectory() as t:
        for namn, giltigt, dokument, vantade, koder in fall:
            tal = omraden.setdefault(namn.partition("/")[0], {"giltiga": [0, 0], "ogiltiga": [0, 0]})
            rad = tal["giltiga" if giltigt else "ogiltiga"]
            rad[1] += 1
            svar = kor(dokument, Path(t) / "ut.json")
            egna = {k for f, k, _ in foljdfel if f == namn}
            try:
                skillnad = bedom(giltigt, svar, [(mal, Dokument(fil)) for mal, fil in vantade], koder, par, egna)
            except (ParseError, OSError) as e:
                skillnad = f"det väntade resultatet går inte att läsa: {e}"
            if not giltigt and svar is not None:
                _, a, b = bedom_koder(koder, lasarens_koder(svar), par, egna)
                anvanda_par |= a
                anvanda_foljdfel |= {(namn, k) for k in b}
            if skillnad:
                inte.append((namn, skillnad))
            else:
                rad[0] += 1
    korda = {f[0] for f in fall}
    onodiga = [f"{LIKA.name}: {v} = {l} används inte av något fall" for v, l in sorted(par - anvanda_par)]
    onodiga += [f"{FOLJDFEL.name}: {f} behöver inte {k}" for f, k, _ in foljdfel
                if f in korda and (f, k) not in anvanda_foljdfel]
    return omraden, inte, onodiga


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fetch", action="store_true", help="hämta provsamlingen först, om den saknas")
    ap.add_argument("--show", type=int, default=20, help="hur många fall som inte går igenom som skrivs ut")
    ap.add_argument("--only", default="", help="kör bara fall vars namn innehåller texten")
    ap.add_argument("--list", action="store_true", help="skriv alla fall som inte går igenom, ett per rad")
    ap.add_argument("--results", type=Path, help="skriv talen per område och fallen som inte går igenom som json")
    a = ap.parse_args()
    rot = MAPP / NAMN
    if a.fetch and not (rot / "index.xml").exists():
        hamta()
    if not (rot / "index.xml").exists():
        print("provsamlingen saknas i data/conformance: kör scripts/conformance.py --fetch", file=sys.stderr)
        return 1
    fall = [f for f in alla_fall(rot) if a.only in f[0]]
    kanda = undantag()
    omraden, inte, onodiga = kor_alla(fall)
    inte_namn = {n for n, _ in inte}
    ovantat_genom = sorted(n for n in kanda if n in {f[0] for f in fall} and n not in inte_namn)
    okanda = [(n, s) for n, s in inte if n not in kanda]
    for namn, skillnad in (inte if a.list else okanda[:a.show]):
        print(f"  {namn}: {skillnad}" + (f" [undantag: {kanda[namn]}]" if namn in kanda else ""))
    for namn in ovantat_genom:
        print(f"  {namn} går igenom men står i {UNDANTAG.name}: ta bort raden")
    if not a.only:
        for rad in onodiga:
            print(f"  {rad}: ta bort raden")
    else:
        onodiga = []
    giltiga = [sum(o["giltiga"][k] for o in omraden.values()) for k in (0, 1)]
    ogiltiga = [sum(o["ogiltiga"][k] for o in omraden.values()) for k in (0, 1)]
    if a.results:
        a.results.write_text(json.dumps({
            "provsamling": NAMN, "sha256": SHA256, "fall": len(fall), "gar_igenom": giltiga[0] + ogiltiga[0],
            "giltiga": giltiga, "ogiltiga": ogiltiga, "omraden": omraden,
            "inte_igenom": [{"fall": n, "skillnad": s, "undantag": kanda.get(n)} for n, s in sorted(inte)],
        }, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"provsamlingen, uttag av fakta: {giltiga[0] + ogiltiga[0]} av {len(fall)} fall går igenom "
          f"({giltiga[0]} av {giltiga[1]} giltiga ger väntade fakta, länkar och fotnoter, "
          f"{ogiltiga[0]} av {ogiltiga[1]} ogiltiga ger väntad felkod); "
          f"{len(inte) - len(okanda)} undantag med skäl, {len(okanda)} oförklarade")
    return 1 if okanda or ovantat_genom or onodiga or not fall else 0


if __name__ == "__main__":
    sys.exit(main())
