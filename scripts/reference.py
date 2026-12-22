#!/usr/bin/env python3
"""Facit: alla fakta som Arelle läser ur urvalets årsredovisningar, en fil per rapport.

    .venv/bin/python scripts/reference.py [--processes 6] [--only 5]

Varje paket i expected/sample.txt läses med Arelle (samma version som i .venv), och varje faktum skrivs med namn,
period, företag, dimensioner, enhet, noggrannhet och värde efter skala och tecken, till data/reference/<paket>.json
(utanför git). expected/checksums.txt (i git) får en rad per rapport med filens sha256 och antal fakta, så att facit
inte kan ändras utan att det syns. Det är det läsaren mäts mot: inget faktum får saknas och inget får tillkomma.

Sveriges taxonomi använder tupler, och dem tillåter inte standardformatet xBRL-JSON, så Arelles egen export dit
går inte att använda (provat 19 december 2026: arelleOIMsaver:tuplesNotAllowed). Därför skrivs fakta här, ur
Arelles modell, och ett faktum i en tupel bär tupelns namn och nummer.

Arelle läser med SEC:s tillägg laddat (github.com/Arelle/EDGAR, formatdelen, i data/edgar; scripts/sec_formats.py
--fetch hämtar den): utan det kan Arelle inte SEC:s egna format (ixt-sec) och lämnar de värdena tomma.
--resume läser inte om paket som redan har en fil i facit.
"""
import argparse
import hashlib
import json
import multiprocessing
import os
import re
import sys
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from archive import paketets_vag

if TYPE_CHECKING:
    from arelle.Cntlr import Cntlr

ROT = Path(__file__).resolve().parent.parent
UT = ROT / "data" / "reference"
os.environ["XDG_CONFIG_HOME"] = str(ROT / "data" / "arelle-config")

EDGAR = ROT / "data" / "edgar" / "EDGAR" / "transform"

_cntlr = None
_tillagg = False
_fortsatt = False
MAL = re.compile(rb"""<[\w.-]+:(?:nonNumeric|nonFraction|fraction|tuple)\b[^>]*?\starget\s*=\s*["']([^"']*)["']""")


def _namn(q) -> str:
    """Namnet som {namnrymd}lokalnamn, så att facit inte beror på vilket prefix rapporten valt."""
    return f"{{{q.namespaceURI}}}{q.localName}"


def _tal(v) -> str | None:
    """Talet i en enda skrivning: inga avslutande nollor och ingen exponent. Oändligt och inget tal skrivs som XML
    Schema skriver dem (INF, -INF och NaN; SEC:s format numinf, numneginf och numnan ger dem)."""
    if not isinstance(v, Decimal):
        try:
            v = Decimal(str(v))
        except (ArithmeticError, ValueError):
            return None
    if not v.is_finite():
        return "NaN" if v.is_nan() else "-INF" if v < 0 else "INF"
    s = format(v.normalize(), "f")
    return "0" if s in ("-0", "") else s


def _period(c) -> dict[str, str]:
    if c.isForeverPeriod:
        return {"slag": "alltid"}
    if c.isInstantPeriod:
        # Arelle lägger ett dygn på en tidpunkt utan klockslag; instantDatetime är slutet av dagen.
        return {"slag": "tidpunkt", "tid": c.instantDatetime.isoformat()}
    return {"slag": "tidsrymd", "fran": c.startDatetime.isoformat(), "till": c.endDatetime.isoformat()}


def _dimensioner(c) -> dict[str, str]:
    ut = {}
    for dim, v in c.qnameDims.items():
        if v.isExplicit:
            ut[_namn(dim)] = _namn(v.memberQname)
        else:
            ut[_namn(dim)] = "typad:" + (v.typedMember.stringValue if v.typedMember is not None else "")
    return dict(sorted(ut.items()))


def _enhet(u) -> dict[str, list[str]]:
    tal, namnare = u.measures
    return {"tal": sorted(_namn(m) for m in tal), "namnare": sorted(_namn(m) for m in namnare)}


