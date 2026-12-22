#!/usr/bin/env python3
"""Prov att bevisen biter: bygget ska neka en läsare som är farlig eller räknar fel.

    python3 scripts/test_proofs.py [--show]

Varje variant är läsarens källa med en enda ändring, byggd med samma scripts/build.sh som den riktiga (SOURCE och UT
pekar på en kopia under data/proof-tests/). Godkänt är att bygget slutar med fel, att inget program skrivs och att
kompilatorns svar nämner just det som ändrades. En ändring som inte går att göra, för att raden inte längre står i
källan, räknas som underkänd: då provar varianten ingenting. --show skriver kompilatorns svar för varje variant.

Sist provas nivåräknaren (scripts/levels.py) på en kopia där en funktion har förlorat sitt #[total]: den ska säga
nej och nämna funktionen.
"""
import argparse
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROT = Path(__file__).resolve().parent.parent
ARBETE = ROT / "data" / "proof-tests"
FARLIG = """
fn farlig() {
    let mut lista = vec![1u8, 2, 3];
    let p = lista.as_mut_ptr();
    unsafe { *p.add(10) = 7; }
}
"""


@dataclass(frozen=True)
class Variant:
    """En ändring i en fil under src/ och det kompilatorns svar ska innehålla när bygget nekar den."""

    namn: str
    fil: str
    fore: str
    efter: str
    svar: tuple[str, ...]


VARIANTER = [
    Variant("skrivning utanför en lista", "main.rt", "\nfn main() {\n", FARLIG + "\nfn main() {\n    farlig();\n",
            ("no rule proves this statement", "raw pointer")),
    Variant("decimaltecknet ett steg fel", "kernel.rt", "{ whole - down + up }", "{ whole - down + up + 1 }",
            ("`kernel-layout` has goals that its tactic doesn't prove", "goal returns")),
    Variant("skalan åt fel håll", "kernel.rt", "if scale > 0 { scale as usize }", "if scale < 0 { (0 - scale) as usize }",
            ("`kernel-layout` has goals that its tactic doesn't prove",)),
    Variant("minus på noll", "kernel.rt", "!zero && sign != written", "sign != written",
            ("`kernel-minus` has goals that its tactic doesn't prove", "goal returns")),
    Variant("index utan kontroll", "kernel.rt", "if from >= to || to > b.len() {", "if from >= to {",
            ("`kernel-digits_in` has goals that its tactic doesn't prove", "check_bound")),
]


def bygg(variant: Variant, mapp: Path) -> tuple[int, str]:
    """Bygger varianten i `mapp` och ger slutkoden och kompilatorns svar. Slutkod -1: ändringen gick inte att göra."""
    shutil.rmtree(mapp, ignore_errors=True)
    for del_ in ("src", "specs", "proofs"):
        shutil.copytree(ROT / del_, mapp / del_)
    fil = mapp / "src" / variant.fil
    text = fil.read_text(encoding="utf-8")
    if text.count(variant.fore) != 1:
        return -1, f"raden som ska ändras står {text.count(variant.fore)} gånger i src/{variant.fil}: {variant.fore!r}"
    fil.write_text(text.replace(variant.fore, variant.efter), encoding="utf-8")
    miljo = dict(os.environ, SOURCE=str(mapp), OUT=str(mapp / "ut"))
    kort = subprocess.run([str(ROT / "scripts" / "build.sh")], env=miljo, capture_output=True, text=True, check=False)
    return kort.returncode, kort.stdout + kort.stderr


def nekad(variant: Variant, kod: int, svar: str, visa: bool) -> bool:
    """Sant när bygget nekade varianten av rätt skäl."""
    mapp = ARBETE / variant.namn.replace(" ", "-")
    saknas = [s for s in variant.svar if s not in svar]
    program = (mapp / "ut" / "brill").exists()
    ok = kod > 0 and not program and not saknas
    print(f"{'ok  ' if ok else 'FEL '} {variant.namn}: " + ("nekad" if ok else f"slutkod {kod}, program {program}, saknas i svaret {saknas}"))
    if visa or not ok:
        print("\n".join("     " + rad[:200] for rad in svar.splitlines()[:30]))
    return ok


def tappad_niva() -> bool:
    """Sant när nivåräknaren säger nej till en källa där scaled har förlorat sitt #[total]."""
    mapp = ARBETE / "tappad-nivå"
    shutil.rmtree(mapp, ignore_errors=True)
    shutil.copytree(ROT / "src", mapp)
    fil = mapp / "kernel.rt"
    text = fil.read_text(encoding="utf-8")
    fore = "#[total]\npub fn scaled("
    fil.write_text(text.replace(fore, "pub fn scaled("), encoding="utf-8")
    kort = subprocess.run([sys.executable, str(ROT / "scripts" / "levels.py"), "--source", str(mapp)],
                          capture_output=True, text=True, check=False)
    ok = text.count(fore) == 1 and kort.returncode == 1 and "kernel.rt:scaled: stod som total, är nu inget" in kort.stdout
    print(f"{'ok  ' if ok else 'FEL '} en funktion som tappar nivå: " + ("nivåräknaren säger nej" if ok else kort.stdout[-300:]))
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--show", action="store_true", help="skriv kompilatorns svar för varje variant")
    a = ap.parse_args()
    with ThreadPoolExecutor(max_workers=len(VARIANTER)) as samtidigt:
        byggen = list(samtidigt.map(lambda v: bygg(v, ARBETE / v.namn.replace(" ", "-")), VARIANTER))
    antal = sum(nekad(v, kod, svar, a.show) for v, (kod, svar) in zip(VARIANTER, byggen, strict=True))
    tappad = tappad_niva()
    print(f"{antal} av {len(VARIANTER)} felaktiga varianter nekas av bygget" + ("" if tappad else "; nivåräknaren märker inte en tappad nivå"))
    return 0 if antal == len(VARIANTER) and tappad else 1


if __name__ == "__main__":
    sys.exit(main())
