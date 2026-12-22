#!/usr/bin/env python3
"""Prövar läsaren på filer skrivna för att krascha den, hänga den eller få den att äta minne.

    python3 scripts/test_hostile.py [--show 20] [--only <del av namnet>]

scripts/test_malformed.py förstör riktiga dokument på måfå. Här står det som slumpen inte hittar: filer byggda med
avsikt. Dokument: entiteter som växer (billion laughs), nämner sig själva eller är hundratusen, DOCTYPE, CDATA,
kommentarer och taggar som aldrig tar slut, texter, attribut och namn på tiotals megabyte, hundratusentals element
i varandra, kedjor av fortsättningar i ring, relationer som pekar ut tiotusentals fakta, UTF-16 som tar slut mitt i
ett tecken. Paket: en zip klippt på varje ställe i sitt slut och på tvåhundra ställen till, varje byte i slutposten
och innehållsförteckningen bytt, varje bit i en packad ström vänd, storlekar som ljuger, filer som delar innehåll
(zip-bomben som packar upp samma megabyte tiotusen gånger), okända packmetoder, zip64, namn med ../ och nolltecken.
Kommandoraden: källor som inte finns, mappar i ring, listor som pekar på sig själva, utfiler som inte går att skriva.

Varje fall körs med ett tak för minnet (6 GB adressrymd) och en tidsgräns. Godkänt är slutkod 0 eller 1 (för
kommandoraden också 2) inom tiden. Allt annat räknas: krasch, signal, hängning eller minne över taket. De första
fallen som inte går igenom sparas i data/hostile/ så att de går att köra igen.
"""
import argparse
import os
import resource
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path

import test_edge_cases
from test_edge_cases import DTD, dok, sprak, text

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"
SPAR = ROT / "data" / "hostile"
MINNE = 6 << 30
IX = "http://www.xbrl.org/2013/inlineXBRL"
Fall = tuple[str, bytes, float]


def _tak() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MINNE, MINNE))


def kor(kommando: list[str], tid: float) -> object:
    """Slutkoden, eller ordet hängde."""
    try:
        return subprocess.run([str(LASARE), *kommando], capture_output=True, timeout=tid, preexec_fn=_tak).returncode
    except subprocess.TimeoutExpired:
        return "hängde"


def skratt(niva: int, bredd: int = 10) -> str:
    """Entiteter där var och en är `bredd` av den förra: den sista är bredd upphöjt till nivån tecken."""
    return '<!ENTITY l0 "ha">' + "".join(f'<!ENTITY l{k} "{("&l" + str(k - 1) + ";") * bredd}">' for k in range(1, niva + 1))


def fakta(antal: int, mall: str) -> bytes:
    return dok("<p>" + "".join(mall.format(k=k) for k in range(antal)) + "</p>\n").encode()