def _faktum(f, tupel: list[list[object]]) -> dict[str, object]:
    d: dict[str, object] = {"namn": _namn(f.qname)}
    if tupel:
        d["tupel"] = tupel
    if f.isNil:
        d["nil"] = True
    c = f.context
    if c is not None:
        scheme, ident = c.entityIdentifier
        d["foretag"] = [scheme, ident]
        d["period"] = _period(c)
        dims = _dimensioner(c)
        if dims:
            d["dimensioner"] = dims
    if f.isNumeric or (f.concept is None and f.localName in ("nonFraction", "fraction")):
        if f.unit is not None:
            d["enhet"] = _enhet(f.unit)
        if f.decimals is not None:
            d["decimaler"] = str(f.decimals)
        if f.precision is not None:
            d["precision"] = str(f.precision)
        if not f.isNil:
            d["tal"] = _tal(f.xValue if f.xValid >= 4 else f.value)
    elif not f.isNil:
        d["varde"] = f.value
        if f.xmlLang:
            d["sprak"] = f.xmlLang
    return d


def _samla(fakta, tupel: list[list[object]], ut: list[dict[str, object]]) -> None:
    """Ett faktum i en tupel bär tupelns namn och nummer: den n:te tupeln med det namnet på sin nivå, räknat från 1."""
    raknare: dict[str, int] = {}
    for f in fakta:
        if f.isTuple:
            namn = _namn(f.qname)
            raknare[namn] = raknare.get(namn, 0) + 1
            ut.append({"namn": namn, "tupel": tupel, "arTupel": True} if tupel else {"namn": namn, "arTupel": True})
            _samla(f.modelTupleFacts, tupel + [[namn, raknare[namn]]], ut)
        else:
            ut.append(_faktum(f, tupel))


def _anmal_paket(cntlr: "Cntlr", zipvag: Path) -> None:
    """Ett rapportpaket med egen taxonomi (ESEF) pekar ut den med företagets webbadress, och paketets katalog säger
    var i paketet filerna ligger. Arelle följer katalogen först när paketet är anmält."""
    from arelle import PackageManager
    PackageManager.init(cntlr, loadPackagesConfig=False)
    PackageManager.addPackage(cntlr, str(zipvag))
    PackageManager.rebuildRemappings(cntlr)


def _andra_mal(zipvag: Path, namn: str) -> list[str]:
    """Målen med namn som dokumentets fakta pekar ut (attributet target). De flesta dokument har inga."""
    with zipfile.ZipFile(zipvag) as z:
        text = z.read(namn)
    return sorted({m.decode("utf-8", "replace") for m in MAL.findall(text) if m})


def _fakta_i(cntlr: "Cntlr", vag: str, mal: str | None) -> tuple[list[dict[str, object]], list[str]] | None:
    """Fakta och larm för ett dokument och ett mål, eller None när Arelle inte kunde läsa det. Ett mål med namn
    läser Arelle först med tillägget inlineXbrlDocumentSet; fakta i det får nyckeln mal."""
    global _tillagg
    if mal is not None and not _tillagg:
        from arelle import PluginManager
        PluginManager.addPluginModule("inlineXbrlDocumentSet")
        PluginManager.reset()
        _tillagg = True
    modell = cntlr.modelManager.load(vag) if mal is None else cntlr.modelManager.load(vag, ixdsTarget=mal)
    try:
        if modell is None or modell.modelDocument is None:
            return None
        fakta: list[dict[str, object]] = []
        _samla(modell.facts, [], fakta)
        if mal is not None:
            for d in fakta:
                d["mal"] = mal
        return fakta, sorted({kod for kod in (modell.errors or []) if isinstance(kod, str)})
    finally:
        if modell is not None:
            cntlr.modelManager.close(modell)
        rensa = getattr(cntlr.logHandler, "clearLogBuffer", None)
        if rensa is not None:
            rensa()


def las_fil(zipvag: Path, ut: Path) -> None:
    """Läser ett paket som ligger var som helst och skriver dess facit till mappen ut."""
    global UT
    UT = ut
    _las(zipvag.name, zipvag)


