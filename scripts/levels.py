#!/usr/bin/env python3
"""Räknar läsarens funktioner per bevisnivå och säger nej om en funktion har tappat nivå.

    python3 scripts/levels.py            # tabellen, och slutkod 1 om något har tappat nivå eller BUILDING.md inte stämmer
    python3 scripts/levels.py --list    # varje funktion med kontrakt och dess nivå
    python3 scripts/levels.py --write    # skriv expected/levels.txt efter källan, när en funktion har fått högre nivå

Nivåerna är Rattles (docs/GUIDE.md i Rattles källkod): inget kontrakt (minnessäker, men får avbryta sig eller aldrig
bli klar), #[never_panics] (avbryter sig aldrig), #[total] (avbryter sig aldrig, blir klar och gör ingen IO) och
ensures (svaret följer en skriven regel). Skriptet läser märkena i src/*.rt; att de håller bevisar bygget, som inte
ger något utlåtande annars. expected/levels.txt har en rad per funktion med kontrakt. En funktion där som saknas i
källan, har ett lägre märke eller har förlorat sin ensures ger slutkod 1, och likaså en README vars tabell över
funktioner med kontrakt inte är den skriptet räknar fram.
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

ROT = Path(__file__).resolve().parent.parent
FACIT = ROT / "expected" / "levels.txt"
MARKEN = ["inget", "never_panics", "total"]
FUNKTION = re.compile(r"^\s*(?:pub\s+)?fn\s+(\w+)")
MARKE = re.compile(r"^\s*#\[(never_panics|total)\]\s*$")
Niva = tuple[str, bool]


def funktioner(mapp: Path) -> dict[str, Niva]:
    """Varje funktion i mappens .rt-filer som fil:namn, med märket och om den har en ensures."""
    ut: dict[str, Niva] = {}
    for fil in sorted(mapp.glob("*.rt")):
        rader = fil.read_text(encoding="utf-8").splitlines()
        for i, rad in enumerate(rader):
            traff = FUNKTION.match(rad)
            if not traff:
                continue
            marke = "inget"
            j = i - 1
            while j >= 0 and (rader[j].lstrip().startswith("#[") or rader[j].lstrip().startswith("///")):
                funnet = MARKE.match(rader[j])
                if funnet and MARKEN.index(funnet.group(1)) > MARKEN.index(marke):
                    marke = funnet.group(1)
                j -= 1
            huvud: list[str] = []
            for senare in rader[i:]:
                huvud.append(senare)
                if senare.rstrip().endswith("{") and not senare.lstrip().startswith(("ensures", "requires")):
                    break
            ut[f"{fil.name}:{traff.group(1)}"] = (marke, any(h.lstrip().startswith("ensures") for h in huvud[1:]))
    return ut


def skriven(niva: Niva) -> str:
    return niva[0] + ("+ensures" if niva[1] else "")


def last_facit() -> dict[str, Niva]:
    ut: dict[str, Niva] = {}
    if not FACIT.exists():
        return ut
    for rad in FACIT.read_text(encoding="utf-8").splitlines():
        if rad.strip() and not rad.startswith("#"):
            namn, niva = rad.split()
            ut[namn] = (niva.removesuffix("+ensures"), niva.endswith("+ensures"))
    return ut


def tappade(nu: dict[str, Niva], facit: dict[str, Niva]) -> list[str]:
    """Raderna om funktioner som står i facit och nu saknas eller har lägre nivå."""
    fel = []
    for namn, (marke, lovar) in sorted(facit.items()):
        if namn not in nu:
            fel.append(f"{namn}: stod som {skriven((marke, lovar))}, finns inte längre")
            continue
        nu_marke, nu_lovar = nu[namn]
        if MARKEN.index(nu_marke) < MARKEN.index(marke) or (lovar and not nu_lovar):
            fel.append(f"{namn}: stod som {skriven((marke, lovar))}, är nu {skriven(nu[namn])}")
    return fel


def tabell(nu: dict[str, Niva]) -> list[str]:
    """README:s tabell, på engelska som README. Raderna om funktioner med kontrakt ska stå ordagrant där."""
    antal = Counter(nu.values())
    lovar = sum(n for (_, har), n in antal.items() if har)
    return [
        "| Level | What the build has proved | Functions |",
        "|---|---|---|",
        f"| `ensures` | The result follows a written rule (`specs/Lib.antt` or the line under the function head), and the function is `#[total]` | {lovar} |",
        f"| `#[total]` without `ensures` | Never aborts, always finishes, does no IO | {antal['total', False]} |",
        f"| `#[never_panics]` | Never aborts | {antal['never_panics', False]} |",
        f"| No contract | Memory safe, but may abort or never finish | {antal['inget', False]} |",
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--list", action="store_true", help="varje funktion med kontrakt och dess nivå")
    ap.add_argument("--write", action="store_true", help="skriv expected/levels.txt efter källan")
    ap.add_argument("--source", type=Path, default=ROT / "src", help="mappen med .rt-filerna")
    a = ap.parse_args()
    nu = funktioner(a.source)
    med = {namn: niva for namn, niva in nu.items() if niva != ("inget", False)}
    fel = [f"{namn}: har ensures utan #[total]" for namn, (marke, lovar) in sorted(nu.items()) if lovar and marke != "total"]
    if a.write:
        FACIT.write_text("# Varje funktion med kontrakt och dess nivå. Skrivs av scripts/levels.py --write och läses av\n"
                         "# scripts/check.sh, som blir röd om en funktion här saknas eller har tappat nivå.\n"
                         + "".join(f"{namn} {skriven(niva)}\n" for namn, niva in sorted(med.items())), encoding="utf-8")
    if a.list:
        print("\n".join(f"{namn} {skriven(niva)}" for namn, niva in sorted(med.items())))
    rader = tabell(nu)
    print("\n".join(rader))
    fel += tappade(nu, last_facit())
    fel += [f"{namn}: har kontrakt men står inte i expected/levels.txt (kör --write)" for namn in sorted(set(med) - set(last_facit()))]
    readme = (ROT / "BUILDING.md").read_text(encoding="utf-8")
    fel += [f"BUILDING.md saknar raden: {rad}" for rad in rader[2:5] if rad not in readme]
    for rad in fel:
        print("FEL  " + rad)
    print(f"{len(med)} funktioner med kontrakt av {len(nu)}; {len(fel)} fel")
    return 1 if fel else 0


if __name__ == "__main__":
    sys.exit(main())
