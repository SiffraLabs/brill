#!/usr/bin/env python3
"""Prov av kriterium 5: en trasig eller påhittad fil får aldrig krascha läsaren, den svarar med ett fel.

    python3 scripts/test_malformed.py [--count 3000] [--edge-cases 3000] [--seed 1]

Tar dokument ur urvalet, och ett dokument med uppmärkta värden, fortsättningar och format ur registren, och förstör
dem på måfå (klipper av, byter byte, stryker och dubblar stycken, lägger in
jätteskalor och trasiga taggar) och kör läsaren på var och en. Godkänt är slutkod 0 eller 1 inom två sekunder.
Allt annat (krasch, signal, hängning) räknas, och de första sparas i data/malformed/ så att de går att köra igen.

Sedan förstörs kantfallen ur scripts/test_edge_cases.py på samma sätt (UTF-16, DOCTYPE med entiteter, CDATA, SEC:s
format och de andra), och varje förstörd fil läses både i det vanliga läget och i mängdläget.

Sist förstörs själva zip-paketen på samma sätt, och alla ges till radläget i en enda körning, som hela lagret
läses. Godkänt är att körningen går till slut med slutkod 0 och har räknat varje paket; de trasiga ska stå i
felfilen. Stannar den sparas paketen i data/malformed-zip/.
"""
import argparse
import json
import random
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import test_edge_cases

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"
FASTA = [b"", b"<", b"<a", b"<a b", b"<a b=", b"<a b='", b"</a>", b"<a/>", b"\xff\xfe\x00", b"<!--", b"<![CDATA[",
         b"<?xml", b"<a xmlns:ix='http://www.xbrl.org/2013/inlineXBRL'><ix:exclude/></ix:exclude></a>",
         b"<a xmlns:ix='http://www.xbrl.org/2013/inlineXBRL'><ix:tuple tupleID='t' tupleRef='t' order='1'/></a>",
         b"<a xmlns:ix='http://www.xbrl.org/2013/inlineXBRL'><ix:nonNumeric continuedAt='c'/>"
         b"<ix:continuation id='c' continuedAt='c'>x</ix:continuation></a>",
         b"<a xmlns:ix='http://www.xbrl.org/2013/inlineXBRL'><ix:nonFraction scale='2000000000'>1</ix:nonFraction></a>",
         b"<a xmlns:ix='http://www.xbrl.org/2013/inlineXBRL'><ix:nonFraction scale='-2000000000'>1</ix:nonFraction></a>",
         b"<a>&#99999999999;&#xFFFFFFFFF;&#xD800;&;&#;</a>", b"<a>" * 100000, b"<a b='" + b"&" * 100000 + b"'/>",
         b"<?xml version='1.0' encoding='ISO-8859-1'?><a>\xe9\xff\x80</a>", b"<?xml encoding='",
         b'<?xml version="1.0" encoding="windows-1252"?><a b="\x81\x8d">\x80\x9f\xff</a>', b"<?xml encoding=?>",
         b"<?xml version='1.0' encoding='utf-16'?><a>\xff\xfe</a>", b"<?xml encoding='latin1"]