def dokument() -> Iterator[Fall]:
    """De elaka dokumenten: namn, innehåll och tidsgräns i sekunder."""
    yield "laughs-9-text.htm", text("&l9;", DTD.format(skratt(9))), 5
    yield "laughs-9-attribute.htm", sprak("&l9;", DTD.format(skratt(9))), 5
    yield "laughs-30-attribute.htm", sprak("&l30;", DTD.format(skratt(30, 2))), 5
    yield "laughs-16-deep.htm", sprak("&l16;", DTD.format(skratt(16, 3))), 5
    yield "laughs-quadratic.htm", sprak("&a;" * 50000, DTD.format('<!ENTITY a "' + "x" * 100000 + '">')), 10
    yield "laughs-many-facts.htm", dok("".join(f'<ix:nonNumeric name="e:N{k}" contextRef="c" xml:lang="&l4;">x</ix:nonNumeric>'
                                               for k in range(3000)), fore=DTD.format(skratt(4))).encode(), 10
    yield "entities-200000.htm", sprak("&e199999;&e1;", DTD.format("".join(f'<!ENTITY e{k} "v{k}">' for k in range(200000)))), 10
    yield "entities-same-name.htm", sprak("&e;", DTD.format('<!ENTITY e "v">' * 200000)), 10
    yield "entities-chain.htm", sprak("&e5000;", DTD.format('<!ENTITY e0 "v">' + "".join(
        f'<!ENTITY e{k} "&e{k - 1};">' for k in range(1, 5001)))), 10
    yield "entity-references-100000.htm", sprak("&a;" * 100000, DTD.format('<!ENTITY a "v">')), 10
    yield "entity-ampersands.htm", sprak("&" * 300000 + ";", DTD.format('<!ENTITY a "v">')), 10
    yield "entity-long-name.htm", sprak("&" + "a" * 3000000 + ";", DTD.format('<!ENTITY a "v">')), 10
    yield "entity-value-long.htm", sprak("&a;", DTD.format('<!ENTITY a "' + "v" * 20000000 + '">')), 10
    yield "doctype-never-ends.htm", (dok("", fore="<!DOCTYPE html [" + "<!ENTITY a 'v'>" * 100000)).encode(), 10
    yield "doctype-open-quote.htm", text("x", '<!DOCTYPE html [<!ENTITY a "' + "v" * 1000000 + "]>\n"), 10
    yield "doctype-brackets.htm", text("x", "<!DOCTYPE html " + "[" * 1000000 + "]>\n"), 10
    yield "doctype-comments.htm", text("x", "<!DOCTYPE html [" + "<!--" * 500000 + "]>\n"), 10
    yield "doctype-twice.htm", text("&a;", DTD.format('<!ENTITY a "1">') + DTD.format('<!ENTITY a "2">')), 5
    yield "doctype-after-root.htm", text("x").replace(b"</body>", DTD.format('<!ENTITY a "1">').encode() + b"</body>"), 5
    yield "ampersands.htm", text("&" * 5000000), 10
    yield "ampersand-hashes.htm", text("&#" * 3000000), 10
    yield "ampersand-names.htm", text("&a" * 3000000), 10
    yield "ampersand-long-number.htm", text("&#" + "9" * 5000000 + ";&#x" + "f" * 5000000 + ";"), 10
    yield "ampersands-in-attribute.htm", sprak("&" * 3000000), 10
    yield "less-thans.htm", dok("<" * 3000000).encode(), 10
    yield "greater-thans.htm", text(">" * 5000000), 10
    yield "cdata-never-ends.htm", text("<![CDATA[" + "x" * 20000000), 10
    yield "cdata-many.htm", text("<![CDATA[x]]>" * 1000000), 20
    yield "comment-never-ends.htm", text("<!--" + "x" * 20000000), 10
    yield "comments-many.htm", text("<!--x-->" * 1000000), 20
    yield "instruction-never-ends.htm", text("<?" + "x" * 20000000), 10
    yield "tag-never-ends.htm", text("<span " + "a='b' " * 2000000), 20
    yield "attribute-never-ends.htm", text('<span a="' + "x" * 20000000), 10
    yield "text-40-megabytes.htm", text("långt " * 6000000), 30
    yield "text-in-markup-40-megabytes.htm", text("<b>é</b> " * 4000000, attribut=' escape="true"'), 60
    yield "attribute-20-megabytes.htm", text("x", attribut=' title="' + "t" * 20000000 + '"'), 20
    yield "attributes-500000.htm", text("x", attribut="".join(f' a{k}="v"' for k in range(500000))), 30
    yield "attribute-same-500000.htm", text("x", attribut=' a="v"' * 500000), 30
    yield "name-10-megabytes.htm", dok(f'<{"n" * 10000000} xmlns:q="x"/>').encode(), 10
    yield "fact-name-10-megabytes.htm", dok(f'<ix:nonNumeric name="e:{"n" * 10000000}" contextRef="c">x</ix:nonNumeric>').encode(), 10
    yield "nested-200000.htm", dok("<i>" * 200000 + "x" + "</i>" * 200000).encode(), 20
    yield "nested-open-500000.htm", dok("<i>" * 500000).encode(), 20
    yield "nested-facts-20000.htm", dok('<ix:nonNumeric name="e:N" contextRef="c">' * 20000 + "x" + "</ix:nonNumeric>" * 20000).encode(), 60
    yield "nested-markup-fact-50000.htm", text("<i>" * 50000 + "x" + "</i>" * 50000, attribut=' escape="true"'), 30
    yield "nested-tuples-20000.htm", dok('<ix:tuple name="e:T">' * 20000 + "</ix:tuple>" * 20000).encode(), 60
    yield "closing-tags-only.htm", dok("</i>" * 1000000).encode(), 10
    yield "facts-300000.htm", fakta(300000, '<ix:nonNumeric name="e:N{k}" contextRef="c">v</ix:nonNumeric>'), 60
    yield "facts-same-300000.htm", fakta(300000, '<ix:nonFraction name="e:N" contextRef="c" unitRef="eur" decimals="0">{k}</ix:nonFraction>'), 60
    yield "continuation-chain-50000.htm", dok('<ix:nonNumeric name="e:N" contextRef="c" continuedAt="c0">x</ix:nonNumeric>' + "".join(
        f'<ix:continuation id="c{k}" continuedAt="c{k + 1}">y</ix:continuation>' for k in range(50000))).encode(), 30
    yield "continuation-ring.htm", dok('<ix:nonNumeric name="e:N" contextRef="c" continuedAt="a">x</ix:nonNumeric>'
                                       '<ix:continuation id="a" continuedAt="b">y</ix:continuation>'
                                       '<ix:continuation id="b" continuedAt="a">z</ix:continuation>').encode(), 5
    yield "continuation-shared-20000.htm", dok("".join(
        f'<ix:nonNumeric name="e:N{k}" contextRef="c" continuedAt="a">x</ix:nonNumeric>' for k in range(20000))
        + '<ix:continuation id="a">' + "y" * 100000 + "</ix:continuation>").encode(), 60
    yield "continuation-ids-same.htm", dok('<ix:nonNumeric name="e:N" contextRef="c" continuedAt="a">x</ix:nonNumeric>'
                                           + '<ix:continuation id="a" continuedAt="a">y</ix:continuation>' * 50000).encode(), 30
    yield "relationship-30000-by-30000.htm", dok(
        "".join(f'<ix:nonNumeric name="e:N{k}" contextRef="c" id="f{k}">v</ix:nonNumeric><ix:footnote id="n{k}">n</ix:footnote>'
                for k in range(30000))
        + f'<ix:relationship fromRefs="{" ".join(f"f{k}" for k in range(30000))}" toRefs="{" ".join(f"n{k}" for k in range(30000))}"/>'
    ).encode(), 60
    yield "relationship-in-resources-30000.htm", dok(
        "".join(f'<ix:nonNumeric name="e:N{k}" contextRef="c" id="f{k}">v</ix:nonNumeric><ix:footnote id="n{k}" xml:lang="en">n</ix:footnote>'
                for k in range(30000))).replace("</ix:resources>", '<ix:relationship fromRefs="' + " ".join(
                    f"f{k}" for k in range(30000)) + '" toRefs="' + " ".join(f"n{k}" for k in range(30000)) + '"/></ix:resources>').encode(), 60
    yield "relationship-facts-to-facts-30000.htm", dok(
        "".join(f'<ix:nonNumeric name="e:N{k}" contextRef="c" id="f{k}"{" target=" + chr(34) + "t" + chr(34) if k % 2 else ""}>v</ix:nonNumeric>'
                for k in range(30000))).replace("</ix:resources>", '<ix:relationship arcrole="http://www.xbrl.org/2009/arcrole/fact-explanatoryFact" '
                                                'fromRefs="' + " ".join(f"f{k}" for k in range(30000)) + '" toRefs="' + " ".join(
                                                    f"f{k}" for k in range(30000)) + '"/></ix:resources>').encode(), 60
    yield "relationships-100000.htm", dok('<ix:nonNumeric name="e:N" contextRef="c" id="f">v</ix:nonNumeric><ix:footnote id="n">n</ix:footnote>'
                                          + '<ix:relationship fromRefs="f" toRefs="n"/>' * 100000).encode(), 60
    yield "contexts-200000.htm", dok("".join(
        f'<xbrli:context id="k{k}"><xbrli:entity><xbrli:identifier scheme="s">i</xbrli:identifier></xbrli:entity>'
        f"<xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context>" for k in range(200000))).encode(), 60
    yield "context-dimensions-50000.htm", dok(
        '<xbrli:context id="k"><xbrli:entity><xbrli:identifier scheme="s">i</xbrli:identifier><xbrli:segment>'
        + "".join(f'<xbrldi:explicitMember xmlns:xbrldi="http://xbrl.org/2006/xbrldi" dimension="e:D{k}">e:M</xbrldi:explicitMember>'
                  for k in range(50000))
        + "</xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context>"
        + '<ix:nonNumeric name="e:N" contextRef="k">v</ix:nonNumeric>' * 2000).encode(), 60
    yield "unit-measures-100000.htm", dok('<xbrli:unit id="u">' + "<xbrli:measure>e:m</xbrli:measure>" * 100000 + "</xbrli:unit>"
                                          + '<ix:nonFraction name="e:N" contextRef="c" unitRef="u" decimals="0">1</ix:nonFraction>' * 2000).encode(), 60
    yield "namespaces-on-one-element.htm", dok("<i " + " ".join(f'xmlns:p{k}="u{k}"' for k in range(100000)) + ">x</i>").encode(), 30
    yield "namespaces-nested-5000.htm", dok("".join(f'<i xmlns:p{k}="u{k}" xmlns:e="http://e/{k}">' for k in range(5000))
                                            + '<ix:nonNumeric name="e:N" contextRef="c">v</ix:nonNumeric>' * 1000 + "</i>" * 5000).encode(), 60
    yield "number-5-million-digits.htm", dok('<ix:nonFraction name="e:N" contextRef="c" unitRef="eur" decimals="0" '
                                             f'format="ixt:num-dot-decimal">{"9" * 5000000}</ix:nonFraction>').encode(), 20
    yield "number-plain-5-million-digits.htm", dok('<ix:nonFraction name="e:N" contextRef="c" unitRef="eur" decimals="0" scale="400">'
                                                   f'{"9" * 5000000}</ix:nonFraction>').encode(), 20
    yield "number-attributes.htm", dok("".join(
        f'<ix:nonFraction name="e:N" contextRef="c" unitRef="eur" decimals="{d}" scale="{s}" sign="{g}">1</ix:nonFraction>'
        for d in ("9" * 5000, "-" + "9" * 5000, "INF", "", " ", "1e9") for s in ("9" * 5000, "-9" * 2500, "400", "-400", "401", "0x10", "")
        for g in ("-", "+", "--", ""))).encode(), 10
    yield "base-long.htm", dok(f'<base href="http://{"a" * 3000000}/"/>' + '<ix:nonNumeric name="e:N" contextRef="c" escape="true">'
                               + '<a href="../x">l</a>' * 3000 + "</ix:nonNumeric>").encode(), 60
    yield "links-dots.htm", dok('<base href="http://example.com/' + "a/" * 100000 + '"/><ix:nonNumeric name="e:N" contextRef="c" escape="true">'
                                + f'<a href="{"../" * 200000}x">l</a>' * 50 + "</ix:nonNumeric>").encode(), 60
    yield "utf16-40-megabytes.htm", b"\xff\xfe" + text("lång " * 4000000).decode().encode("utf-16-le"), 30
    yield "utf16-half-pairs.htm", b"\xff\xfe" + b"\x3d\xd8" * 5000000, 10
    yield "utf16-zeros.htm", b"\xff\xfe" + bytes(20000000), 20
    yield "utf8-zeros.htm", bytes(30000000), 10
    yield "utf8-latin1-declared-40-megabytes.htm", b'<?xml version="1.0" encoding="ISO-8859-1"?><a xmlns:ix="' + IX.encode() + b'">' + b"\xe9" * 40000000, 30
    yield "only-boms.htm", b"\xef\xbb\xbf" * 3000000, 10
    yield "declaration-never-ends.htm", b"<?xml version='1.0' encoding='" + b"x" * 20000000, 10
    yield "sec-words-long.htm", dok('<ix:nonNumeric name="e:N" contextRef="c" format="ixt-sec:numwordsen">'
                                    + "nine hundred ninety nine " * 400000 + "</ix:nonNumeric>").replace(
        "<ix:nonNumeric ", '<ix:nonNumeric xmlns:ixt-sec="http://www.sec.gov/inlineXBRL/transformation/2015-08-31" ').encode(), 20


