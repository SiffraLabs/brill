#!/usr/bin/env python3
"""The benchmark against Crossfoot and Arelle: one full day of UK annual accounts, the same reports for all three.

    python3 scripts/benchmark.py                       # fetches what is missing, measures and writes the result
    python3 scripts/benchmark.py --day 2026-12-12 --rounds 5 --sample 150 --wait 30
    python3 scripts/benchmark.py --taxonomy-cache data/benchmark/cache --fetch-taxonomies   # level 2 as well

Companies House publishes each day's accounts as one zip file (https://download.companieshouse.gov.uk/en_accountsdata.html,
the files stay up for a limited time). The script fetches the day file, Crossfoot's release binary from GitHub (the
sha256 is checked) and Arelle from PyPI into its own environment, when they are missing. brill must be built or
downloaded (data/build/brill, or --brill <path>). Everything goes into data/benchmark/, outside git: the reports
contain names of people.

What is measured runs in a sandbox (bubblewrap, bwrap): no network, no home directory, only /usr, the programs and
the reports readable and one directory for the output writable. Nothing that was fetched runs outside the sandbox.

Two levels, kept apart:

  1. Reading out the facts only. brill (straight from the zip file, and from the same reports unpacked), Crossfoot
     (facts --offline, without a cache: it then reads no taxonomy) and Arelle with skipDTS (no taxonomy) on a random
     sample. This is the level brill is compared on.
  2. With the taxonomy loaded. Crossfoot (--cache) and Arelle as usual, on the sample. brill never reads the taxonomy
     and validates no reports; the result says so. This level is measured only with --taxonomy-cache.

Every measurement is made --rounds times, round by round, and the result gives the median, the best and the worst.
brill's runs on the full day take under a second and are made three times per round, so that a disturbance weighs
less. The time is the wall-clock time of the whole process, from start to exit, the same for all; Arelle's startup is
also reported separately. Memory is the peak memory of the process (max RSS from wait4), CPU time is user plus system.

The checks, after the measurement:
  - brill's output from the zip file is byte for byte the same on 1, 8 and all threads (sha256).
  - brill gives the same rows from the zip file as from the unpacked reports (everything but the package column).
  - brill and Crossfoot give the same facts for every report in the day: name, entity, period, dimensions, unit,
    decimals, nil and value. Crossfoot writes texts over 120 characters as a checksum (FNV-1a, 64 bits) and a length
    after whitespace is collapsed, so brill's texts are converted the same way before they are compared. Whitespace
    around the value of a typed dimension is removed for all three (Crossfoot writes the value without it), and
    decimals is read as an integer (one report writes -0, which Crossfoot writes as 0).
  - brill and Arelle (skipDTS) give the same facts for every report in the sample, on the same fields.

The machine should be quiet: --wait waits that many minutes for the load (1 minute) to drop below --max-load. The
load before and after is in the result, with processor, threads, memory, kernel and versions.
"""
import argparse
import collections
import csv
import datetime
import decimal
import hashlib
import http.client
import json
import logging
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import time
import urllib.parse
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from arelle.Cntlr import Cntlr
    from arelle.ModelInstanceObject import ModelContext, ModelFact
    from arelle.ModelValue import QName

ROT = Path(__file__).resolve().parent.parent
SIDA = "https://download.companieshouse.gov.uk/"
DAG = "2026-12-12"
KANDA_DAGSFILER = {"2026-12-12": "007b6d6ea01a37550c0f7b6d5cabfa4a9d9e6033bd0f5b1f9a11537dc5293e02"}
CROSSFOOT = "0.3.2"
CROSSFOOT_ADRESS = (f"https://github.com/Huckcity/crossfoot/releases/download/v{CROSSFOOT}/"
                    f"crossfoot-v{CROSSFOOT}-x86_64-unknown-linux-musl.tar.gz")
CROSSFOOT_SHA256 = "36bc1b761d2d03a652e24f22ced7826544ddb6b2f803a9720bb26d3a46379792"
ARELLE = "2.49.0"
RAPPORT = re.compile(r"^[A-Za-z0-9_.-]+\.html$")
FRO = 36
LADANS_MAPP = "/scratch"
CROSSFOOT_LANGSTA_TEXT = 120



def tal(s: str) -> str:
    """Talet utan avslutande nollor och exponent, så att 1.50 och 1.5 är samma tal."""
    try:
        return format(decimal.Decimal(s).normalize(), "f")
    except (ArithmeticError, ValueError):
        return s


def noggrannhet(s: str) -> str:
    """decimals som heltal: -0 och 0 är samma noggrannhet (Crossfoot skriver 0)."""
    try:
        return str(int(s))
    except ValueError:
        return s


