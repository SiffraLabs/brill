#!/usr/bin/env python3
"""Kör läsaren på ett sample i en enda körning och gör om posterna till facits form.

    python3 scripts/records.py [--sample sample2] [--format csv|ndjson|json]

Läsaren får alla urvalets paket i en körning (brill extract, alla kärnor) och skriver en post per faktum till
data/records-<sample>.<format>, felen till data/records-<sample>.fel och kvalitetsrapporten till data/records-<sample>.rapport.
Posterna läses sedan med Pythons csv eller json, utan egen tolkning av filen, och varje post görs om till ett faktum
i facits form (scripts/reference.py) i data/output-records-<sample>/, en fil per paket. Den enda inställningen är
csv.field_size_limit: csv tar annars inte fält över 131 072 tecken, och noterna är ibland längre. Jämförs den
mappen med facit (scripts/compare.py) och blir lika, bär posterna samma fakta som Arelle ger.
"""
import argparse
import csv
import itertools
import json
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from archive import paketets_vag

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"
KOLUMNER = ["package", "document", "target", "seq", "entity_scheme", "entity_id", "period_type", "period_start", "period_end",
            "concept", "tuple", "dimensions", "type", "nil", "unit", "decimals", "precision", "value", "text", "lang",
            "duplicate", "error"]
FORMAT = ["csv", "ndjson", "json"]
MARKEN = ["", "equal", "rounded", "conflicting"]
csv.field_size_limit(1 << 30)
DAGAR = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
Post = dict[str, object]


def _dagen_efter(datum: str) -> str:
    """Dagen efter, räknad som läsaren och facit gör: ett datum som inte är år-månad-dag lämnas som det står."""
    delar = datum.split("-")
    if len(delar) != 3 or not all(d.isascii() and d.isdigit() for d in delar):
        return datum
    y, m, d = (int(x) for x in delar)
    skott = (y % 4 == 0 and y % 100 != 0) or y % 400 == 0
    dagar = 29 if m == 2 and skott else DAGAR[m - 1] if 1 <= m <= 12 else 31
    d += 1
    if d > dagar:
        d, m = 1, m + 1
        if m > 12:
            m, y = 1, y + 1
    return f"{y:04d}-{m:02d}-{d:02d}"


def _stund(datum: str, dagens_slut: bool) -> str:
    """Facit skriver perioder som stunder: en dag räknas till sitt slut, alltså midnatt dagen efter."""
    if "T" in datum:
        return datum
    return (_dagen_efter(datum) if dagens_slut else datum) + "T00:00:00"


def _period(rad: Post) -> dict[str, str]:
    if rad["period_type"] == "instant":
        return {"slag": "tidpunkt", "tid": _stund(str(rad["period_end"]), True)}
    if rad["period_type"] == "duration":
        return {"slag": "tidsrymd", "fran": _stund(str(rad["period_start"]), False),
                "till": _stund(str(rad["period_end"]), True)}
    return {"slag": "alltid"}


def _enhet(text: str) -> dict[str, list[str]]:
    """Enheten som facit skriver den: måtten i täljaren och, efter delningstecknet, i nämnaren."""
    delar = text.split(" ")
    snitt = delar.index("/") if "/" in delar else len(delar)
    return {"tal": [m for m in delar[:snitt] if m], "namnare": delar[snitt + 1:]}


def _dimensioner(d: dict[str, str]) -> dict[str, str]:
    """En typad dimension märker läsaren med typed: och facit med typad:."""
    return {k: "typad:" + v[6:] if v.startswith("typed:") else v for k, v in d.items()}


def _strukturerad(v: object) -> object:
    """Tupelns väg och dimensionerna är JSON i ett fält i CSV, och redan listor och objekt i NDJSON och JSON."""
    return json.loads(v) if isinstance(v, str) and v else v


def faktum(rad: Post) -> dict[str, object]:
    """En post som ett faktum i facits form (scripts/reference.py). Ett tomt fält är tomt i CSV och null i JSON."""
    d: dict[str, object] = {"namn": rad["concept"]}
    if rad["tuple"]:
        d["tupel"] = _strukturerad(rad["tuple"])
    if rad["target"]:
        d["mal"] = rad["target"]
    if rad["type"] == "tuple":
        d["arTupel"] = True
        return d
    if rad["nil"]:
        d["nil"] = True
    if rad["period_type"]:
        d["foretag"] = [rad["entity_scheme"], rad["entity_id"]]
        d["period"] = _period(rad)
        dimensioner = _strukturerad(rad["dimensions"])
        if isinstance(dimensioner, dict):
            d["dimensioner"] = _dimensioner(dimensioner)
    if rad["type"] == "numeric":
        if rad["unit"]:
            d["enhet"] = _enhet(str(rad["unit"]))
        for kolumn, namn in (("decimals", "decimaler"), ("precision", "precision")):
            if rad[kolumn]:
                d[namn] = rad[kolumn]
        if not rad["nil"]:
            d["tal"] = rad["value"] or None
    elif not rad["nil"]:
        d["varde"] = "(ixTransformValueError)" if rad["error"] else rad["text"] or ""
        if rad["lang"]:
            d["sprak"] = rad["lang"]
    return d