def zip_poster(filer: list[tuple[bytes, bytes, int, int, int, int]], kommentar: bytes = b"", fore: bytes = b"",
               antal: int | None = None, cd_flytt: int = 0) -> bytes:
    """En zip byggd för hand. Varje fil: namn, lagrade data, metod, crc, uppackad storlek och flaggor."""
    ut = bytearray(fore)
    katalog = bytearray()
    for namn, data, metod, crc, storlek, flaggor in filer:
        plats = len(ut)
        ut += struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, flaggor, metod, 0, 0x21, crc & 0xFFFFFFFF, len(data) & 0xFFFFFFFF,
                          storlek & 0xFFFFFFFF, len(namn), 0) + namn + data
        katalog += struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, flaggor, metod, 0, 0x21, crc & 0xFFFFFFFF,
                               len(data) & 0xFFFFFFFF, storlek & 0xFFFFFFFF, len(namn), 0, 0, 0, 0, 0, plats) + namn
    n = len(filer) if antal is None else antal
    return bytes(ut + katalog + struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, n & 0xFFFF, n & 0xFFFF, len(katalog),
                                            (len(ut) + cd_flytt) & 0xFFFFFFFF, len(kommentar)) + kommentar)


def packad(data: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def fil(namn: str, data: bytes, metod: int = 8) -> tuple[bytes, bytes, int, int, int, int]:
    return (namn.encode(), packad(data) if metod == 8 else data, metod, zlib.crc32(data), len(data), 0)


def paket() -> Iterator[Fall]:
    """De elaka paketen ett och ett: namn, innehåll och tidsgräns."""
    litet = test_edge_cases.dokument()["base.htm"]
    nollor = bytes(50 << 20)
    yield "bomb-300-megabytes.zip", zip_poster([fil("a.xhtml", bytes(300 << 20))]), 30
    yield "bomb-300-megabytes-with-facts.zip", zip_poster([fil("a.xhtml", litet.replace(b"</body>", b" " * (300 << 20) + b"</body>"))]), 60
    yield "bomb-2-gigabytes.zip", zip_poster([(b"a.xhtml", packad(bytes(1 << 20)) * 1, 8, 0, 2 << 30, 0)]), 30
    samma = packad(nollor)
    crc = zlib.crc32(nollor)
    yield "bomb-shared-content-3000.zip", _delat(samma, crc, len(nollor), 3000), 60
    yield "bomb-shared-facts-3000.zip", _delat(packad(litet), zlib.crc32(litet), len(litet), 3000), 60
    yield "bomb-many-small-60000.zip", zip_poster([fil(f"d{k}.xhtml", b"<a/>", 0) for k in range(60000)]), 60
    yield "size-says-less.zip", zip_poster([(b"a.xhtml", packad(nollor), 8, crc, 10, 0)]), 20
    yield "size-says-more.zip", zip_poster([(b"a.xhtml", packad(litet), 8, zlib.crc32(litet), 900 << 20, 0)]), 20
    yield "size-says-4-gigabytes.zip", zip_poster([(b"a.xhtml", packad(litet), 8, zlib.crc32(litet), 0xFFFFFFFF, 0)]), 20
    yield "stored-size-says-more.zip", zip_poster([(b"a.xhtml", litet, 0, zlib.crc32(litet), len(litet) + 1000, 0)]), 5
    yield "stored-size-says-zero.zip", zip_poster([(b"a.xhtml", litet, 0, zlib.crc32(litet), 0, 0)]), 5
    yield "checksum-wrong.zip", zip_poster([(b"a.xhtml", packad(litet), 8, 1, len(litet), 0)]), 5
    for metod in (1, 6, 9, 12, 14, 93, 95, 98, 99, 0xFFFF):
        yield f"method-{metod}.zip", zip_poster([(b"a.xhtml", packad(litet), metod, zlib.crc32(litet), len(litet), 0)]), 5
    for flaggor in (0x0001, 0x0008, 0x0040, 0x0800, 0x2000, 0xFFFF):
        yield f"flags-{flaggor:04x}.zip", zip_poster([(b"a.xhtml", packad(litet), 8, zlib.crc32(litet), len(litet), flaggor)]), 5
    for namn in (b"../../a.xhtml", b"/etc/a.xhtml", b"a\x00.xhtml", b"\xff\xfe.xhtml", b"a.xhtml/", b"", b".xhtml", b"x" * 65535 + b".xhtml"[:0],
                 b"C:\\a.xhtml", b"a.XHTML", b"a.xhtml ", b"a" * 60000 + b".htm"):
        yield f"name-{namn[:12].hex()}-{len(namn)}.zip", zip_poster([(namn, packad(litet), 8, zlib.crc32(litet), len(litet), 0)]), 5
    yield "names-same.zip", zip_poster([fil("a.xhtml", litet)] * 3), 5
    yield "comment-with-end-record.zip", zip_poster([fil("a.xhtml", litet)], kommentar=struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 0, 0, 0, 0, 0)), 5
    yield "comment-65535.zip", zip_poster([fil("a.xhtml", litet)], kommentar=b"k" * 65535), 5
    yield "junk-before.zip", zip_poster([fil("a.xhtml", litet)], fore=b"MZ" + bytes(1 << 20)), 5
    yield "junk-after.zip", zip_poster([fil("a.xhtml", litet)]) + bytes(70000), 5
    yield "count-says-more.zip", zip_poster([fil("a.xhtml", litet)], antal=60000), 5
    yield "count-says-fewer.zip", zip_poster([fil(f"a{k}.xhtml", litet) for k in range(50)], antal=1), 5
    yield "count-says-zero.zip", zip_poster([fil("a.xhtml", litet)], antal=0), 5
    for flytt in (1, -1, 1000, -1000, 0x7FFFFFFF, -0x80000000):
        yield f"directory-moved-{flytt}.zip", zip_poster([fil("a.xhtml", litet)], cd_flytt=flytt), 5
    yield "empty.zip", zip_poster([]), 5
    yield "only-folders.zip", zip_poster([(b"a/", b"", 0, 0, 0, 0), (b"a/b/", b"", 0, 0, 0, 0)]), 5
    yield "zip-inside.zip", zip_poster([fil("inner.zip", zip_poster([fil("a.xhtml", litet)])), fil("a.xhtml", litet)]), 5
    hel = zip_poster([fil("a.xhtml", litet), fil("b.htm", litet, 0)])
    yield "zip64-locator.zip", hel[:-22] + struct.pack("<IQHHIIQQQQ", 0x06064B50, 44, 45, 45, 0, 0, 2, 2, 100, 50) + struct.pack(
        "<IIQI", 0x07064B50, 0, len(hel) - 22, 1) + hel[-22:-10] + b"\xff" * 8 + b"\x00\x00", 5
    yield "end-record-twice.zip", hel + hel[-22:], 5
    yield "end-record-only.zip", hel[-22:], 5
    for namn, strom in (("block-type-3", b"\x07"), ("stored-wrong-length", b"\x01\x05\x00\x00\x00abcde"), ("stored-cut", b"\x01\xff\xff\x00\x00ab"),
                        ("dynamic-cut", b"\x05\xe0"), ("dynamic-ones", b"\x05" + b"\xff" * 300), ("fixed-ones", b"\x03" + b"\xff" * 300),
                        ("fixed-zeros", b"\x03" + bytes(300)), ("distance-too-far", b"\x4b\x04\x82\x00\x00\x00\x00\x00"), ("empty", b""),
                        ("fixed-long-repeat", b"\x63\x18\x05\xa3\x60\x14\x8c\x02\x08\x00\x00" * 50),
                        ("stored-forever", b"\x00\x00\x00\xff\xff" * 200000)):
        yield f"deflate-{namn}.zip", zip_poster([(b"a.xhtml", strom, 8, 0, 100000, 0)]), 10


