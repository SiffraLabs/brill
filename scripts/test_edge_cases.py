#!/usr/bin/env python3
"""Prövar läsaren mot Arelle på dokument som är ovanliga men ska gå att läsa: kantfallen.

    python3 scripts/test_edge_cases.py                    # läsaren mot expected/edge-cases.json
    .venv/bin/python scripts/test_edge_cases.py --create  # skriver expected/edge-cases.json på nytt, med Arelles svar
    python3 scripts/test_edge_cases.py --write <fil.zip>  # sparar paketet med dokumenten, för att se på dem

Urvalens riktiga rapporter är skrivna av en handfull program och ser likadana ut. Här står det de inte har: ett
litet dokument i många skepnader (UTF-8 med och utan märke, UTF-16, ISO-8859-1 och -15, Windows-1252), CDATA,
teckenreferenser, DOCTYPE med egna entiteter, okända entiteter, lösa &, styrtecken, kommentarer mitt i tal,
egna prefix, vagnreturer, texter på flera megabyte, djupa träd och SEC:s format på tal. Arelle (med SEC:s tillägg)
har läst vart och ett, och svaren står i expected/edge-cases.json: fakta för små dokument, antal och sha256 för stora.

Läsaren ska ge samma fakta, i alla tre format. Där den med avsikt svarar annorlunda står dokumentet i
expected/edge-case-deviations.txt med skälet och med sha256 för läsarens svar, så att också avvikelsen ligger fast.
En rad där som inte behövs gör provet rött, och provet prövar sig självt: ett ändrat värde i facit ska upptäckas.
"""
import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import records

ROT = Path(__file__).resolve().parent.parent
LASARE = ROT / "data" / "build" / "brill"
FACIT = ROT / "expected" / "edge-cases.json"
AVVIKELSER = ROT / "expected" / "edge-case-deviations.txt"
PAKET = "edge-cases.zip"
SMATT = 40

HUVUD = '''<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:iso4217="http://www.xbrl.org/2003/iso4217" xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12" xmlns:ixt-sec="http://www.sec.gov/inlineXBRL/transformation/2015-08-31" xmlns:e="http://example.com/e" xml:lang="en">
<head><title>t</title></head><body><div style="display:none"><ix:header><ix:resources>
<xbrli:context id="c"><xbrli:entity><xbrli:identifier scheme="http://example.com/id">ID 1</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:unit id="eur"><xbrli:measure>iso4217:EUR</xbrli:measure></xbrli:unit>
</ix:resources></ix:header></div>
'''
DEKLARATION = '<?xml version="1.0" encoding="UTF-8"?>\n'
GRUND = '''<p><ix:nonNumeric name="e:Name" contextRef="c">Société Générale &amp; Söner AB, 5 &lt; 6 €</ix:nonNumeric>
<ix:nonFraction name="e:Revenue" contextRef="c" unitRef="eur" decimals="-3" scale="3" format="ixt:num-dot-decimal">1,234.5</ix:nonFraction>
<ix:nonNumeric name="e:Policy" contextRef="c" escape="true"><b>Bold é</b> text<br/>line</ix:nonNumeric>
<ix:nonNumeric name="e:Date" contextRef="c" format="ixt:date-monthname-day-year-en">December 31, 2025</ix:nonNumeric>
<ix:nonNumeric name="e:Box" contextRef="c" format="ixt-sec:boolballotbox">☒</ix:nonNumeric>
<ix:nonNumeric name="e:State" contextRef="c" format="ixt-sec:stateprovnameen">New York</ix:nonNumeric></p>
'''
DTD = "<!DOCTYPE html [\n{}\n]>\n"
SKRATT = "".join(f'<!ENTITY l{k} "{"&l" + str(k - 1) + ";" if k else "ha"}{("&l" + str(k - 1) + ";") * 9 if k else ""}">'
                 for k in range(6))


def dok(kropp: str, deklaration: str = DEKLARATION, fore: str = "") -> str:
    return deklaration + fore + HUVUD + kropp + "</body></html>\n"


def text(varde: str, fore: str = "", attribut: str = "") -> bytes:
    """Ett dokument med ett textfaktum."""
    return dok(f'<p><ix:nonNumeric name="e:Name" contextRef="c"{attribut}>{varde}</ix:nonNumeric></p>\n', fore=fore).encode()


def uppmarkt(varde: str, fore: str = "") -> bytes:
    return text(varde, fore, ' escape="true"')


def sprak(varde: str, fore: str = "") -> bytes:
    """Ett dokument där det prövade står i ett attributvärde: faktumets språk."""
    return text("x", fore, f' xml:lang="{varde}"')


