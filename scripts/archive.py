"""Var urvalens paket ligger: kopierade till data/, eller i arkivet av svenska digitala årsredovisningar."""
import os
from pathlib import Path

ROT = Path(__file__).resolve().parent.parent


def lagret() -> Path:
    """Arkivet: en zip per handling, läst på plats och aldrig ändrad. BRILL_ARCHIVE pekar ut mappen, annars data/swedish-archive."""
    mapp = Path(os.environ.get("BRILL_ARCHIVE") or ROT / "data" / "swedish-archive")
    if not mapp.is_dir():
        raise SystemExit(f"the archive is not at {mapp}: set BRILL_ARCHIVE to the directory with its packages")
    return mapp


def paketets_vag(rot: Path, paket: str) -> Path:
    """Paketet i data/samples om urvalet kopierats dit, i data/international eller data/uk för de urvalen, annars i arkivet."""
    for mapp in ("samples", "international", "uk"):
        kopia = rot / "data" / mapp / paket
        if kopia.exists():
            return kopia
    return lagret() / paket