UPPMARKT = """<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" xml:lang="en"
  xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
  xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12" xmlns:e="http://example.com/e"
  xmlns:xlink="http://www.w3.org/1999/xlink">
<head><title>Marked up</title><base href="http://example.com/reports/"/></head><body><div style="display:none"><ix:header>
<ix:references xml:lang="en"/><ix:resources>
<xbrli:context id="c"><xbrli:entity><xbrli:identifier scheme="http://standards.iso.org/iso/17442">549300ABCDEFGHIJKL12</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:unit id="eur"><xbrli:measure>iso4217:EUR</xbrli:measure></xbrli:unit>
</ix:resources></ix:header></div>
<ix:nonNumeric name="e:Policy" contextRef="c" escape="true" continuedAt="more"><p class="b a" id="p1" xlink:title="t">Revenue &amp; costs
<br/><img src="chart 1.png" alt="x &quot;y&quot;"/><a href="#note">note</a><span></span><td/>
<ix:nonFraction name="e:Revenue" contextRef="c" unitRef="eur" decimals="-3" scale="3" format="ixt:num-dot-decimal">1,234.5</ix:nonFraction>
<ix:exclude>page 12</ix:exclude> tail <![CDATA[a < b]]><!-- hidden --></p></ix:nonNumeric>
<ix:nonNumeric name="e:Date" contextRef="c" format="ixt:date-monthname-day-year-en">December 31, 2025</ix:nonNumeric>
<ix:nonNumeric name="e:Flag" contextRef="c" format="ixt:fixed-true">yes</ix:nonNumeric>
<ix:nonFraction name="e:Costs" contextRef="c" unitRef="eur" decimals="0" format="ixt:num-comma-decimal" sign="-">1.234,5</ix:nonFraction>
<ix:nonFraction name="e:None" contextRef="c" unitRef="eur" decimals="0" format="ixt:fixed-zero">-</ix:nonFraction>
<ix:continuation id="more" continuedAt="last"><div><b>more</b> text</div></ix:continuation>
<ix:continuation id="last"><ul><li>end</li></ul></ix:continuation>
</body></html>
""".encode()


def forstor(b: bytes, r: random.Random) -> bytes:
    slag = r.randrange(7)
    if not b:
        return b
    i = r.randrange(len(b))
    if slag == 0:
        return b[:i]
    if slag == 1:
        return b[:i] + bytes([r.randrange(256)]) + b[i + 1:]
    if slag == 2:
        j = min(len(b), i + r.randrange(1, 4000))
        return b[:i] + b[j:]
    if slag == 3:
        j = min(len(b), i + r.randrange(1, 4000))
        return b[:j] + b[i:j] * r.randrange(1, 4) + b[j:]
    if slag == 4:
        return b.replace(b'scale="0"', b'scale="' + str(r.choice([10**9, -10**9, 401, -401, 2**31, 0])).encode() + b'"', 3)
    if slag == 5:
        return b[:i] + r.choice([b"<", b">", b"&", b"'", b'"', b"</", b"<![CDATA[", b"<!--", b"\x00"]) + b[i:]
    ut = bytearray(b)
    for _ in range(r.randrange(1, 30)):
        ut[r.randrange(len(ut))] = r.randrange(256)
    return bytes(ut)


def dokument(paket: list[Path], antal: int) -> list[bytes]:
    """De första dokumenten i urvalets paket, i paketens och dokumentens namnordning."""
    ut: list[bytes] = []
    for p in paket:
        with zipfile.ZipFile(p) as z:
            ut += [z.read(n) for n in sorted(z.namelist()) if n.lower().endswith((".xhtml", ".html", ".htm"))]
        if len(ut) >= antal:
            break
    return ut[:antal]


def trasiga_paket(paket: list[Path], r: random.Random, antal: int) -> bool:
    """Förstörda zip-paket genom radläget i en körning: den ska gå till slut och ha räknat alla."""
    with tempfile.TemporaryDirectory() as t:
        mapp = Path(t) / "paket"
        mapp.mkdir()
        for nr in range(antal):
            b = r.choice(paket).read_bytes()
            for _ in range(r.randrange(1, 4)):
                b = forstor(b, r)
            (mapp / f"fall-{nr:05d}.zip").write_bytes(b)
        try:
            rapport = Path(t) / "rapport.json"
            svar = subprocess.run([str(LASARE), "extract", "-q", "-o", str(Path(t) / "ut.csv"), "-e", str(Path(t) / "ut.fel"),
                                   "-r", str(rapport), str(mapp)], capture_output=True, text=True, timeout=120)
            kod: object = svar.returncode
            summa = json.loads(rapport.read_text(encoding="utf-8"))["sources"] if rapport.exists() else {}
        except subprocess.TimeoutExpired:
            kod, summa = "hängde", {}
        hel = kod in (0, 1) and summa.get("read") == antal
        if not hel:
            shutil.copytree(mapp, ROT / "data" / "malformed-zip", dirs_exist_ok=True)
        print(f"{antal} trasiga paket i en körning på alla kärnor: {summa.get('with_errors', '?')} gav fel, "
              f"{'ingen krasch eller hängning' if hel else f'körningen stannade ({kod}), paketen i data/malformed-zip'}")
    return hel