def _delat(data: bytes, crc: int, storlek: int, antal: int) -> bytes:
    """Zip-bomben där alla filer delar samma packade data: en lokal post, många rader i innehållsförteckningen."""
    lokal = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 8, 0, 0x21, crc, len(data), storlek, 7, 0) + b"a.xhtml" + data
    katalog = b"".join(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0, 8, 0, 0x21, crc, len(data), storlek, 12, 0, 0, 0, 0, 0, 0)
                       + f"a{k:05d}.xhtml".encode() for k in range(antal))
    return lokal + katalog + struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, antal, antal, len(katalog), len(lokal), 0)


def svep() -> dict[str, bytes]:
    """Paket som körs tillsammans i en körning: en liten riktig zip klippt, med bytta byte och med vända bitar."""
    d = test_edge_cases.dokument()
    ut: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory() as t:
        with zipfile.ZipFile(Path(t) / "z.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for namn in ("base.htm", "cdata.htm", "entities-declared.htm", "sec-formats.htm", "utf16-le.htm"):
                z.writestr(namn, d[namn])
        hel = (Path(t) / "z.zip").read_bytes()
    n = len(hel)
    for k in sorted(set(range(n - 120, n)) | set(range(0, n, max(1, n // 200)))):
        ut[f"cut-{k:06d}.zip"] = hel[:k]
    katalog = struct.unpack("<I", hel[-6:-2])[0]
    for k in list(range(n - 22, n)) + list(range(katalog, min(katalog + 60, n))) + list(range(0, 40)):
        for v in (0x00, 0xFF, 0x7F, 0x80, hel[k] ^ 1):
            ut[f"byte-{k:06d}-{v:02x}.zip"] = hel[:k] + bytes([v]) + hel[k + 1:]
    liten = d["base.htm"][:1200]
    strom = packad(liten)
    for bit in range(len(strom) * 8):
        vand = bytearray(strom)
        vand[bit // 8] ^= 1 << (bit % 8)
        ut[f"bit-{bit:05d}.zip"] = zip_poster([(b"a.xhtml", bytes(vand), 8, zlib.crc32(liten), len(liten), 0)])
    for k in range(0, len(strom)):
        ut[f"stream-cut-{k:05d}.zip"] = zip_poster([(b"a.xhtml", strom[:k], 8, zlib.crc32(liten), len(liten), 0)])
    return ut


def kor_svep(visa: int) -> tuple[int, int]:
    """Alla svepets paket i en körning på alla kärnor. Ger (antal paket, antal som fällde körningen). Stannar
    körningen prövas paketen ett i taget, så att de som fäller den går att spara."""
    alla = svep()
    with tempfile.TemporaryDirectory() as t:
        mapp = Path(t) / "paket"
        mapp.mkdir()
        for namn, data in alla.items():
            (mapp / namn).write_bytes(data)
        kod = kor(["extract", "-q", "-o", os.devnull, "-e", str(Path(t) / "fel.csv"), "-r", str(Path(t) / "r.json"), str(mapp)], 300)
        if kod in (0, 1):
            return len(alla), 0
        daliga = 0
        for namn in sorted(alla):
            if kor(["extract", "-q", "-j", "1", "-o", os.devnull, str(mapp / namn)], 10) not in (0, 1):
                daliga += 1
                if daliga <= visa:
                    SPAR.mkdir(parents=True, exist_ok=True)
                    shutil.copy(mapp / namn, SPAR / namn)
                    print(f"  svepet, {namn}: kraschade eller hängde (sparat i data/hostile/)")
        return len(alla), max(daliga, 1)


def kommandorader(t: Path) -> Iterator[tuple[str, list[str], float]]:
    """Kommandorader och filsystem som inte är som de ska: namn, argument och tidsgräns."""
    bra = t / "bra.htm"
    bra.write_bytes(test_edge_cases.dokument()["base.htm"])
    ut = ["-o", os.devnull]
    yield "source-missing", ["extract", *ut, str(t / "finns-inte.zip")], 5
    yield "source-empty-file", ["extract", *ut, _skriv(t / "tom.xhtml", b"")], 5
    yield "source-empty-zip-file", ["extract", *ut, _skriv(t / "tom.zip", b"")], 5
    yield "source-dev-null", ["extract", *ut, os.devnull], 5
    yield "source-empty-folder", ["extract", *ut, _mapp(t / "tommapp")], 5
    yield "source-document-named-zip", ["extract", *ut, _skriv(t / "dokument.zip", bra.read_bytes())], 5
    yield "source-zip-named-htm", ["extract", *ut, _skriv(t / "paket.htm", zip_poster([fil("a.xhtml", bra.read_bytes())]))], 5
    yield "source-unreadable", ["extract", *ut, _skriv(t / "last.xhtml", bra.read_bytes(), 0)], 5
    yield "source-name-not-utf8", ["extract", *ut, _mapp(t / "namn", {b"\xff\xfe.xhtml": bra.read_bytes(), "å ä ö.xhtml".encode(): bra.read_bytes()})], 5
    yield "source-same-200-times", ["extract", *ut, *[str(bra)] * 200], 20
    ring = t / "ring"
    (ring / "a" / "b").mkdir(parents=True)
    (ring / "a" / "b" / "upp").symlink_to(ring)
    (ring / "a" / "sig").symlink_to(ring / "a")
    (ring / "a" / "x.xhtml").write_bytes(bra.read_bytes())
    (ring / "a" / "borta.xhtml").symlink_to(t / "finns-inte")
    yield "folder-links-in-a-ring", ["extract", *ut, str(ring)], 20
    djup = t / "djup"
    djupast = djup
    for _ in range(150):
        djupast = djupast / "d"
    djupast.mkdir(parents=True)
    (djupast / "x.xhtml").write_bytes(bra.read_bytes())
    yield "folder-150-deep", ["extract", *ut, str(djup)], 20
    lista = t / "lista.txt"
    lista.write_text(f"{lista}\n{bra}\n{lista}\n", encoding="utf-8")
    yield "list-names-itself", ["extract", *ut, str(lista)], 10
    yield "list-100000-missing", ["extract", *ut, _skriv(t / "saknas.txt", "".join(f"/finns/inte/{k}.zip\n" for k in range(100000)).encode())], 30
    yield "list-binary", ["extract", *ut, _skriv(t / "binar.txt", bytes(range(256)) * 4000)], 10
    yield "list-one-long-line", ["extract", *ut, _skriv(t / "rad.txt", b"a" * 5000000)], 10
    yield "list-empty-lines", ["extract", *ut, _skriv(t / "tomma.txt", b"\n" * 1000000 + str(bra).encode() + b"\r\n\r\n")], 10
    yield "output-is-a-folder", ["extract", "-o", str(t), str(bra)], 5
    yield "output-full-disk", ["extract", "-o", "/dev/full", str(bra)], 5
    yield "output-missing-folder", ["extract", "-o", str(t / "finns" / "inte" / "ut.csv"), str(bra)], 5
    yield "errors-full-disk", ["extract", *ut, "-e", "/dev/full", str(t / "finns-inte.zip")], 5
    yield "report-full-disk", ["extract", *ut, "-r", "/dev/full", str(bra)], 5
    yield "output-is-the-source", ["extract", "-o", _skriv(t / "sig.htm", bra.read_bytes()), str(t / "sig.htm")], 5
    for namn, argument in (("no-arguments", []), ("extract-alone", ["extract"]), ("unknown-flag", ["extract", "--nej", str(bra)]),
                           ("flag-without-value", ["extract", str(bra), "-o"]), ("format-unknown", ["extract", "-f", "xml", str(bra)]),
                           ("jobs-zero", ["extract", *ut, "-j", "0", str(bra)]), ("jobs-negative", ["extract", *ut, "-j", "-1", str(bra)]),
                           ("jobs-huge", ["extract", *ut, "-j", "99999999999999999999", str(bra)]),
                           ("jobs-100000", ["extract", *ut, "-j", "100000", str(bra)]), ("jobs-word", ["extract", *ut, "-j", "many", str(bra)]),
                           ("set-alone", ["set"]), ("set-missing-document", ["set", str(t / "m.json"), "n", str(t / "finns-inte.htm")]),
                           ("set-output-full-disk", ["set", "/dev/full", "n", str(bra)]),
                           ("set-same-document-300-times", ["set", str(t / "m.json"), "n", *[str(bra)] * 300]),
                           ("argument-1-megabyte", ["extract", *ut, "a" * 120000]), ("empty-argument", ["extract", *ut, ""]),
                           ("help-with-more", ["--help", "extract"]), ("version-with-more", ["--version", "x"])):
        yield namn, argument, 30


def _skriv(vag: Path, data: bytes, rattighet: int = 0o644) -> str:
    vag.write_bytes(data)
    vag.chmod(rattighet)
    return str(vag)


def _mapp(vag: Path, filer: dict[bytes, bytes] | None = None) -> str:
    vag.mkdir()
    for namn, data in (filer or {}).items():
        with open(os.path.join(os.fsencode(vag), namn), "wb") as f:
            f.write(data)
    return str(vag)


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--show", type=int, default=20, help="hur många fall som inte går igenom som skrivs ut och sparas")
    ap.add_argument("--only", default="", help="kör bara fall vars namn har den här texten")
    a = ap.parse_args()
    daliga = 0
    antal = {"dokument": 0, "dokument i mängdläget": 0, "paket": 0, "kommandorader": 0}
    koder = {0: 0, 1: 0, 2: 0}

    def bedom(slag: str, namn: str, kod: object, data: bytes | None, godkanda: tuple[int, ...] = (0, 1)) -> None:
        nonlocal daliga
        antal[slag] += 1
        if isinstance(kod, int) and kod in godkanda:
            koder[kod] += 1
            return
        daliga += 1
        if daliga <= a.show:
            print(f"  {slag}, {namn}: {'hängde' if kod == 'hängde' else f'slutkod {kod}'}")
            if data is not None:
                SPAR.mkdir(parents=True, exist_ok=True)
                (SPAR / namn).write_bytes(data)

    with tempfile.TemporaryDirectory() as t:
        mapp = Path(t)
        for namn, data, tid in dokument():
            if a.only in namn:
                (mapp / namn).write_bytes(data)
                bedom("dokument", namn, kor(["extract", "-q", "-j", "1", "-f", "json", "-o", os.devnull, str(mapp / namn)], tid), data)
                bedom("dokument i mängdläget", namn, kor(["set", str(mapp / "ut.json"), "n", str(mapp / namn)], tid), data)
                (mapp / namn).unlink()
        for namn, data, tid in paket():
            if a.only in namn:
                (mapp / namn).write_bytes(data)
                bedom("paket", namn, kor(["extract", "-q", "-j", "1", "-o", os.devnull, str(mapp / namn)], tid), data)
                (mapp / namn).unlink()
        if not a.only or a.only in "kommandorader":
            for namn, argument, tid in kommandorader(mapp / _mapp(mapp / "kommandorader")):
                bedom("kommandorader", namn, kor(argument, tid), None, (0, 1, 2))
    svepta, svepfel = kor_svep(a.show) if not a.only or a.only in "svepet" else (0, 0)
    print(f"elaka filer: {antal['dokument']} dokument (också i mängdläget), {antal['paket']} paket, {svepta} klippta och "
          f"ändrade paket i en körning och {antal['kommandorader']} kommandorader ({koder[0]} lästes, {koder[1]} gav fel, "
          f"{koder[2]} nekades som kommandorad): {daliga + svepfel} kraschade, hängde eller tog för mycket minne")
    return 1 if daliga or svepfel else 0


if __name__ == "__main__":
    sys.exit(main())
