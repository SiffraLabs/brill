#!/usr/bin/env python3
"""Ett kommando som gör om beviset och skriver intyget, och ett som säger om intyget gäller den här källkoden.

    python3 scripts/certificate.py            # kör proven och skriver certificate.json
    python3 scripts/certificate.py --check    # röd när intyget inte är skrivet för källkoden som den står nu

Det här är samma prov som XBRL Internationals certifiering av program bygger på (modulerna Inline XBRL 1.1 och
formatregistren), körda av oss själva. Certifieringen kostar pengar och är inte sökt; provsamlingen för Inline
XBRL 1.1 och registrens specifikationer är öppna, så vem som helst kan köra samma sak och jämföra.

Stegen: (1) provsamlingen för Inline XBRL 1.1, registrens fyra specifikationer, schemat för Inline XBRL 1.1 och
SEC:s tillägg till Arelle hämtas och kontrolleras mot sha256, (2) tabellerna i läsarens källkod kontrolleras mot
dem, (3) läsaren byggs med Rattles utlåtande, (4) provsamlingen körs, (5) formaten prövas mot registrens mönster
och Arelles svar, (6) SEC:s format prövas mot tillägget och SEC:s egna provfall, (7) kantfallen prövas mot Arelles
svar, (8) körningens eget prov visar att bedömningen blir röd när den ska.

Intyget (certificate.json, på engelska, i git) har talen per område och sha256 för provsamlingen, registren,
schemat, källkoden, bevisen, tabellerna i expected/, skripten och kompilatorn. Det har ingen tid, inga sökvägar och
inget om det byggda programmet (källfilens sökväg står i programmet, så dess sha256 beror på mappen), så två
körningar av samma källkod med samma kompilator ger exakt samma fil. Slutkod 0 bara när allt går igenom.

--check kör inga prov. Det räknar om sha256 för källkoden, bevisen, facit och skripten och jämför med intyget:
är någon fil ändrad sedan intyget skrevs är det rött, och filerna skrivs ut. scripts/check.sh kör det, så en
ändring i läsaren går inte igenom kontrollen förrän intyget är gjort om.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import format_registry
import test_edge_cases
import test_formats
import test_sec_formats

ROT = Path(__file__).resolve().parent.parent
RATTLE = Path(os.environ.get("RATTLE", Path.home() / ".local/share/rattle/repo/rattle"))
INTYG = ROT / "certificate.json"
FACIT = ["error-codes.txt", "error-codes-consequential.txt", "conformance-exceptions.txt", "format-tests.txt", "format-deviations.txt",
         "sec-format-tests.txt", "sec-characters.txt", "edge-cases.json", "edge-case-deviations.txt", "levels.txt"]
SKRIPT = ["build.sh", "proof_base.sh", "certificate.py", "conformance.py", "test_conformance.py", "format_registry.py",
          "test_formats.py", "xhtml_schema.py", "source_block.py", "swedish.py", "sec_formats.py", "test_sec_formats.py",
          "test_edge_cases.py", "records.py", "archive.py"]
OMRADEN = {"giltiga": "valid", "ogiltiga": "invalid"}


def sha256(fil: Path) -> str:
    return hashlib.sha256(fil.read_bytes()).hexdigest()


def kallkod() -> dict[str, str]:
    """Läsarens källkod, dess regler och dess bevis: varje fil under src/, specs/ och proofs/."""
    filer = sorted(f for mapp in ("src", "specs", "proofs") for f in (ROT / mapp).rglob("*") if f.is_file())
    return {f.relative_to(ROT).as_posix(): sha256(f) for f in filer}


def fingeravtryck() -> dict[str, dict[str, str]]:
    """Det intyget är skrivet för: sha256 för källkoden, tabellerna i expected/ och skripten som kör proven."""
    return {"source": kallkod(), "answer_keys": {n: sha256(ROT / "expected" / n) for n in FACIT},
            "scripts": {n: sha256(ROT / "scripts" / n) for n in SKRIPT}}


def steg(namn: str, kommando: list[str]) -> str:
    """Kör ett steg och ger dess sista rad. Ett steg som inte går igenom stoppar körningen."""
    svar = subprocess.run(kommando, cwd=ROT, capture_output=True, text=True)
    rader = (svar.stdout + svar.stderr).strip().splitlines()
    sist = rader[-1] if rader else ""
    print(("ok   " if svar.returncode == 0 else "FEL  ") + f"{namn}: {sist}")
    if svar.returncode != 0:
        for rad in rader[-12:-1]:
            print("     " + rad)
        raise SystemExit(1)
    return sist


def kompilatorn() -> dict[str, str]:
    """Vilken kompilator som byggde: dess commit i Rattles källkod och sha256 för programmet rattle."""
    svar = subprocess.run(["git", "-C", str(RATTLE), "rev-parse", "HEAD"], capture_output=True, text=True)
    return {"commit": svar.stdout.strip() if svar.returncode == 0 else "unknown", "sha256": sha256(RATTLE / "build" / "rattle")}


def kolla() -> int:
    """Röd när någon fil som intyget är skrivet för har ändrats, tillkommit eller försvunnit."""
    if not INTYG.exists():
        print(f"{INTYG.name} saknas: kör python3 scripts/certificate.py")
        return 1
    intyg = json.loads(INTYG.read_text(encoding="utf-8"))
    nu = fingeravtryck()
    andrade = sorted(f"{del_}: {namn}" for del_ in nu for namn in set(nu[del_]) | set(intyg.get(del_, {}))
                     if nu[del_].get(namn) != intyg.get(del_, {}).get(namn))
    if andrade or not intyg.get("passed"):
        print(f"{INTYG.name} gäller inte källkoden som den står nu ({len(andrade)} filer skiljer): "
              f"kör python3 scripts/certificate.py")
        for rad in andrade[:20]:
            print("  " + rad)
        return 1
    antal = sum(len(v) for v in nu.values())
    print(f"intyget gäller källkoden som den står: {antal} filer har samma sha256 som i {INTYG.name}")
    return 0


def provsamlingen(samling: dict[str, object]) -> dict[str, object]:
    """Provsamlingens tal med engelska nycklar."""
    omraden = samling["omraden"]
    inte = samling["inte_igenom"]
    assert isinstance(omraden, dict) and isinstance(inte, list)
    return {"suite": samling["provsamling"], "sha256": samling["sha256"], "cases": samling["fall"],
            "passed": samling["gar_igenom"], "valid": samling["giltiga"], "invalid": samling["ogiltiga"],
            "areas": {namn: {OMRADEN.get(k, k): v for k, v in o.items()} for namn, o in sorted(omraden.items())},
            "not_passed": [{"case": f["fall"], "exception_with_reason": bool(f["undantag"])} for f in inte]}


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="kör inga prov: säg om intyget gäller källkoden som den står")
    ap.add_argument("--out", type=Path, default=INTYG, help="filen intyget skrivs till")
    a = ap.parse_args()
    if a.check:
        return kolla()
    py = sys.executable
    steg("formatregistrens tabell", [py, "scripts/format_registry.py", "--fetch"])
    steg("SEC-formatens tabell", [py, "scripts/sec_formats.py", "--fetch"])
    steg("XHTML-schemats tabell", [py, "scripts/xhtml_schema.py", "--fetch"])
    steg("bygget med utlåtande", ["scripts/build.sh"])
    mellan = a.out.with_suffix(".provsamling.json")
    steg("provsamlingen", [py, "scripts/conformance.py", "--fetch", "--results", str(mellan)])
    samling = json.loads(mellan.read_text(encoding="utf-8"))
    mellan.unlink()
    steg("formaten", [py, "scripts/test_formats.py"])
    rader = test_formats.las_facit()
    svar = test_formats.lasarens_svar(rader)
    fel, anvanda, bara_arelle = test_formats.bedom(rader, svar, test_formats.las_avvikelser())
    register = {}
    for nr, datum, _, summa in format_registry.REGISTER:
        egna = [k for k, r in enumerate(rader) if r[0] == nr]
        register[datum] = {"formats": len(format_registry.las(nr)), "texts": len(egna),
                           "rejected": sum(svar[k] == "FEL" for k in egna), "specification_sha256": summa}
    sec = test_sec_formats.prova()
    kant = test_edge_cases.prova()
    steg("körningens eget prov", [py, "scripts/test_conformance.py"])
    godkand = samling["gar_igenom"] == samling["fall"] and not fel and bool(sec["passed"]) and bool(kant["passed"])
    intyg = {
        "what": "The iXBRL reader in this repository tested against the Inline XBRL 1.1 conformance suite, the "
                "transformation registries, SEC's transformations and edge cases. Written by scripts/certificate.py; "
                "python3 scripts/certificate.py --check says whether it still matches the source.",
        "passed": godkand,
        "conformance_suite": provsamlingen(samling),
        "transformation_registries": {
            "texts": len(rader), "correct": len(rader) - len(fel), "deviations_from_arelle_with_reason": len(anvanda),
            "rejected_by_the_registry_pattern_but_not_by_arelle": bara_arelle, "registries": register},
        "sec_transformations": {k: v for k, v in sec.items() if k != "passed"},
        "edge_cases": {k: v for k, v in kant.items() if k != "passed"},
        "tables_in_the_source_match_their_specifications": True,
        "self_test_of_the_conformance_run_passed": True,
        "xhtml_schema_sha256": __import__("xhtml_schema").SHA256,
        **fingeravtryck(),
        "compiler": kompilatorn(),
    }
    a.out.write_text(json.dumps(intyg, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    program = ROT / "data" / "build" / "brill"
    print(f"intyg: {samling['gar_igenom']} av {samling['fall']} fall i provsamlingen, {len(rader) - len(fel)} av {len(rader)} "
          f"formattexter, {sec.get('as_the_sec_extension')} av {sec.get('texts')} SEC-texter, {kant.get('correct')} av "
          f"{kant.get('documents')} kantfall; programmet {sha256(program)[:16]}… ({program.stat().st_size} byte), skrivet till "
          f"{a.out.relative_to(ROT) if a.out.is_relative_to(ROT) else a.out.name}")
    return 0 if godkand else 1


if __name__ == "__main__":
    sys.exit(main())