def las_rader(fil: Path, form: str = "csv") -> Iterable[Post]:
    """Posterna som de står, lästa med Pythons csv eller json. Fel fält stoppar läsningen."""
    if form == "csv":
        with fil.open(newline="", encoding="utf-8") as f:
            lasare = csv.DictReader(f)
            if lasare.fieldnames != KOLUMNER:
                raise SystemExit(f"{fil}: kolumnerna är inte de väntade")
            yield from lasare
        return
    with fil.open(encoding="utf-8") as f:
        poster = (json.loads(rad) for rad in f) if form == "ndjson" else json.load(f)["facts"]
        for post in poster:
            if list(post) != KOLUMNER:
                raise SystemExit(f"{fil}: fälten är inte de väntade")
            yield post


def till_json(fil: Path, ut: Path, paket: list[str], form: str = "csv") -> tuple[int, int]:
    """Skriver en JSON-fil per paket ur posterna. Ger (antal poster, antal paket som hade poster)."""
    ut.mkdir(parents=True, exist_ok=True)
    kvar = set(paket)
    rader = 0
    for dokument_id, grupp in itertools.groupby(las_rader(fil, form), key=lambda r: str(r["package"])):
        dokument = []
        for namn, fakta in itertools.groupby(grupp, key=lambda r: r["document"]):
            lista = [faktum(r) for r in fakta]
            rader += len(lista)
            dokument.append({"dokument": namn, "fakta": lista})
        text = json.dumps({"paket": dokument_id + ".zip", "dokument": dokument, "fel": ""}, ensure_ascii=False)
        (ut / (dokument_id + ".json")).write_text(text + "\n", encoding="utf-8")
        kvar.discard(dokument_id + ".zip")
    for p in kvar:
        (ut / (p[:-4] + ".json")).write_text(json.dumps({"paket": p, "dokument": [], "fel": ""}) + "\n", encoding="utf-8")
    return rader, len(paket) - len(kvar)


def kor(form: str, ut: Path, fel: Path, rapport: Path, *kallor: str, jobb: int = 0) -> tuple[int, dict]:
    """Kör brill extract. Ger slutkoden (0 allt läst, 1 någon fil gick inte att läsa) och kvalitetsrapporten."""
    flaggor = ["-j", str(jobb)] if jobb else []
    svar = subprocess.run([str(LASARE), "extract", "-q", "-f", form, "-o", str(ut), "-e", str(fel), "-r", str(rapport),
                           *flaggor, *kallor], capture_output=True, text=True)
    if svar.returncode not in (0, 1):
        raise SystemExit(f"läsaren gav slutkod {svar.returncode}: {svar.stderr.strip()[-300:]}")
    return svar.returncode, json.loads(rapport.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sample", default="sample")
    ap.add_argument("--format", default="csv", choices=FORMAT)
    a = ap.parse_args()
    paket = (ROT / "expected" / f"{a.sample}.txt").read_text(encoding="utf-8").split()
    data = ROT / "data"
    lista = data / f"records-{a.sample}.lista"
    lista.write_text("".join(f"{paketets_vag(ROT, p)}\n" for p in paket), encoding="utf-8")
    fil = data / f"records-{a.sample}.{a.format}"
    kod, rapport = kor(a.format, fil, data / f"records-{a.sample}.fel", data / f"records-{a.sample}.rapport", str(lista))
    rader, med = till_json(fil, data / f"output-records-{a.sample}", paket, a.format)
    fel = rapport["sources"]["with_errors"]
    dubbletter = rapport["duplicates"]
    print(f"{len(paket)} paket i en körning som {a.format}, {fel} med fel, {rader} poster i {med} paket; "
          f"värden som inte gick att läsa: {rapport['values_not_read']['total']}; dubbletter: "
          + ", ".join(f"{dubbletter[m]['facts']} {m}" for m in MARKEN[1:]))
    return 1 if kod or fel or rader != rapport["facts"]["total"] else 0


if __name__ == "__main__":
    sys.exit(main())