def tal(*varden: str) -> bytes:
    rader_ = "".join(f'<ix:nonFraction name="e:N{k}" contextRef="c" unitRef="eur" decimals="0"{v.partition("|")[0]}>'
                     f'{v.partition("|")[2]}</ix:nonFraction>\n' for k, v in enumerate(varden))
    return dok(f"<p>{rader_}</p>\n").encode()


def _kodningar() -> dict[str, bytes]:
    """Samma dokument i olika teckenkodningar, med och utan märke (BOM)."""
    d: dict[str, bytes] = {}
    utan = dok(GRUND, deklaration="")
    latin = GRUND.replace("☒", "&#9746;")
    d["base.htm"] = dok(GRUND).encode()
    d["bom.htm"] = b"\xef\xbb\xbf" + dok(GRUND).encode()
    d["bom-no-declaration.htm"] = b"\xef\xbb\xbf" + utan.encode()
    d["bom-declares-latin1.htm"] = b"\xef\xbb\xbf" + dok(GRUND, '<?xml version="1.0" encoding="ISO-8859-1"?>\n').encode()
    d["bom-twice.htm"] = b"\xef\xbb\xbf\xef\xbb\xbf" + dok(GRUND).encode()
    d["bom-inside-text.htm"] = dok(GRUND.replace("Söner", "Sö\ufeffner")).encode()
    d["no-declaration.htm"] = utan.encode()
    d["declaration-single-quotes.htm"] = dok(GRUND, "<?xml version='1.0' encoding='utf-8' standalone='yes'?>\n").encode()
    d["xml-1-1.htm"] = dok(GRUND, '<?xml version="1.1" encoding="UTF-8"?>\n').encode()
    d["utf16-le.htm"] = b"\xff\xfe" + dok(GRUND, '<?xml version="1.0" encoding="UTF-16"?>\n').encode("utf-16-le")
    d["utf16-be.htm"] = b"\xfe\xff" + dok(GRUND, '<?xml version="1.0" encoding="UTF-16"?>\n').encode("utf-16-be")
    d["utf16-no-declaration.htm"] = b"\xff\xfe" + utan.encode("utf-16-le")
    d["utf16-no-bom.htm"] = dok(GRUND, '<?xml version="1.0" encoding="UTF-16LE"?>\n').encode("utf-16-le")
    d["utf16-be-no-bom.htm"] = dok(GRUND, '<?xml version="1.0" encoding="UTF-16BE"?>\n').encode("utf-16-be")
    d["utf16-declares-utf8.htm"] = b"\xff\xfe" + dok(GRUND).encode("utf-16-le")
    d["utf16-outside-bmp.htm"] = b"\xff\xfe" + text("a😀b 𝔘", "").decode().replace(
        'encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16-le")
    d["utf16-odd-length.htm"] = b"\xff\xfe" + utan.encode("utf-16-le") + b"\x0a"
    d["utf16-half-pair.htm"] = b"\xff\xfe" + text("aXb").decode().replace(DEKLARATION, "").encode("utf-16-le").replace(
        "X".encode("utf-16-le"), b"\x3d\xd8")
    d["latin1.htm"] = dok(latin.replace("€", "&#8364;"), '<?xml version="1.0" encoding="ISO-8859-1"?>\n').encode("latin-1")
    d["latin9.htm"] = dok(latin.replace("Söner", "Šöner Œuvre Ÿ ž"), '<?xml version="1.0" encoding="ISO-8859-15"?>\n').encode("iso-8859-15")
    d["windows-1252.htm"] = dok(latin.replace("Söner", "Söner “quoted” – ™"), '<?xml version="1.0" encoding="windows-1252"?>\n').encode("cp1252")
    d["us-ascii.htm"] = dok(GRUND, '<?xml version="1.0" encoding="US-ASCII"?>\n').encode("ascii", "xmlcharrefreplace")
    d["us-ascii-with-utf8.htm"] = dok(GRUND, '<?xml version="1.0" encoding="US-ASCII"?>\n').encode()
    d["utf8-declares-utf16.htm"] = dok(GRUND, '<?xml version="1.0" encoding="UTF-16"?>\n').encode()
    d["utf8-with-latin1-bytes.htm"] = dok(latin.replace("€", "E")).encode("latin-1")
    d["utf8-broken.htm"] = text("aXb").replace(b"aXb", b"a\xc3\x28b")
    d["utf8-overlong.htm"] = text("aXb").replace(b"aXb", b"a\xc0\xafb")
    d["utf8-cut-at-end.htm"] = text("aXb").partition(b"Xb")[0] + b"\xe2\x82"
    d["windows-1250.htm"] = dok(latin.replace("é", "ě"), '<?xml version="1.0" encoding="windows-1250"?>\n').encode("cp1250")
    d["latin2.htm"] = dok(latin.replace("é", "ě").replace("€", "E"), '<?xml version="1.0" encoding="ISO-8859-2"?>\n').encode("iso-8859-2")
    d["shift-jis.htm"] = dok(latin.replace("€", "円").replace("é", "e").replace("ö", "o"),
                             '<?xml version="1.0" encoding="Shift_JIS"?>\n').encode("shift_jis")
    d["utf32.htm"] = dok(GRUND, '<?xml version="1.0" encoding="UTF-32"?>\n').encode("utf-32")
    d["ebcdic.htm"] = dok(GRUND.replace("€", "E").replace("☒", "X").replace("é", "e").replace("ö", "o"),
                          '<?xml version="1.0" encoding="cp037"?>\n').encode("cp037")
    return d


def _runt_dokumentet() -> dict[str, bytes]:
    """Det som står före och efter dokumentet: DOCTYPE, kommentarer, skräp och radslut."""
    d: dict[str, bytes] = {}
    d["doctype-xhtml.htm"] = dok(GRUND, fore='<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
                                 '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n').encode()
    d["doctype-html5.htm"] = dok(GRUND, fore="<!DOCTYPE html>\n").encode()
    d["doctype-other-declarations.htm"] = dok(GRUND, fore='<!DOCTYPE html [<!ENTITY % p "<!ENTITY x \'y\'>"> %p; <!-- c --> '
                                              '<?pi x?> <!ELEMENT html ANY> <!ATTLIST html a CDATA "d>]">]>\n').encode()
    d["comment-before.htm"] = dok(GRUND, fore="<!-- before --><?pi before?>\n").encode()
    d["comment-after.htm"] = dok(GRUND).encode() + b"\n<!-- after -->\n<?pi after?>\n\n"
    d["text-after.htm"] = dok(GRUND).encode() + b"junk"
    d["space-before.htm"] = b"\n  " + dok(GRUND).encode()
    d["carriage-returns.htm"] = dok(GRUND.replace("text<br/>line", "text\nline\n2").replace("AB,", "AB,\n")).replace("\n", "\r\n").encode()
    d["carriage-returns-only.htm"] = dok(GRUND.replace("text<br/>line", "text\nline\n2").replace("AB,", "AB,\n")).replace("\n", "\r").encode()
    return d


def _cdata_och_referenser() -> dict[str, bytes]:
    """CDATA, kommentarer, teckenreferenser och styrtecken."""
    d: dict[str, bytes] = {}
    d["cdata.htm"] = dok('''<p><ix:nonNumeric name="e:Name" contextRef="c"><![CDATA[Société <b>&amp; ]]]]><![CDATA[> Söner]]> AB</ix:nonNumeric>
<ix:nonFraction name="e:Revenue" contextRef="c" unitRef="eur" decimals="0"><![CDATA[1234]]></ix:nonFraction>
<ix:nonNumeric name="e:Policy" contextRef="c" escape="true"><b>Bold</b><![CDATA[ <i>not markup</i> & ]]>text</ix:nonNumeric>
<![CDATA[<ix:nonNumeric name="e:Fake" contextRef="c">not a fact</ix:nonNumeric>]]>
<ix:nonNumeric name="e:Empty" contextRef="c"><![CDATA[]]></ix:nonNumeric>
<ix:nonNumeric name="e:Brackets" contextRef="c"><![CDATA[]]]]><![CDATA[>]]>]] &gt; ]]&gt;</ix:nonNumeric></p>
''').encode()
    d["comments.htm"] = dok('''<p><ix:nonNumeric name="e:Name" contextRef="c">So<!-- c -->ci<?pi d?>été<!----> AB</ix:nonNumeric>
<ix:nonFraction name="e:Revenue" contextRef="c" unitRef="eur" decimals="0">12<!-- x -->34<?p ?></ix:nonFraction>
<ix:nonNumeric name="e:Policy" contextRef="c" escape="true"><b>Bold<!-- c --></b><?pi d?> text</ix:nonNumeric>
<!-- <ix:nonNumeric name="e:Fake" contextRef="c">not a fact</ix:nonNumeric> --></p>
''').encode()
    d["character-references.htm"] = dok('''<p><ix:nonNumeric name="e:Name" contextRef="c">&#83;&#x6F;&#x0000063;i&#233;t&#xE9; &#x20AC; &#128512; &#x1F600; &#9;tab&#10;nl&#13;cr &#x10FFFF;</ix:nonNumeric>
<ix:nonFraction name="e:Revenue" contextRef="c" unitRef="eur" decimals="0">&#49;&#x32;3</ix:nonFraction>
<ix:nonNumeric name="e:Attr" contextRef="&#99;" title="a&#10;b&#9;c&#13;d">x</ix:nonNumeric>
<ix:nonNumeric name="e:Policy" contextRef="c" escape="true"><a href="x?a=1&amp;b=2" title="&lt;&quot;&#39;&gt;">&lt;tag&gt; &amp;amp; &#38;</a></ix:nonNumeric></p>
''').encode()
    d["character-references-odd.htm"] = text("a&lt;b&gt;c&quot;d&apos;e&amp;f&LT;g&Amp;h&#x41;i&#X41;j&#65;k")
    d["character-references-broken.htm"] = text("a&#;b&#x;c&#xZZ;d&#12a;e&#65a;f&#x41g;h&#")
    d["character-references-out-of-range.htm"] = text("a&#99999999999;b&#x110000;c&#0;d&#x0;e&#00;f")
    d["character-references-control.htm"] = text("a&#x7f;b&#x85;c&#x9f;d&#xB;e&#xC;f&#x1F;g&#xFFFE;h&#1;i")
    d["character-reference-surrogate.htm"] = text("a&#xD83D;&#xDE00;b")
    d["control-characters.htm"] = text("a\x01b\x1bc\x08d\x0ce\x0bf\x00g\x7fh\u0085i\u2028j\ufffek\uffffl")
    d["control-character-in-number.htm"] = tal("|12\x0134", "|12&nbsp;34", "|12&34", "|1&#x200B;2")
    d["control-character-in-name.htm"] = dok('<p><ix:nonNumeric name="e:Na\x01me" contextRef="c">x</ix:nonNumeric></p>\n').encode()
    return d


def _entiteter() -> dict[str, bytes]:
    """Entiteter: deklarerade, okända, pekande på andra filer, växande och i ring, och lösa &."""
    d: dict[str, bytes] = {}
    d["entities-declared.htm"] = dok('''<p><ix:nonNumeric name="e:Name" contextRef="c">&co; and &nested; &lt;</ix:nonNumeric>
<ix:nonFraction name="e:Revenue" contextRef="c" unitRef="eur" decimals="0">12&num;34</ix:nonFraction>
<ix:nonNumeric name="e:Attr" contextRef="&ctx;" title="&co;">x</ix:nonNumeric>
<ix:nonNumeric name="&name;" contextRef="c" xml:lang="&lang;">y</ix:nonNumeric></p>
''', fore=DTD.format('<!ENTITY co "Company &amp; Co">\n<!ENTITY nested "[&co;]">\n<!ENTITY num "99">\n<!ENTITY ctx "c">\n'
                     '<!ENTITY markup "<b>bold</b>">\n<!ENTITY name "e:Named">\n<!ENTITY lang "sv">')).encode()
    d["entities-declared-in-markup.htm"] = uppmarkt('a &co; <b title="&co;">b &nbsp; c</b> d', DTD.format('<!ENTITY co "Company">'))
    d["entities-declared-in-markup-amp.htm"] = uppmarkt('a <b title="&co;">b</b> &amp; d', DTD.format('<!ENTITY co "Company">'))
    d["entities-undeclared.htm"] = text("a&nbsp;b &eacute; &n.-_:1; &" + "n" * 50 + "; &é; &:a; &_a;")
    d["entities-undeclared-xhtml-doctype.htm"] = text("a&nbsp;b &eacute;", '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
                                                      '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n')
    d["entities-undeclared-in-markup.htm"] = uppmarkt("a &nbsp; <b>b &eacute; c</b> AT&T d & e")
    d["entities-not-names.htm"] = text("a&1a;b&-a;c& d&;e")
    d["entity-external.htm"] = text("[&ext;]", DTD.format('<!ENTITY ext SYSTEM "file:///etc/hostname">'))
    d["entity-external-in-attribute.htm"] = sprak("s&a;v", DTD.format('<!ENTITY a SYSTEM "file:///etc/hostname">'))
    d["entity-public.htm"] = text("[&a;]", DTD.format('<!ENTITY a PUBLIC "-//x//y" "http://example.com/x.ent">'))
    d["entity-unparsed.htm"] = text("[&a;]", DTD.format('<!NOTATION n SYSTEM "n"><!ENTITY a SYSTEM "x.gif" NDATA n>'))
    d["entity-billion-laughs.htm"] = text("&l5;", DTD.format(SKRATT))
    d["entity-billion-laughs-in-attribute.htm"] = sprak("&l5;", DTD.format(SKRATT))
    d["entity-refers-to-itself.htm"] = text("[&a;]", DTD.format('<!ENTITY a "x&b;"><!ENTITY b "y&a;">'))
    d["entity-refers-to-itself-in-attribute.htm"] = sprak("&a;", DTD.format('<!ENTITY a "x&b;"><!ENTITY b "y&a;">'))
    d["entity-declared-twice.htm"] = sprak("&a;", DTD.format('<!ENTITY a "first"><!ENTITY a "second">'))
    d["entity-nested.htm"] = sprak("&a;", DTD.format('<!ENTITY b "v"><!ENTITY a "s&b;&#45;&#x53;E">'))
    d["entity-nested-deep.htm"] = sprak("&e;", DTD.format('<!ENTITY a "1"><!ENTITY b "&a;&a;"><!ENTITY c "&b;&b;">'
                                                          '<!ENTITY d "&c;&c;"><!ENTITY e "&d;&d;">'))
    d["entity-with-markup-characters.htm"] = sprak("s&a;v", DTD.format('<!ENTITY a "&#60;&#38;#38;&#34;">'))
    d["entity-with-whitespace.htm"] = sprak("&a;", DTD.format('<!ENTITY a "s&#10;v&#9;x  y">'))
    d["entity-single-quotes.htm"] = sprak("&a;&b;", DTD.format("<!ENTITY a 'it\"s'><!ENTITY   b\n\t\"sp  aced\"  >"))
    d["entity-case.htm"] = sprak("&A;&a;", DTD.format('<!ENTITY a "x">'))
    d["entity-in-cdata.htm"] = text("[<![CDATA[&a;]]>][&a;]", DTD.format('<!ENTITY a "x">'))
    d["entity-in-comment.htm"] = sprak("&a;&b;", DTD.format('<!ENTITY a "x"><!-- <!ENTITY a "no"> <!ENTITY b "no"> --><!ENTITY b "z">'))
    d["entity-holds-a-fact.htm"] = text("[&a;]", DTD.format("<!ENTITY a \"<ix:nonNumeric name='e:Inner' contextRef='c'>inner</ix:nonNumeric>\">"))
    d["entity-value-ends-doctype.htm"] = text("[&a;]", DTD.format('<!ENTITY a "x > y ]> z">'))
    d["entity-predefined-redeclared.htm"] = text("[&lt;][&amp;]", DTD.format('<!ENTITY lt "&#38;#60;"><!ENTITY amp "&#38;#38;"><!ENTITY quot "Q">'))
    d["entity-external-subset.htm"] = sprak("&a;&nbsp;", '<!DOCTYPE html SYSTEM "x.dtd" [<!ENTITY a "x">]>\n')
    d["ampersand-alone.htm"] = text("AT&T and a & b and c&")
    d["ampersand-no-semicolon.htm"] = text("a &amp b &nbsp c")
    d["ampersand-in-attribute.htm"] = sprak("s&v")
    d["ampersand-undeclared-in-attribute.htm"] = sprak("s&zz;v")
    return d


def _taggar() -> dict[str, bytes]:
    """Taggar, attribut, prefix och djupa träd."""
    d: dict[str, bytes] = {}
    d["quotes-and-spacing.htm"] = dok('''<p><ix:nonNumeric
   name = 'e:Name'
   contextRef	=	"c"  >Société "A" 'B'</ix:nonNumeric  >
<ix:nonNumeric name="e:Title" contextRef="c" title='a "q" b' >x</ix:nonNumeric></p>
''').encode()
    d["attribute-values-with-spaces.htm"] = dok('''<p><ix:nonFraction name="e:Revenue" contextRef=" c " unitRef="
eur" decimals=" 0 " scale=' 3 '>12</ix:nonFraction>
<ix:nonNumeric name=" e:Spaced " contextRef="c">x</ix:nonNumeric></p>
''').encode()
    d["prefixes.htm"] = dok('''<p><q:nonNumeric xmlns:q="http://www.xbrl.org/2013/inlineXBRL" name="e:Name" contextRef="c">Société</q:nonNumeric>
<nonFraction xmlns="http://www.xbrl.org/2013/inlineXBRL" name="e:Revenue" contextRef="c" unitRef="eur" decimals="0">12</nonFraction>
<ix:nonNumeric xmlns:e="http://example.com/other" name="e:Other" contextRef="c">o</ix:nonNumeric>
<ix:nonNumeric xmlns:ix="http://example.com/notix" name="e:Fake" contextRef="c">not a fact</ix:nonNumeric>
<div xmlns:f="http://example.com/e"><ix:nonNumeric name="f:Name2" contextRef="c">n2</ix:nonNumeric></div></p>
''').encode()
    d["unclosed-element.htm"] = text("a<br>b")
    for djup in (255, 256, 257, 1000):
        d[f"nested-{djup}.htm"] = dok("<p>" + "<span>" * djup + '<ix:nonNumeric name="e:Name" contextRef="c">deep</ix:nonNumeric>'
                                      + "</span>" * djup + "</p>\n").encode()
    d["nested-3000.htm"] = dok("<p>" + "<span>" * 3000 + '<ix:nonNumeric name="e:Name" contextRef="c">deep</ix:nonNumeric>' + "</span>" * 3000
                               + '<ix:nonNumeric name="e:Policy" contextRef="c" escape="true">' + "<i>" * 2000 + "x" + "</i>" * 2000
                               + "</ix:nonNumeric></p>\n").encode()
    return d


def _stora() -> dict[str, bytes]:
    """Långa texter, många fakta och tal med många siffror."""
    d: dict[str, bytes] = {}
    d["long-text.htm"] = dok('<p><ix:nonNumeric name="e:Name" contextRef="c">' + "Société long text. " * 150000 + "</ix:nonNumeric>\n"
                             + '<ix:nonNumeric name="e:Attr" contextRef="c" title="' + "t" * 1000000 + '">x</ix:nonNumeric>\n'
                             + '<ix:nonNumeric name="e:Policy" contextRef="c" escape="true">' + "<i>é</i> " * 100000
                             + "</ix:nonNumeric></p>\n").encode()
    d["many-facts.htm"] = dok("<p>" + "".join(f'<ix:nonNumeric name="e:N{k}" contextRef="c">v{k}</ix:nonNumeric>\n'
                                              for k in range(20000)) + "</p>\n").encode()
    d["long-name.htm"] = dok(f'<p><ix:nonNumeric name="e:{"N" * 100000}" contextRef="c" id="{"i" * 100000}">x</ix:nonNumeric></p>\n').encode()
    d["number-28-digits.htm"] = tal("|" + "9" * 28, "|0." + "9" * 27, "| 0000000000000000000000000000012.5000000000000000000000000000 ")
    for siffror in (30, 400, 3000):
        d[f"number-{siffror}-digits.htm"] = tal("|" + "9" * siffror, f' scale="-{min(siffror, 300)}"|' + "9" * siffror, "|0." + "9" * siffror)
    return d


def _sec() -> dict[str, bytes]:
    """SEC:s format, på text och på tal."""
    d: dict[str, bytes] = {}
    d["sec-formats.htm"] = dok("<p>" + tal(
        ' format="ixt-sec:numwordsen"|ten', ' format="ixt-sec:numwordsen" scale="3"|twelve hundred',
        ' format="ixt-sec:numwordsen" sign="-"|five', ' format="ixt-sec:numwordsen" scale="-2"|no',
        ' format="ixt-sec:numwordsen" scale="-2"|seven', ' format="ixt-sec:numwordsen"|eleventy', ' format="ixt-sec:numinf"|x',
        ' format="ixt-sec:numneginf"|x', ' format="ixt-sec:numnan"|x', ' format="ixt-sec:numinf" sign="-"|x',
        ' format="ixt-sec:numinf" scale="3"|x', ' format="ixt-sec:numneginf" sign="-"|x', ' format="ixt-sec:numnan" scale="2" sign="-"|',
        ' format="ixt-sec:duryear"|1.5', ' format="ixt-sec:boolballotbox"|&#9744;', ' format="ixt-sec:datequarterend"|first quarter 2020',
    ).decode().partition("<p>")[2].partition("</p>")[0] + "".join(
        f'<ix:nonNumeric name="e:T{k}" contextRef="c" format="ixt-sec:{f}">{t}</ix:nonNumeric>\n' for k, (f, t) in enumerate([
            ("numwordsen", "two million"), ("numinf", "whatever"), ("duryear", "1.5"), ("durwordsen", "two years and three months"),
            ("datequarterend", "Q1 2020"), ("countrynameen", "  Sweden\n"), ("nosuchformat", "x"), ("exchnameen", "NYSE <b>American</b>"),
            ("durmonth", "-0.5"), ("yesnoballotbox", "&#9746;"), ("stateprovnameen", "Texas&#160;"), ("durweek", "0.99999999999999999"),
            ("edgarprovcountryen", "Qu&#233;bec,&#160;Canada"), ("entityfilercategoryen", "Non&#8209;accelerated Filer"),
            ("durday", "<span>2</span>.5"), ("durhour", "-0"), ("boolballotbox", "<![CDATA[\u2611]]>")])) + "</p>\n").encode()
    return d


def _register_2008() -> dict[str, bytes]:
    """Formatregistret under adressen från 2008, i Inline XBRL 1.1 och i 1.0 som brittiska bokslutsprogram skriver det."""
    fakta = "<p>" + "".join(
        f'<ix:nonFraction name="e:N{k}" contextRef="c" unitRef="eur" decimals="0" format="ixt:{f}"{a}>{t}</ix:nonFraction>\n'
        for k, (f, a, t) in enumerate([
            ("numcommadot", "", "1,234,567.89"), ("numcommadot", ' sign="-" scale="3"', "12"), ("numdotcomma", "", "1.234,5"),
            ("numspacedot", "", "1 234.5"), ("numspacecomma", "", "1 234,5"), ("numdash", "", "-"), ("numcomma", "", "1234,5"),
            ("numcommadot", "", "1.234,5"), ("numdotdecimal", "", "1,234.5")])) + "".join(
        f'<ix:nonNumeric name="e:T{k}" contextRef="c" format="ixt:{f}">{t}</ix:nonNumeric>\n' for k, (f, t) in enumerate([
            ("datelonguk", "31 March 2026"), ("dateshortuk", "31 Mar 2026"), ("datelongus", "March 31, 2026"),
            ("dateslasheu", "31/03/2026"), ("datedoteu", "31.03.2026"), ("dateslashus", "03/31/2026"),
            ("datelonguk", "31 Marsh 2026"), ("nosuchformat", "x"), ("datelongdaymonthuk", "31 March")])) + "</p>\n"
    nytt = HUVUD.replace("http://www.xbrl.org/inlineXBRL/transformation/2020-02-12", "http://www.xbrl.org/2008/inlineXBRL/transformation")
    assert nytt != HUVUD
    gammalt = nytt.replace("http://www.xbrl.org/2013/inlineXBRL", "http://www.xbrl.org/2008/inlineXBRL")
    return {"registry-2008.htm": (DEKLARATION + nytt + fakta + "</body></html>\n").encode(),
            "registry-2008-ix10.htm": (DEKLARATION + gammalt + fakta + "</body></html>\n").encode()}


def dokument() -> dict[str, bytes]:
    """Kantfallen: dokumentets namn och innehåll. Samma varje gång."""
    return {**_kodningar(), **_runt_dokumentet(), **_cdata_och_referenser(), **_entiteter(), **_taggar(), **_stora(), **_sec(), **_register_2008()}


def kort(fakta: list[dict[str, object]]) -> dict[str, object]:
    """Dokumentets fakta som de står i facit: som de är när de är få och små, annars antal och sha256."""
    fakta = sorted(fakta, key=lambda f: json.dumps(f, ensure_ascii=False, sort_keys=True))
    hel = json.dumps(fakta, ensure_ascii=False, sort_keys=True)
    if len(fakta) <= SMATT and len(hel) < 6000:
        return {"fakta": fakta}
    return {"antal": len(fakta), "sha256": hashlib.sha256(hel.encode("utf-8", "surrogatepass")).hexdigest()}


def skriv_paket(fil: Path) -> None:
    with zipfile.ZipFile(fil, "w", zipfile.ZIP_DEFLATED) as z:
        for namn, innehall in dokument().items():
            z.writestr(zipfile.ZipInfo(namn, (2026, 1, 1, 0, 0, 0)), innehall, zipfile.ZIP_DEFLATED)


def skapa() -> int:
    """Skriver expected/edge-cases.json med Arelles svar. Körs med Python ur projektets .venv, där Arelle finns."""
    with tempfile.TemporaryDirectory() as t:
        skriv_paket(Path(t) / PAKET)
        spec = importlib.util.spec_from_file_location("facit_skript", ROT / "scripts" / "reference.py")
        assert spec is not None and spec.loader is not None
        modul = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modul)
        modul.las_fil(Path(t) / PAKET, Path(t))
        last = json.loads((Path(t) / PAKET.replace(".zip", ".json")).read_text(encoding="utf-8"))
    lasta = {d["dokument"]: kort(d["fakta"]) for d in last["dokument"]}
    ut = {"vad": "Arelles fakta (med SEC:s tillägg) för kantfallen i scripts/test_edge_cases.py. Skrivs med --create; ändra inte för hand.",
          "dokument": {namn: lasta.get(namn, {"arelle_laste_inte": True}) for namn in dokument()}}
    FACIT.write_text(json.dumps(ut, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{FACIT.name}: {len(lasta)} av {len(ut['dokument'])} dokument läste Arelle")
    return 0


def lasarens_svar(form: str) -> tuple[dict[str, dict[str, object]], dict[str, str]]:
    """Läsarens fakta per dokument i facits form, och felkoden för de dokument den nekade."""
    with tempfile.TemporaryDirectory() as t:
        mapp = Path(t)
        skriv_paket(mapp / PAKET)
        ut, fel = mapp / f"ut.{form}", mapp / "fel.csv"
        svar = subprocess.run([str(LASARE), "extract", "-q", "-f", form, "-o", str(ut), "-e", str(fel), str(mapp / PAKET)],
                              capture_output=True, text=True, timeout=300)
        if svar.returncode not in (0, 1):
            raise SystemExit(f"läsaren gav slutkod {svar.returncode} på kantfallen: {svar.stderr[:300]}")
        records.till_json(ut, mapp / "json", [PAKET], form)
        last = json.loads((mapp / "json" / PAKET.replace(".zip", ".json")).read_text(encoding="utf-8"))
        nekade = {r.split(",")[1]: r.split(",")[2] for r in fel.read_text(encoding="utf-8").splitlines()[1:]}
    return {d["dokument"]: kort(d["fakta"]) for d in last["dokument"]}, nekade


def las_avvikelser() -> dict[str, tuple[str, str]]:
    """Raderna i expected/edge-case-deviations.txt: dokument, sha256 för läsarens svar (de första tolv tecknen) och skälet."""
    ut = {}
    for nr, rad in enumerate(AVVIKELSER.read_text(encoding="utf-8").splitlines(), 1):
        if rad.strip() and not rad.startswith("#"):
            delar = rad.split("\t")
            if len(delar) != 3 or not delar[2].strip():
                raise SystemExit(f"{AVVIKELSER.name} rad {nr}: tre fält med tabbsteg emellan väntas, det sista är skälet")
            ut[delar[0]] = (delar[1], delar[2])
    return ut


def marke(svar: dict[str, object] | None, kod: str) -> str:
    """Tolv tecken som står för läsarens svar på ett dokument: dess fakta, eller felkoden när den nekade det."""
    return hashlib.sha256(json.dumps([svar, kod], ensure_ascii=False, sort_keys=True).encode("utf-8", "surrogatepass")).hexdigest()[:12]


def bedom(facit: dict[str, dict[str, object]], fick: dict[str, dict[str, object]], nekade: dict[str, str],
          avvikelser: dict[str, tuple[str, str]]) -> tuple[list[str], set[str]]:
    """Dokumenten där läsaren svarar fel, och vilka avvikelser som användes."""
    fel = []
    anvanda: set[str] = set()
    for namn, ratt in facit.items():
        svar = fick.get(namn)
        vantat = None if ratt.get("arelle_laste_inte") or ratt == {"fakta": []} else ratt
        lika = (svar or None) == vantat or (svar == {"fakta": []} and vantat is None)
        if namn in avvikelser:
            fick_marke = marke(svar, nekade.get(namn, ""))
            if lika:
                continue
            anvanda.add(namn)
            if fick_marke != avvikelser[namn][0]:
                fel.append(f"{namn}: avvikelsen har ändrats, läsarens svar har nu märket {fick_marke} ({nekade.get(namn) or svar})"[:400])
        elif not lika:
            fel.append(f"{namn}: läsaren gav {nekade.get(namn) or svar}, Arelle {vantat or 'inga fakta'}"[:600])
    return fel, anvanda


def prova(visa: int = 20) -> dict[str, object]:
    """Kör provet och ger talen, med nyckeln passed som säger om allt gick igenom."""
    facit = json.loads(FACIT.read_text(encoding="utf-8"))["dokument"]
    if list(facit) != sorted(dokument()):
        print(f"{FACIT.name} har inte de dokument skriptet skriver: kör .venv/bin/python scripts/test_edge_cases.py --create")
        return {"passed": False}
    avvikelser = las_avvikelser()
    fel: list[str] = []
    anvanda: set[str] = set()
    for form in records.FORMAT:
        fick, nekade = lasarens_svar(form)
        nya, anv = bedom(facit, fick, nekade, avvikelser)
        fel += [f"{form}: {rad}" for rad in nya]
        anvanda |= anv
    for rad in fel[:visa]:
        print("  " + rad)
    onodiga = [namn for namn in avvikelser if namn not in anvanda]
    for namn in onodiga:
        print(f"  {AVVIKELSER.name}: raden för {namn} behövs inte: ta bort den")
    sjalv = 0
    fick, nekade = lasarens_svar("json")
    grund = len(bedom(facit, fick, nekade, avvikelser)[0])
    for namn in ("base.htm", "many-facts.htm"):
        andrat = dict(facit)
        andrat[namn] = {"antal": 1, "sha256": "0"}
        if len(bedom(andrat, fick, nekade, avvikelser)[0]) != grund + 1:
            print(f"  provet upptäckte inte att facit ändrats för {namn}")
            sjalv += 1
    lasta = sum(not d.get("arelle_laste_inte") for d in facit.values())
    felaktiga = len({r.split(": ")[1] for r in fel})
    print(f"kantfallen: {len(facit) - felaktiga} av {len(facit)} dokument rätt i csv, ndjson och json "
          f"({len(facit) - len(anvanda)} som Arelle, som läste {lasta}; {len(anvanda)} av {len(avvikelser)} avvikelser med skäl)")
    return {"passed": not (fel or onodiga or sjalv), "documents": len(facit), "correct": len(facit) - felaktiga,
            "as_arelle": len(facit) - len(anvanda) - felaktiga, "read_by_arelle": lasta, "deviations_with_reason": len(anvanda)}


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--create", action="store_true", help="skriv expected/edge-cases.json på nytt med Arelles svar")
    ap.add_argument("--write", type=Path, help="spara paketet med dokumenten i den här filen")
    ap.add_argument("--show", type=int, default=20, help="hur många dokument som inte stämmer som skrivs ut")
    a = ap.parse_args()
    if a.write:
        skriv_paket(a.write)
        return 0
    if a.create:
        return skapa()
    return 0 if prova(a.show)["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