def _las(paket: str, vag: Path | None = None) -> tuple[str, int, int, str]:
    """Läser ett paket och skriver dess facit. Ger (paket, antal fakta, antal dokument, fel)."""
    global _cntlr
    from arelle import Cntlr
    if _cntlr is None:
        _cntlr = Cntlr.Cntlr(logFileName="logToBuffer")
        _cntlr.webCache.workOffline = False
        from arelle import PluginManager
        PluginManager.init(_cntlr, loadPluginConfig=False)
        if PluginManager.addPluginModule(str(EDGAR)) is None:
            raise SystemExit(f"{EDGAR} saknas: kör scripts/sec_formats.py --fetch")
        PluginManager.reset()
        _cntlr.modelManager.loadCustomTransforms()
    zipvag = vag or paketets_vag(ROT, paket)
    klar = UT / (paket[:-4] + ".json")
    if _fortsatt and klar.exists():
        gammal = json.loads(klar.read_text(encoding="utf-8"))
        return paket, sum(len(d["fakta"]) for d in gammal["dokument"]), len(gammal["dokument"]), gammal["fel"]
    dokument = []
    fel = ""
    antal = 0
    with zipfile.ZipFile(zipvag) as z:
        inre = sorted(n for n in z.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
        ar_taxonomipaket = any(n.endswith("META-INF/taxonomyPackage.xml") for n in z.namelist())
    if ar_taxonomipaket:
        _anmal_paket(_cntlr, zipvag)
    for n in inre:
        try:
            fakta: list[dict[str, object]] = []
            larm: set[str] = set()
            for mal in [None, *_andra_mal(zipvag, n)]:
                svar = _fakta_i(_cntlr, str(zipvag / n), mal)
                if svar is None:
                    fel += f"{n}: Arelle kunde inte läsa dokumentet; "
                    break
                fakta += svar[0]
                larm |= set(svar[1])
            else:
                fakta.sort(key=lambda d: json.dumps(d, ensure_ascii=False, sort_keys=True))
                dokument.append({"dokument": n, "fakta": fakta, "arelleLarm": sorted(larm)})
                antal += len(fakta)
        except Exception as e:  # ett paket som Arelle inte klarar ska synas i facit, inte stoppa de andra 299
            fel += f"{n}: {type(e).__name__}: {e}; "
    UT.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"paket": paket, "dokument": dokument, "fel": fel.strip()}, ensure_ascii=False,
                      sort_keys=True, indent=1)
    (UT / (paket[:-4] + ".json")).write_text(text + "\n", encoding="utf-8")
    return paket, antal, len(dokument), fel.strip()

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--processes", type=int, default=6)
    ap.add_argument("--only", type=int, default=0, help="läs bara de första N paketen (för att prova)")
    ap.add_argument("--sample", default="sample", help="urvalets namn; ett annat än sample skrivs till data/reference-<namn>")
    ap.add_argument("--resume", action="store_true", help="läs inte om paket som redan har en fil i facit")
    a = ap.parse_args()
    global UT, _fortsatt
    _fortsatt = a.resume
    if a.sample != "sample":
        UT = ROT / "data" / f"reference-{a.sample}"
    paket = (ROT / "expected" / f"{a.sample}.txt").read_text(encoding="utf-8").split()
    saknas = [p for p in paket if not paketets_vag(ROT, p).exists()]
    if saknas:
        print(f"{len(saknas)} paket i urvalet saknas i data/samples och i lagret: kör scripts/sample.py först", file=sys.stderr)
        return 1
    if a.only:
        paket = paket[:a.only]
    with multiprocessing.Pool(a.processes) as pool:
        svar = sorted(pool.imap_unordered(_las, paket))
    rader = []
    for p, antal, dok, fel in svar:
        summa = hashlib.sha256((UT / (p[:-4] + ".json")).read_bytes()).hexdigest()
        rader.append(f"{summa}  {antal:6d}  {dok}  {p}")
    med_fel = [(p, fel) for p, _, _, fel in svar if fel]
    utan = [p for p, antal, _, fel in svar if antal == 0 and not fel]
    if not a.only:
        (ROT / "expected" / ("checksums.txt" if a.sample == "sample" else f"checksums-{a.sample}.txt")).write_text("\n".join(rader) + "\n", encoding="utf-8")
    print(f"{len(svar)} paket, {sum(d for _, _, d, _ in svar)} dokument, {sum(n for _, n, _, _ in svar)} fakta; "
          f"{len(med_fel)} paket med fel, {len(utan)} utan fakta")
    for p, fel in med_fel[:10]:
        print(f"  fel {p}: {fel[:200]}", file=sys.stderr)
    return 1 if med_fel else 0


if __name__ == "__main__":
    sys.exit(main())