def fnv1a(data: bytes) -> int:
    h = 0xCBF29CE484222325
    for c in data:
        h = ((h ^ c) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def text(t: str, korta: bool) -> str:
    """Texten med blanktecken ihopslagna; med `korta` som Crossfoot skriver den när den är över 120 tecken."""
    t = " ".join(t.split())
    if korta and len(t) > CROSSFOOT_LANGSTA_TEXT:
        return f"#{fnv1a(t.encode('utf-8')):016x}:{len(t)}"
    return t


def slut(datum: str) -> str:
    """Ett slutdatum som ögonblicket efter dagen, så som Arelle och Crossfoot skriver det."""
    if "T" in datum:
        return datum
    return (datetime.date.fromisoformat(datum) + datetime.timedelta(days=1)).isoformat() + "T00:00:00"


def start(datum: str) -> str:
    return datum if "T" in datum else datum + "T00:00:00"


def ur_brill(x: dict, korta: bool) -> tuple:
    """En post ur brill extract -f ndjson i den gemensamma formen."""
    if x["period_type"] == "instant":
        period = "i:" + slut(x["period_end"])
    elif x["period_type"] == "duration":
        period = "d:" + start(x["period_start"]) + "/" + slut(x["period_end"])
    else:
        period = "f"
    dims = {k: (" ".join(v[6:].split()) if isinstance(v, str) and v.startswith("typed:") else v)
            for k, v in (x["dimensions"] or {}).items()}
    if x["type"] == "numeric":
        varde = tal(x["value"]) if x["value"] is not None else ""
    else:
        varde = text(x["text"] or "", korta)
    enhet = (x["unit"] or "").replace(" / ", "/").replace(" ", "*")
    return (x["concept"], f"{x['entity_scheme']}|{x['entity_id']}", period, json.dumps(dims, sort_keys=True), enhet,
            noggrannhet(x["decimals"] or ""), bool(x["nil"]), varde)


def ur_crossfoot(x: dict) -> tuple:
    """En post ur crossfoot dump i den gemensamma formen."""
    dims = {k: (v if v.startswith("{") else " ".join(v.split())) for k, v in x["d"].items()}
    return (x["c"], x["e"], x["p"], json.dumps(dims, sort_keys=True), x["u"], noggrannhet(x["dec"]), bool(x["nil"]),
            tal(x["v"]) if x["u"] else x["v"])


def brills_dokument(fil: Path, korta: bool):
    """Brills poster ur en NDJSON-fil, ett dokument i taget i filens ordning: (dokument, poster, värden som inte lästes)."""
    namn, poster, olasta = None, collections.Counter(), 0
    with fil.open(encoding="utf-8") as f:
        for rad in f:
            x = json.loads(rad)
            if x["document"] != namn:
                if namn is not None:
                    yield namn, poster, olasta
                namn, poster, olasta = x["document"], collections.Counter(), 0
            if x["type"] == "tuple":
                continue
            poster[ur_brill(x, korta)] += 1
            olasta += 1 if x["error"] else 0
    if namn is not None:
        yield namn, poster, olasta



def last() -> float:
    return float(Path("/proc/loadavg").read_text().split()[0])


def matt(argv: list[str], ut: str | None = None) -> dict:
    """Kör ett program och ger tid på väggklockan, processortid, största minne och slutkod."""
    with open(ut or "/dev/null", "wb") as utfil:
        t0 = time.perf_counter()
        p = subprocess.Popen(argv, stdout=utfil, stderr=subprocess.PIPE)
        fel = p.stderr.read() if p.stderr else b""
        _, status, r = os.wait4(p.pid, 0)
        t1 = time.perf_counter()
    p.returncode = os.waitstatus_to_exitcode(status)
    return {"s": t1 - t0, "cpu": r.ru_utime + r.ru_stime, "mb": r.ru_maxrss / 1024, "kod": p.returncode,
            "fel": fel.decode("utf-8", "replace")[-300:]}


def sha256(fil: str) -> str:
    h = hashlib.sha256()
    with open(fil, "rb") as f:
        for bit in iter(lambda: f.read(1 << 20), b""):
            h.update(bit)
    return h.hexdigest()


def utan_paket(fil: str) -> str:
    """Kontrollsumman av en CSV-fil utan kolumnen package."""
    h = hashlib.sha256()
    with open(fil, newline="", encoding="utf-8") as f:
        for rad in csv.reader(f):
            h.update(json.dumps(rad[1:], ensure_ascii=False).encode("utf-8"))
    return h.hexdigest()


def inne(a: argparse.Namespace) -> int:
    """Körs i lådan. /b/brill, /cf/crossfoot, /day/<zip>, /reports/, /sample/ och /out/ är bundna dit."""
    brill, cf, ut = "/b/brill", "/cf/crossfoot", "/out"
    zipfil = "/day/" + a.zip
    arelle = [a.arelle_python, "-I", "/bench/benchmark.py", "--arelle-inner"] if a.arelle_python else None
    urval = [rad for rad in Path("/sample/sample.txt").read_text().split() if rad]
    j = str(a.jobs)
    korningar: dict[str, tuple[list[str], str | None]] = {
        "brill_zip": ([brill, "extract", "-q", "-j", j, "-o", f"{ut}/brill-zip.csv", zipfil], None),
        "brill_uppackat": ([brill, "extract", "-q", "-j", j, "-o", f"{ut}/brill-dir.csv", "/reports"], None),
        "brill_zip_8": ([brill, "extract", "-q", "-j", "8", "-o", f"{ut}/brill-zip-8.csv", zipfil], None),
        "brill_zip_1": ([brill, "extract", "-q", "-j", "1", "-o", f"{ut}/brill-zip-1.csv", zipfil], None),
        "brill_uppackat_1": ([brill, "extract", "-q", "-j", "1", "-o", f"{ut}/brill-dir-1.csv", "/reports"], None),
        "crossfoot_zip": ([cf, "--offline", "facts", zipfil], f"{ut}/crossfoot.tsv"),
        "urval_brill": ([brill, "extract", "-q", "-j", "1", "-o", f"{ut}/urval-brill.csv", "/sample/sample.zip"], None),
        "urval_crossfoot": ([cf, "--offline", "facts", "/sample/sample.zip"], f"{ut}/urval-crossfoot.tsv"),
    }
    if arelle:
        korningar["urval_arelle"] = (arelle + ["facts", "/sample/sample.txt", f"{ut}/arelle-facts.json"], None)
    if a.taxonomy:
        korningar["taxonomi_crossfoot"] = ([cf, "--offline", "--cache", "/cache", "facts", "/sample/sample.zip"],
                                           f"{ut}/taxonomi-crossfoot.tsv")
        if arelle:
            korningar["taxonomi_arelle"] = (arelle + ["taxonomy", "/sample/sample.txt", f"{ut}/arelle-taxonomy.json"], None)
    svar: dict = {"last_fore": last(), "varv": {k: [] for k in korningar}, "arelle": {}}
    for varv in range(a.rounds):
        for namn, (argv, utfil) in korningar.items():
            if namn == "crossfoot_zip" and varv >= max(1, a.crossfoot_rounds):
                continue
            for _ in range(3 if namn.startswith("brill_") else 1):
                m = matt(argv, utfil)
                svar["varv"][namn].append(m)
            if namn.endswith("_arelle"):
                svar["arelle"].setdefault(namn, []).append(json.loads(Path(argv[-1] + ".tid").read_text()))
            print(f"round {varv + 1} {namn}: {m['s']:.2f} s, {m['mb']:.0f} MB, exit status {m['kod']}", file=sys.stderr, flush=True)
    svar["last_efter"] = last()

    enstaka = urval[:30]
    svar["en_rapport"] = {}
    for namn, argv in (("brill", [brill, "extract", "-q", "-j", "1"]), ("crossfoot", [cf, "--offline", "facts"])):
        tider = [min(matt(argv + [f])["s"] for _ in range(3)) for f in enstaka]
        svar["en_rapport"][namn] = {"median_ms": 1000 * statistics.median(tider), "rapporter": len(enstaka)}

    summor = {n: sha256(f"{ut}/brill-zip{s}.csv") for n, s in (("alla", ""), ("8", "-8"), ("1", "-1"))}
    svar["tradar_lika"] = len(set(summor.values())) == 1
    svar["sha256_csv"] = summor["alla"]
    svar["zip_som_uppackat"] = utan_paket(f"{ut}/brill-zip.csv") == utan_paket(f"{ut}/brill-dir.csv")
    with open(f"{ut}/crossfoot.tsv", "rb") as f:
        svar["crossfoot_rader"] = sum(bit.count(b"\n") for bit in iter(lambda: f.read(1 << 20), b""))
    rapport = matt([brill, "extract", "-q", "-j", j, "-f", "ndjson", "-o", f"{ut}/brill.ndjson", "-r", f"{ut}/brill-report.json", zipfil])
    svar["brill_rapport"] = json.loads(Path(f"{ut}/brill-report.json").read_text())
    svar["brill_slutkod"] = rapport["kod"]
    svar["mot_crossfoot"] = mot_crossfoot(cf, Path(f"{ut}/brill.ndjson"), a.jobs, ut)
    matt([brill, "extract", "-q", "-j", "1", "-f", "ndjson", "-o", f"{ut}/urval-brill.ndjson", "/sample/sample.zip"])
    if arelle:
        svar["mot_arelle"] = mot_arelle(Path(f"{ut}/urval-brill.ndjson"), Path(f"{ut}/arelle-facts.json"), ut, "facts")
        if a.taxonomy:
            svar["mot_arelle_taxonomi"] = mot_arelle(Path(f"{ut}/urval-brill.ndjson"), Path(f"{ut}/arelle-taxonomy.json"),
                                                     ut, "taxonomy")
    if a.taxonomy:
        with open(f"{ut}/taxonomi-crossfoot.tsv", "rb") as f:
            svar["taxonomi_crossfoot_rader"] = f.read().count(b"\n")
        with open(f"{ut}/urval-crossfoot.tsv", "rb") as f:
            svar["urval_crossfoot_rader"] = f.read().count(b"\n")
    svar["versioner"] = {
        "crossfoot": subprocess.run([cf, "--version"], capture_output=True, text=True).stdout.strip(),
        "brill": svar["brill_rapport"]["tool"],
        "python": platform.python_version(),
    }
    Path(f"{ut}/inner.json").write_text(json.dumps(svar, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


def skillnad(a: collections.Counter, b: collections.Counter) -> list[str]:
    """Namnen på de fakta som skiljer, utan värden: värdena kan vara personnamn."""
    return sorted({k[0] for k in (a - b)} | {k[0] for k in (b - a)})[:5]


def mot_crossfoot(cf: str, ndjson: Path, jobb: int, ut: str) -> dict:
    """Varje rapport i dagen: Crossfoots dump mot Brills poster."""
    namn = sorted(n for n in os.listdir("/reports") if RAPPORT.match(n))

    def dump(n: str) -> collections.Counter | None:
        svar = subprocess.run([cf, "--offline", "dump", "/reports/" + n], capture_output=True, text=True)
        try:
            return collections.Counter(ur_crossfoot(x) for x in json.loads(svar.stdout)["facts"])
        except (ValueError, KeyError):
            return None

    brill = brills_dokument(ndjson, korta=True)
    nasta = next(brill, None)
    lika = olika = utan_svar = fakta_cf = fakta_brill = olasta = olika_med_olasta = 0
    exempel = []
    with ThreadPoolExecutor(jobb) as pool:
        for n, c in zip(namn, pool.map(dump, namn), strict=True):
            b, fel = collections.Counter(), 0
            if nasta is not None and nasta[0] == n:
                b, fel = nasta[1], nasta[2]
                nasta = next(brill, None)
            fakta_brill += sum(b.values())
            olasta += fel
            if c is None:
                utan_svar += 1
                continue
            fakta_cf += sum(c.values())
            if c == b:
                lika += 1
            else:
                olika += 1
                olika_med_olasta += 1 if fel else 0
                exempel.append({"rapport": n, "namn": skillnad(c, b), "bara_crossfoot": sum((c - b).values()),
                                "bara_brill": sum((b - c).values()), "olasta_i_brill": fel})
    Path(f"{ut}/skillnader-crossfoot.json").write_text(json.dumps(exempel, indent=1), encoding="utf-8")
    return {"rapporter": len(namn), "lika": lika, "olika": olika, "olika_med_olasta_varden": olika_med_olasta,
            "crossfoot_utan_svar": utan_svar, "fakta_crossfoot": fakta_cf, "fakta_brill": fakta_brill,
            "olasta_varden_i_brill": olasta, "brill_ur_takt": nasta is not None}


def mot_arelle(ndjson: Path, arelle: Path, ut: str, lage: str) -> dict:
    """Varje rapport i urvalet: Arelles fakta mot Brills poster."""
    facit = json.loads(arelle.read_text(encoding="utf-8"))
    brill = {n: (b, fel) for n, b, fel in brills_dokument(ndjson, korta=False)}
    lika = olika = fakta = 0
    exempel = []
    for n, lista in facit.items():
        a = collections.Counter(tuple(x) for x in lista)
        b, fel = brill.get(n, (collections.Counter(), 0))
        fakta += sum(a.values())
        if a == b:
            lika += 1
        else:
            olika += 1
            exempel.append({"rapport": n, "namn": skillnad(a, b), "bara_arelle": sum((a - b).values()),
                            "bara_brill": sum((b - a).values()), "olasta_i_brill": fel})
    Path(f"{ut}/skillnader-arelle-{lage}.json").write_text(json.dumps(exempel, indent=1), encoding="utf-8")
    return {"rapporter": len(facit), "lika": lika, "olika": olika, "fakta_arelle": fakta,
            "fakta_brill": sum(sum(b.values()) for b, _ in brill.values())}



def klarknamn(q: "QName") -> str:
    return f"{{{q.namespaceURI}}}{q.localName}"


def med_tupler(fakta: "Iterable[ModelFact]") -> "Iterator[ModelFact]":
    for q in fakta:
        yield q
        yield from med_tupler(q.modelTupleFacts)


def arelles_period(k: "ModelContext") -> str:
    borjan, slutet = k.startDatetime, k.endDatetime
    if k.isInstantPeriod and slutet is not None:
        return "i:" + slutet.isoformat()
    if k.isStartEndPeriod and borjan is not None and slutet is not None:
        return "d:" + borjan.isoformat() + "/" + slutet.isoformat()
    return "f"


def arelles_dimensioner(k: "ModelContext") -> str:
    dims = {}
    for d, v in k.qnameDims.items():
        if v.isExplicit:
            dims[klarknamn(d)] = klarknamn(v.memberQname)
        else:
            dims[klarknamn(d)] = " ".join((v.typedMember.stringValue if v.typedMember is not None else "").split())
    return json.dumps(dims, sort_keys=True)


def arelles_enhet(q: "ModelFact") -> str:
    if q.unit is None:
        return ""
    over, under = q.unit.measures
    return "*".join(sorted(klarknamn(e) for e in over)) + ("/" + "*".join(sorted(klarknamn(e) for e in under)) if under else "")


def arelles_post(q: "ModelFact") -> tuple | None:
    """Ett faktum ur Arelles modell i den gemensamma formen."""
    k = q.context
    if k is None:
        return None
    enhet = arelles_enhet(q)
    varde = "" if q.isNil else (q.value or "")
    varde = tal(varde.strip()) if enhet else text(varde, korta=False)
    scheme, ident = k.entityIdentifier
    return (klarknamn(q.qname), f"{scheme}|{ident}", arelles_period(k), arelles_dimensioner(k), enhet,
            noggrannhet(q.get("decimals") or ""), bool(q.isNil), varde)


def arelle_start(lage: str) -> "Cntlr":
    """Arelle utan nät, med sin konfiguration i lådans egen mapp. Läget facts läser ingen taxonomi (skipDTS)."""
    os.environ["XDG_CONFIG_HOME"] = LADANS_MAPP + "/xdg"
    from arelle import Cntlr, PluginManager

    c = Cntlr.Cntlr(logFileName="logToBuffer")
    c.webCache.workOffline = True
    PluginManager.init(c, loadPluginConfig=False)
    c.modelManager.loadCustomTransforms()
    if lage == "facts":
        c.modelManager.skipDTS = True
    return c


def arelle_inne(lage: str, lista: str, ut: str) -> int:
    """Arelle i en process för hela urvalet: fakta i den gemensamma formen, och tiden för start och läsning."""
    t0 = time.perf_counter()
    from arelle import Version

    c = arelle_start(lage)
    m = c.modelManager
    t1 = time.perf_counter()
    svar: dict[str, list] = {}
    filer = [rad for rad in Path(lista).read_text().split() if rad]
    lasta = 0
    for fil in filer:
        x = m.load(fil)
        lasta = max(lasta, len(x.urlDocs))
        svar[os.path.basename(fil)] = [post for post in map(arelles_post, med_tupler(x.facts)) if post is not None]
        m.close()
    t2 = time.perf_counter()
    Path(ut).write_text(json.dumps(svar, ensure_ascii=False), encoding="utf-8")
    Path(ut + ".tid").write_text(json.dumps({"start_s": t1 - t0, "lasning_s": t2 - t1, "rapporter": len(filer),
                                             "filer_lasta_mest": lasta, "version": Version.__version__}))
    return 0


class Adresser(logging.Handler):
    """Samlar adresserna i det Arelle loggar: en fil som saknas i cachen nämns där."""

    def __init__(self) -> None:
        super().__init__()
        self.funna: set[str] = set()

    def emit(self, record: logging.LogRecord) -> None:
        self.funna.update(re.findall(r"https?://[^\s\"'<>\\,;)\]]+", record.getMessage() + " " + repr(vars(record))))


def arelle_saknas(lista: str) -> int:
    """I lådan: adresserna Arelle behöver men inte har i cachen, en per rad."""
    c = arelle_start("taxonomy")
    samlare = Adresser()
    logging.getLogger("arelle").addHandler(samlare)
    for fil in [rad for rad in Path(lista).read_text().split() if rad]:
        c.modelManager.load(fil)
        c.modelManager.close()
    cache = LADANS_MAPP + "/xdg/arelle/cache/"
    saknas = {a for a in samlare.funna if re.search(r"\.(xsd|xml)$", a) and not os.path.exists(cache + a.replace("://", "/"))}
    print("\n".join(sorted(saknas)))
    return 0


def hamta(adress: str, fil: Path) -> None:
    """Hämtar en fil över http eller https och följer högst fem omdirigeringar (GitHub skickar vidare till sitt lager)."""
    fil.parent.mkdir(parents=True, exist_ok=True)
    print(f"fetching {adress}", file=sys.stderr)
    for _ in range(6):
        delar = urllib.parse.urlsplit(adress)
        if delar.scheme not in ("http", "https") or not delar.hostname:
            raise OSError(f"not an address that can be fetched: {adress}")
        slag = http.client.HTTPSConnection if delar.scheme == "https" else http.client.HTTPConnection
        forbindelse = slag(delar.hostname, delar.port, timeout=900)
        try:
            forbindelse.request("GET", delar.path + ("?" + delar.query if delar.query else ""), headers={"User-Agent": "benchmark/1.0"})
            svar = forbindelse.getresponse()
            vidare = svar.getheader("Location")
            if svar.status in (301, 302, 303, 307, 308) and vidare:
                adress = urllib.parse.urljoin(adress, vidare)
                continue
            if svar.status != 200:
                raise OSError(f"{adress}: status {svar.status}")
            with fil.with_suffix(".del").open("wb") as f:
                shutil.copyfileobj(svar, f)
            fil.with_suffix(".del").rename(fil)
            return
        finally:
            forbindelse.close()
    raise OSError(f"too many redirects: {adress}")


def lada(bindningar: list[str], argv: list[str]) -> list[str]:
    """Kommandoraden för lådan: inget nät, ingen hemkatalog, bara /usr och det som binds in."""
    rad = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--setenv", "HOME", LADANS_MAPP, "--setenv", "PATH",
           "/usr/bin", "--setenv", "LANG", "C.UTF-8", "--ro-bind", "/usr", "/usr", "--proc", "/proc", "--dev", "/dev",
           "--tmpfs", LADANS_MAPP]
    for mapp in ("/bin", "/sbin", "/lib", "/lib64"):
        if os.path.islink(mapp):
            rad += ["--symlink", os.readlink(mapp), mapp]
        elif os.path.isdir(mapp):
            rad += ["--ro-bind", mapp, mapp]
    return rad + bindningar + argv


def datorn() -> dict:
    cpu = ""
    for rad in Path("/proc/cpuinfo").read_text().splitlines():
        if rad.startswith("model name"):
            cpu = rad.split(":", 1)[1].strip()
            break
    minne = 0
    for rad in Path("/proc/meminfo").read_text().splitlines():
        if rad.startswith("MemTotal"):
            minne = int(rad.split()[1]) // 1024
    return {"processor": cpu, "tradar": os.cpu_count(), "minne_mb": minne, "karna": platform.release(),
            "system": platform.platform()}


def median(varv: list[dict], falt: str = "s") -> float:
    return statistics.median(v[falt] for v in varv)


def komma(x: float, decimaler: int = 1) -> str:
    return f"{x:.{decimaler}f}"


def sek(x: float) -> str:
    return komma(x, 2) + " s"


def rad(namn: str, varv: list[dict], per: int = 0) -> str:
    if not varv:
        return f"| {namn} | not measured | | | | | | |"
    tider = [v["s"] for v in varv]
    per_rapport = komma(1000 * statistics.median(tider) / per, 2) + " ms" if per else ""
    koder = sorted({v["kod"] for v in varv})
    return (f"| {namn} | {sek(statistics.median(tider))} | {sek(min(tider))}–{sek(max(tider))} | {per_rapport} | "
            f"{sek(median(varv, 'cpu'))} | {median(varv, 'mb'):.0f} MB | {len(varv)} | {', '.join(map(str, koder))} |")


def skriv(r: dict, fil: Path) -> None:
    """Resultatet som text."""
    i, d = r["inne"], r["dator"]
    v = i["varv"]
    n, urval = i["mot_crossfoot"]["rapporter"], r["urval"]
    huvud = "| | Time, median | Best–worst | Per report | CPU time | Memory | Runs | Exit status |\n|---|---|---|---|---|---|---|---|"
    kvot = median(v["brill_zip"]) / median(v["brill_uppackat"])
    b = i["brill_rapport"]
    t = [
        f"# Benchmark {r['matt']}: Companies House day file {r['dag']}",
        "",
        f"The day file: {r['zip']}, {komma(r['zip_mb'])} MB, sha256 {r['zip_sha256']}.",
        f"{n} reports, {b['facts']['total']} facts according to brill ({b['values_not_read']['total']} values not read, "
        f"{b['sources']['with_errors']} sources with errors).",
        "",
        f"Machine: {d['processor']}, {d['tradar']} threads, {d['minne_mb'] / 1024:.0f} GB of memory, {d['system']}.",
        f"Load (1 minute) before the measurement {komma(i['last_fore'])} and after {komma(i['last_efter'])}."
        + ("" if max(i["last_fore"], i["last_efter"]) <= r["max_last"] else " WARNING: the machine was not quiet, the times are too high and uneven."),
        f"Versions: {i['versioner']['brill']} (sha256 {r['brill_sha256'][:16]}…), {i['versioner']['crossfoot']} (release binary from GitHub, "
        f"sha256 {CROSSFOOT_SHA256[:16]}…), Arelle {r['arelle_version'] or 'not measured'}, Python {i['versioner']['python']}.",
        "Everything ran in a sandbox with no network and no home directory (bwrap --unshare-all). The time is that of the whole process.",
        "",
        "## Level 1: reading out the facts only",
        "",
        f"The full day, {n} reports. All write to a file.",
        "",
        huvud,
        rad(f"brill, from the zip file, {r['jobb']} threads", v["brill_zip"], n),
        rad(f"brill, unpacked reports, {r['jobb']} threads", v["brill_uppackat"], n),
        rad("brill, from the zip file, 8 threads", v["brill_zip_8"], n),
        rad("brill, from the zip file, 1 thread", v["brill_zip_1"], n),
        rad("brill, unpacked reports, 1 thread", v["brill_uppackat_1"], n),
        rad("Crossfoot, from the zip file (facts --offline)", v["crossfoot_zip"], n),
        "",
        f"The zip file against unpacked on {r['jobb']} threads: {komma(kvot, 2)} times the time (median against median).",
    ]
    if v["crossfoot_zip"]:
        t.append(f"Crossfoot against brill from the same zip file: {median(v['crossfoot_zip']) / median(v['brill_zip']):.0f} times the time on "
                 f"{r['jobb']} threads, {komma(median(v['crossfoot_zip']) / median(v['brill_zip_1']))} times against brill on one thread "
                 f"(Crossfoot works on one thread: its CPU time is {komma(median(v['crossfoot_zip'], 'cpu') / median(v['crossfoot_zip']))} times the wall-clock time).")
    t += ["", f"The sample, {urval} random reports (seed {FRO}), one program at a time on one thread, one process for all:", "", huvud,
          rad("brill", v["urval_brill"], urval), rad("Crossfoot (facts --offline)", v["urval_crossfoot"], urval)]
    if v.get("urval_arelle"):
        ar = i["arelle"]["urval_arelle"]
        t.append(rad("Arelle (skipDTS)", v["urval_arelle"], urval))
        t += ["", f"Arelle's startup (Python, imports and initialisation) is {sek(statistics.median(x['start_s'] for x in ar))} of the time; "
              f"the reading is {komma(1000 * statistics.median(x['lasning_s'] for x in ar) / urval)} ms per report. "
              f"It read at most {max(x['filer_lasta_mest'] for x in ar)} file per report: no taxonomy."]
    e = i["en_rapport"]
    t += ["", f"One report, one process (median over {e['brill']['rapporter']} reports, best of 3): brill "
          f"{komma(e['brill']['median_ms'])} ms, Crossfoot {komma(e['crossfoot']['median_ms'])} ms.",
          "", "## Level 2: with the taxonomy loaded", ""]
    if r["taxonomi"]:
        t += [f"The sample, {urval} reports, the taxonomies from a cache on disk (no network).", "", huvud,
              rad("Crossfoot (facts --offline --cache)", v["taxonomi_crossfoot"], urval)]
        if v.get("taxonomi_arelle"):
            ar = i["arelle"]["taxonomi_arelle"]
            t.append(rad("Arelle", v["taxonomi_arelle"], urval))
            t.append("")
            t.append(f"Arelle read at most {max(x['filer_lasta_mest'] for x in ar)} files for one report.")
        t.append("brill: cannot. brill never reads the taxonomy and validates no reports.")
    else:
        t.append("Not measured in this run (run with --taxonomy-cache). brill never reads the taxonomy and validates no "
                 "reports; Crossfoot and Arelle do.")
    c = i["mot_crossfoot"]
    t += ["", "## The checks", "",
          f"- brill's output from the zip file on 1, 8 and {r['jobb']} threads: {'byte for byte the same' if i['tradar_lika'] else 'DIFFERENT'} "
          f"(sha256 {i['sha256_csv'][:16]}…).",
          f"- brill from the zip file against unpacked reports: {'the same rows' if i['zip_som_uppackat'] else 'DIFFERENT rows'}.",
          f"- brill against Crossfoot, every report in the day: {c['lika']} of {c['rapporter']} equal on all fields, {c['olika']} different "
          f"({c['olika_med_olasta_varden']} of them have values brill did not read), {c['crossfoot_utan_svar']} with no answer from Crossfoot. "
          f"Facts: Crossfoot {c['fakta_crossfoot']}, brill {c['fakta_brill']}; Crossfoot's table has {i['crossfoot_rader']} rows."]
    if "mot_arelle" in i:
        m = i["mot_arelle"]
        t.append(f"- brill against Arelle (skipDTS), every report in the sample: {m['lika']} of {m['rapporter']} equal on all fields, "
                 f"{m['olika']} different. Facts: Arelle {m['fakta_arelle']}, brill {m['fakta_brill']}.")
    if "mot_arelle_taxonomi" in i:
        m = i["mot_arelle_taxonomi"]
        t.append(f"- brill against Arelle with the taxonomy: {m['lika']} of {m['rapporter']} equal, {m['olika']} different. Crossfoot with the taxonomy "
                 f"gave {i['taxonomi_crossfoot_rader']} rows, without it {i['urval_crossfoot_rader']}.")
    t += ["", "The comparison is about reading out the facts. Crossfoot and Arelle can also load the taxonomy and validate the reports "
          "against it; brill does not.", ""]
    fil.write_text("\n".join(t), encoding="utf-8")


def taxonomier(cache: Path, bindningar: list[str], arelle_python: str) -> None:
    """Fyller cachen: Arelle läser urvalet i lådan utan nät och säger vilka filer som saknas, och de hämtas härifrån."""
    for varv in range(40):
        svar = subprocess.run(lada(bindningar, [arelle_python, "-I", "/bench/benchmark.py", "--arelle-missing", "/sample/sample.txt"]),
                              capture_output=True, text=True)
        saknas = sorted({rad for rad in svar.stdout.split() if rad.startswith(("http://", "https://"))})
        if svar.returncode != 0:
            raise SystemExit(f"Arelle could not be run: {svar.stderr[-400:]}")
        if not saknas:
            return
        print(f"taxonomies, round {varv + 1}: {len(saknas)} files missing", file=sys.stderr)
        hamtade = 0
        for adress in saknas:
            schema, rest = adress.split("://", 1)
            mal = cache / schema / rest
            if mal.exists() or ".." in rest:
                continue
            try:
                hamta(adress, mal)
                hamtade += 1
            except OSError as fel:
                print(f"  failed: {adress}: {fel}", file=sys.stderr)
        if hamtade == 0:
            return


def flaggor() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--day", default=DAG, help="the date of the day file, as in the file name at Companies House")
    ap.add_argument("--rounds", type=int, default=5, help="how many times each measurement is made")
    ap.add_argument("--crossfoot-rounds", type=int, default=5, help="rounds for Crossfoot on the full day (the slowest step)")
    ap.add_argument("--sample", type=int, default=150, help="reports in the sample for Arelle and level 2")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="threads for brill (default: all)")
    ap.add_argument("--brill", type=Path, help="the brill binary to measure (default data/build/brill)")
    ap.add_argument("--arelle-python", type=Path, help="Python in an environment that has Arelle; otherwise data/benchmark/venv is created")
    ap.add_argument("--no-arelle", action="store_true", help="leave Arelle out")
    ap.add_argument("--taxonomy-cache", type=Path, help="directory in Arelle's cache layout (http/…, https/…): measures level 2 as well")
    ap.add_argument("--fetch-taxonomies", action="store_true", help="fetches the taxonomy files the sample needs into the cache")
    ap.add_argument("--work", type=Path, default=ROT / "data" / "benchmark", help="working directory (default data/benchmark)")
    ap.add_argument("--wait", type=int, default=0, help="minutes to wait for the machine to become quiet")
    ap.add_argument("--max-load", type=float, default=2.0, help="the load (1 minute) that counts as quiet")
    ap.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--zip", help=argparse.SUPPRESS)
    ap.add_argument("--taxonomy", action="store_true", help=argparse.SUPPRESS)
    return ap.parse_args()


def dagsfilen(arbete: Path, dag: str) -> tuple[Path, str]:
    """Dagsfilen, hämtad om den saknas, och dess sha256. En dag som är mätt förut ska vara samma fil."""
    fil = arbete / "day" / f"Accounts_Bulk_Data-{dag}.zip"
    if not fil.exists():
        hamta(SIDA + fil.name, fil)
    summa = sha256(str(fil))
    if dag in KANDA_DAGSFILER and KANDA_DAGSFILER[dag] != summa:
        raise SystemExit(f"{fil.name} is not the file that was measured before (sha256 {summa})")
    return fil, summa


def packa_upp(arbete: Path, dagsfil: Path, dag: str, antal: int) -> tuple[Path, Path, int]:
    """Rapporterna uppackade, och urvalet som zip och lista. Bara filer med enkla namn i zip-filens rot tas med."""
    rapporter = arbete / f"reports-{dag}"
    with zipfile.ZipFile(dagsfil) as z:
        alla = sorted(n for n in z.namelist() if RAPPORT.match(n))
        if not rapporter.exists():
            tillf = arbete / f"reports-{dag}.del"
            shutil.rmtree(tillf, ignore_errors=True)
            tillf.mkdir(parents=True)
            for n in alla:
                (tillf / n).write_bytes(z.read(n))
            tillf.rename(rapporter)
        valda = sorted(random.Random(FRO).sample(alla, min(antal, len(alla))))
        urval = arbete / f"sample-{dag}-{len(valda)}"
        if not urval.exists():
            urval.mkdir()
            with zipfile.ZipFile(urval / "sample.zip", "w", zipfile.ZIP_DEFLATED) as u:
                for n in valda:
                    u.writestr(zipfile.ZipInfo(n, (1980, 1, 1, 0, 0, 0)), z.read(n), zipfile.ZIP_DEFLATED)
            (urval / "sample.txt").write_text("".join(f"/reports/{n}\n" for n in valda), encoding="utf-8")
    return rapporter, urval, len(valda)


def crossfoot(arbete: Path) -> Path:
    """Crossfoots färdiga program, hämtat om det saknas och med kontrollerad sha256."""
    cf = arbete / "tools" / f"crossfoot-{CROSSFOOT}" / "crossfoot"
    if cf.exists():
        return cf
    paket = arbete / "tools" / f"crossfoot-{CROSSFOOT}.tar.gz"
    if not paket.exists():
        hamta(CROSSFOOT_ADRESS, paket)
    if sha256(str(paket)) != CROSSFOOT_SHA256:
        raise SystemExit("Crossfoot's archive does not have the expected sha256")
    with tarfile.open(paket) as tar:
        for post in tar.getmembers():
            kalla = tar.extractfile(post) if post.isfile() and os.path.basename(post.name) == "crossfoot" else None
            if kalla is not None:
                cf.parent.mkdir(parents=True, exist_ok=True)
                cf.write_bytes(kalla.read())
                cf.chmod(0o755)
    if not cf.exists():
        raise SystemExit("Crossfoot's archive has no binary in it")
    return cf


def arelles_python(arbete: Path, given: Path | None) -> Path:
    """Python i en miljö med Arelle: den givna, projektets, eller en ny. pip hämtar bara; Arelle körs först i lådan."""
    python = given
    if python is None and (ROT / ".venv" / "bin" / "python").exists():
        python = ROT / ".venv" / "bin" / "python"
    if python is None:
        python = arbete / "venv" / "bin" / "python"
        if not python.exists():
            subprocess.run([sys.executable, "-m", "venv", str(arbete / "venv")], check=True)
            subprocess.run([str(python), "-m", "pip", "install", "--quiet", f"arelle-release=={ARELLE}"], check=True)
    return Path(os.path.abspath(python))


def vanta_pa_lugn(minuter: int, max_last: float) -> None:
    slut_tid = time.time() + 60 * minuter
    while last() > max_last and time.time() < slut_tid:
        time.sleep(20)


def resultat(a: argparse.Namespace, arbete: Path, ut: Path, dagsfil: Path, summa: str, brill: Path, urval: int) -> int:
    """Skriver resultatet, tar bort utskrifterna med rapporternas fakta och svarar 0 när alla kontroller gick igenom."""
    i = json.loads((ut / "inner.json").read_text(encoding="utf-8"))
    commit = subprocess.run(["git", "-C", str(ROT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    arelle = i["arelle"].get("urval_arelle")
    r = {"matt": datetime.date.today().isoformat(), "dag": a.day, "zip": dagsfil.name, "zip_mb": dagsfil.stat().st_size / 1e6,
         "zip_sha256": summa, "dator": datorn(), "jobb": a.jobs, "urval": urval, "max_last": a.max_load,
         "brill_commit": commit or "unknown commit", "brill_sha256": sha256(str(brill)),
         "arelle_version": arelle[0]["version"] if arelle else None, "taxonomi": bool(a.taxonomy_cache), "inne": i}
    (arbete / f"result-{a.day}.json").write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding="utf-8")
    skriv(r, arbete / f"result-{a.day}.md")
    for fil in ut.iterdir():
        if fil.suffix in (".csv", ".tsv", ".ndjson") or fil.name.startswith("arelle-"):
            fil.unlink()
    print((arbete / f"result-{a.day}.md").read_text(encoding="utf-8"))
    ok = (i["tradar_lika"] and i["zip_som_uppackat"] and i["mot_crossfoot"]["olika"] == 0
          and i.get("mot_arelle", {"olika": 0})["olika"] == 0)
    return 0 if ok else 1


def utanfor(a: argparse.Namespace) -> int:
    """Hämtar det som saknas, startar mätningen i lådan och skriver resultatet."""
    if shutil.which("bwrap") is None:
        raise SystemExit("bwrap (bubblewrap) is needed for the sandbox: what is fetched is not run without it")
    brill = a.brill or next((p for p in (ROT / "data" / "build" / "brill", ROT / "data" / "bygg" / "brill") if p.exists()), None)
    if brill is None or not brill.exists():
        raise SystemExit("brill is not built: build it first, or give --brill")
    arbete: Path = a.work.resolve()
    dagsfil, summa = dagsfilen(arbete, a.day)
    rapporter, urval, antal = packa_upp(arbete, dagsfil, a.day, a.sample)
    cf = crossfoot(arbete)
    python = None if a.no_arelle else arelles_python(arbete, a.arelle_python)
    ut = arbete / f"out-{a.day}"
    shutil.rmtree(ut, ignore_errors=True)
    ut.mkdir(parents=True)
    bindningar = ["--ro-bind", str(brill.resolve()), "/b/brill", "--ro-bind", str(cf), "/cf/crossfoot",
                  "--ro-bind", str(dagsfil.parent), "/day", "--ro-bind", str(rapporter), "/reports",
                  "--ro-bind", str(urval), "/sample", "--ro-bind", str(Path(__file__).resolve().parent), "/bench",
                  "--bind", str(ut), "/out"]
    inre = ["/usr/bin/python3", "-I", "/bench/benchmark.py", "--inner", "--zip", dagsfil.name, "--rounds", str(a.rounds),
            "--crossfoot-rounds", str(a.crossfoot_rounds), "--jobs", str(a.jobs)]
    if python:
        miljo = python.parent.parent
        bindningar += ["--ro-bind", str(miljo.resolve()), str(miljo)]
        inre += ["--arelle-python", str(python)]
    if a.taxonomy_cache:
        cache = a.taxonomy_cache.resolve()
        cache.mkdir(parents=True, exist_ok=True)
        bindningar += ["--ro-bind", str(cache), "/cache", "--dir", LADANS_MAPP + "/xdg/arelle", "--ro-bind", str(cache),
                       LADANS_MAPP + "/xdg/arelle/cache"]
        inre.append("--taxonomy")
        if a.fetch_taxonomies and python:
            taxonomier(cache, bindningar, str(python))
    vanta_pa_lugn(a.wait, a.max_load)
    kod = subprocess.run(lada(bindningar, inre)).returncode
    if kod != 0 or not (ut / "inner.json").exists():
        raise SystemExit(f"the measurement in the sandbox gave exit status {kod}")
    return resultat(a, arbete, ut, dagsfil, summa, brill, antal)


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--arelle-inner":
        return arelle_inne(*sys.argv[2:5])
    if len(sys.argv) > 1 and sys.argv[1] == "--arelle-missing":
        return arelle_saknas(sys.argv[2])
    a = flaggor()
    return inne(a) if a.inner else utanfor(a)


if __name__ == "__main__":
    sys.exit(main())