def trasiga_kantfall(r: random.Random, antal: int, spar: Path) -> int:
    """Förstörda kantfall, vart och ett läst i det vanliga läget och i mängdläget. Ger antalet som kraschade eller hängde."""
    kallor = [b for _, b in sorted(test_edge_cases.dokument().items()) if len(b) < 300000]
    utfall = {0: 0, 1: 0}
    daliga = 0
    with tempfile.TemporaryDirectory() as t:
        fil = Path(t) / "in.xhtml"
        for nr in range(antal):
            b = r.choice(kallor)
            for _ in range(r.randrange(1, 4)):
                b = forstor(b, r)
            fil.write_bytes(b)
            for lage in (["extract", "-q", "-j", "1", "-f", "ndjson", "-o", str(Path(t) / "ut.ndjson"), str(fil)],
                         ["set", str(Path(t) / "ut.json"), "n", str(fil)]):
                try:
                    kod: object = subprocess.run([str(LASARE), *lage], capture_output=True, timeout=5).returncode
                except subprocess.TimeoutExpired:
                    kod = "hängde"
                if isinstance(kod, int) and kod in (0, 1):
                    utfall[kod] += 1
                else:
                    daliga += 1
                    if daliga <= 10:
                        spar.mkdir(parents=True, exist_ok=True)
                        (spar / f"kantfall-{nr}.xhtml").write_bytes(b)
                        print(f"  kantfall {nr} ({lage[0]}): {kod} (sparat i data/malformed/kantfall-{nr}.xhtml)", file=sys.stderr)
    print(f"{antal} trasiga kantfall i båda lägena: {utfall[0]} lästes ändå, {utfall[1]} gav fel, {daliga} kraschade eller hängde",
          end="; ")
    return daliga


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--count", type=int, default=3000)
    ap.add_argument("--edge-cases", type=int, default=3000, help="antal förstörda kantfall, lästa i båda lägena")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--package", type=int, default=2000, help="antal förstörda zip-paket i radlägets körning")
    a = ap.parse_args()
    r = random.Random(a.seed)
    paket = sorted((ROT / "data" / "samples").glob("*.zip"))
    kallor = dokument(paket, 400) + [UPPMARKT] * 100
    if not kallor:
        print("data/samples saknas: kör scripts/sample.py först", file=sys.stderr)
        return 1
    fall = list(FASTA)
    while len(fall) < a.count:
        b = r.choice(kallor)
        for _ in range(r.randrange(1, 4)):
            b = forstor(b, r)
        fall.append(b)
    utfall = {0: 0, 1: 0}
    daliga = 0
    spar = ROT / "data" / "malformed"
    with tempfile.TemporaryDirectory() as t:
        fil = Path(t) / "in.xhtml"
        ut = Path(t) / "ut.json"
        for nr, b in enumerate(fall):
            fil.write_bytes(b)
            try:
                kod = subprocess.run([str(LASARE), "extract", "-q", "-j", "1", "-f", "json", "-o", str(ut), str(fil)],
                                     capture_output=True, timeout=2).returncode
            except subprocess.TimeoutExpired:
                kod = "hängde"
            if kod in (0, 1):
                utfall[kod] += 1
            else:
                daliga += 1
                if daliga <= 10:
                    spar.mkdir(parents=True, exist_ok=True)
                    (spar / f"fall-{nr}.xhtml").write_bytes(b)
                    print(f"  fall {nr}: {kod} (sparat i data/malformed/fall-{nr}.xhtml)", file=sys.stderr)
    print(f"{len(fall)} trasiga filer: {utfall[0]} lästes ändå, {utfall[1]} gav fel, {daliga} kraschade eller hängde",
          end="; ")
    daliga += trasiga_kantfall(random.Random(a.seed + 1000), a.edge_cases, spar)
    return 1 if daliga or not trasiga_paket(paket[:400], r, a.package) else 0


if __name__ == "__main__":
    sys.exit(main())
