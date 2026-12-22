<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brill-dark.svg">
  <img src="assets/brill.svg" alt="brill" height="56">
</picture>

Lightning-fast processing of financial documents.

[Website](https://siffralabs.se/brill/) · [Docs](https://siffralabs.se/brill/docs/) ·
[Download](https://github.com/SiffraLabs/brill/releases/latest)

Reads every fact out of Inline XBRL (iXBRL) reports: annual reports filed in Sweden and the UK, ESEF filings from
the EU, SEC filings from EDGAR. One static binary of about 1 MB, no dependencies, no taxonomy needed.

    $ brill extract -f ndjson -o facts.ndjson -r report.json filings/
    brill: 544689 sources, 643833 documents, 89053167 facts

That run is Siffra Labs' archive of Swedish digital annual reports, 544,689 report packages (39 GB of zip), read in
45 seconds on one desktop machine. [Arelle](https://arelle.org), the reference implementation, needs about 10 hours
of CPU time for the same archive, told to skip the taxonomy so that it does the same job. On every report where the
two have been compared, brill returns exactly the facts Arelle returns.

One day of UK accounts from Companies House, 15,301 reports, takes brill half a second.
[Crossfoot](https://crossfoot.dev) takes 28 seconds for the same file and uses 10 GB of memory where brill uses
0.3 GB. The two return the same facts for every one of the 15,301 reports.

## Benchmark

Two measurements, kept apart: one day of UK accounts read by brill, Crossfoot and Arelle, and the Swedish archive
read by brill and Arelle.

### One day of UK accounts: brill, Crossfoot and Arelle

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/bench-day-dark.svg">
  <img src="assets/bench-day-light.svg" alt="Time to read one day of UK accounts, 15,301 reports: brill on 24 threads 0.5 seconds, brill on one thread 4.2 seconds, Crossfoot 0.3.2 on one thread 28 seconds" width="660">
</picture>

All three do the same job here: read every fact out of the report. None of them loads the taxonomy.

[Crossfoot](https://crossfoot.dev) and [Arelle](https://arelle.org) can also load the taxonomy and validate a report
against it. brill cannot, and that work is not part of these numbers.

The whole day file, `Accounts_Bulk_Data-2026-12-12.zip` from Companies House: 15,301 reports, 1,055,952 facts,
127.5 MB. Each program reads it straight from the zip and writes the facts to a file.

| Reader | Threads | Time | Peak&nbsp;memory | CPU&nbsp;time |
|---|---|---|---|---|
| brill&nbsp;0.3.0 | 24 | 0.48&nbsp;s | 303&nbsp;MB | 6.8&nbsp;s |
| brill&nbsp;0.3.0 | 8 | 0.72&nbsp;s | 201&nbsp;MB | 4.7&nbsp;s |
| brill&nbsp;0.3.0 | 1 | 4.24&nbsp;s | 141&nbsp;MB | 4.2&nbsp;s |
| Crossfoot&nbsp;0.3.2 | 1 | 28.4&nbsp;s | 10.1&nbsp;GB | 28.4&nbsp;s |

That is 31,900 reports a second for brill on 24 threads, 3,610 on one thread, and 538 for Crossfoot.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/bench-memory-dark.svg">
  <img src="assets/bench-memory-light.svg" alt="Peak memory reading one day of UK accounts, 15,301 reports: brill on 24 threads 303 MB, brill on one thread 141 MB, Crossfoot 0.3.2 on one thread 10.1 GB" width="660">
</picture>

Crossfoot works on one thread, so there are two comparisons. As each program runs out of the box, brill is 59 times
faster. One thread against one thread, brill is 6.7 times faster.

brill's peak memory is 303 MB on 24 threads and 141 MB on one; Crossfoot's is 10.1 GB.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/bench-report-dark.svg">
  <img src="assets/bench-report-light.svg" alt="Time per report on one thread, 150 reports from the same day: brill 0.29 ms, Crossfoot 0.3.2 0.85 ms, Arelle 2.49 56 ms" width="660">
</picture>

Arelle would need about 14 minutes for the whole day, so all three were measured on a random sample of 150 reports
from it, one process and one thread each:

| Reader | Per&nbsp;report | Peak&nbsp;memory | Time |
|---|---|---|---|
| brill&nbsp;0.3.0 | 0.29&nbsp;ms | 24&nbsp;MB | 0.04&nbsp;s |
| Crossfoot&nbsp;0.3.2 | 0.85&nbsp;ms | 152&nbsp;MB | 0.13&nbsp;s |
| Arelle&nbsp;2.49.0 | 56&nbsp;ms | 117&nbsp;MB | 8.3&nbsp;s |

The commands, with Arelle run through its Python API with `skipDTS` set, which is `--skipDTS` on its command line:

    brill extract -q -j 1 -o out.csv sample.zip
    crossfoot --offline facts sample.zip

What the numbers are, and are not:

- **No taxonomy, for any of them.** The programs ran in a sandbox without network. Crossfoot ran with `--offline`
  and no taxonomy cache, Arelle with `skipDTS`; Arelle opened one file per report. brill never reads a taxonomy.
- **The same facts.** brill and Crossfoot agree on all 15,301 reports, 1,055,952 facts, comparing name, entity,
  period, dimensions, unit, decimals, nil and value. brill and Arelle agree on all 150 reports of the sample,
  9,628 facts.
- **Why Crossfoot takes longer per report on the whole day than on the sample** (1.86 ms against 0.85 ms). It keeps
  about 0.7 MB per report in memory until it is done. Its own work stays at 0.8 ms per report, but from a few
  gigabytes on, more than half of its time is the system handling memory: 15.5 of 27.6 seconds on the whole day
  and 0.04 of 0.15 seconds on 150 reports, in a separate run.
- **Time** is the wall-clock time of the whole process, start to exit. Each figure is the median of 15 runs for
  brill and of 5 for Crossfoot and Arelle. Best and worst on the whole day: brill on 24 threads 0.34 to 0.65 s,
  Crossfoot 25.8 to 31.0 s. Memory is the peak resident memory of the process.
- **The machine**: AMD Ryzen 9 9950X with 24 threads available, 39 GB of memory, Linux under WSL2, measured on
  22 December 2026. The load was 0.6 before the run and 1.9 after.
- brill's output is byte for byte the same on 1, 8 and 24 threads, and the same from the zip as from the unpacked
  reports.
- Started once per report, brill takes 0.5 ms and Crossfoot 4.2 ms (median over 30 reports).

**Licences.** brill is free under [Apache 2.0](LICENSE) and may be built into closed-source products at no cost. Arelle
is Apache 2.0 as well.

Crossfoot is free under AGPL-3.0, and its maker sells a Pro edition and a commercial licence
"for embedding Crossfoot or running it as a service without AGPL obligations"
([pricing](https://crossfoot.dev/pricing/), read on 22 December 2026).

**Run it yourself.** The script fetches the day file from Companies House, Crossfoot's release binary from GitHub
(checksum verified) and Arelle from PyPI, runs everything in a [bubblewrap](https://github.com/containers/bubblewrap)
sandbox without network.

It compares the facts report by report and writes the result as text and JSON to `data/benchmark/`.

It needs Linux, Python 3.10 or later with `venv`, `bwrap`, 2 GB of disk and 11 GB of free memory
for Crossfoot.

    git clone https://github.com/SiffraLabs/brill
    cd brill
    curl -LO https://github.com/SiffraLabs/brill/releases/latest/download/brill-x86_64-linux.tar.gz
    tar xzf brill-x86_64-linux.tar.gz
    python3 scripts/benchmark.py --brill brill-x86_64-linux/brill --wait 30

`--wait 30` waits up to 30 minutes for the machine to become quiet. Companies House keeps each day file for a
limited time; when 12 December 2026 is gone, pick a later one with `--day`.

`python3 scripts/benchmark.py --help` lists the rest, including the second level, where Crossfoot and Arelle load the taxonomy.

### The Swedish archive: brill and Arelle

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/bench-cut-dark.svg">
  <img src="assets/bench-cut-light.svg" alt="Time to read 544,689 annual reports: brill on 24 threads 45 seconds, brill on one thread 11.3 minutes, Arelle 2.49 on one thread about 10 hours" width="660">
</picture>

544,689 report packages, 643,833 documents, 89,053,167 facts. AMD Ryzen 9 9950X with 24 threads available (WSL2),
records written as CSV to `/dev/null`.

| Reader | Threads | Time | Packages per second | Peak memory |
|---|---|---|---|---|
| Arelle 2.49.0, `--skipDTS` | 1 | about 10 hours | 15 | not measured |
| brill | 1 | 11.3 minutes | 801 | 180 MB |
| brill | 6 | 2.2 minutes | 4,084 | 545 MB |
| brill | 12 | 60 seconds | 9,145 | 786 MB |
| brill | 24 | 45 seconds | 12,036 | 1.2 GB |

What the numbers are, and are not:

- Both programs do the same job here: read every fact out of the report, without the taxonomy. Arelle ran through
  its Python API with `skipDTS` set (`--skipDTS` on the command line), offline, in one process.
- The Arelle time is extrapolated. A random sample of 300 packages (358 documents) took Arelle 19.6 seconds, 55 ms
  per document, and that was multiplied by 544,689 / 300.
- Skipping the taxonomy did not change Arelle's facts: 357 of the 358 documents gave exactly the same facts with
  it loaded, and the last differs only in whitespace.
- brill never reads a taxonomy. If you need a report validated against one, you need Arelle, which then takes
  longer: 1.4 seconds per report in an earlier measurement.
- The machine was doing other work during the measurements. A second brill run on 24 threads took 54 seconds.
- These runs were made with brill 0.2.0 on 21 December 2026. brill 0.3.0 read the archive as it stood a day
  later, 548,626 packages, in 42 seconds on 24 threads.
- Output is byte for byte the same on 1 and on 8 threads, in all three formats, and the quality report is the same
  on 1, 6, 12 and 24.

Per report, brill takes 0.78 ms on one thread (a separate sample of 1,000 packages, read from zip). Memory for one
report, median over 50 documents of median size (121–152 kB): 1.9 MB for brill, 73 MB for Arelle.

## Install

One static binary for Linux on x86-64; nothing else to install.

    curl -LO https://github.com/SiffraLabs/brill/releases/latest/download/brill-x86_64-linux.tar.gz
    curl -LO https://github.com/SiffraLabs/brill/releases/latest/download/SHA256SUMS
    sha256sum -c --ignore-missing SHA256SUMS
    tar xzf brill-x86_64-linux.tar.gz
    brill-x86_64-linux/brill --version

## Usage

    brill extract [options] <source>...
    brill set <out.json> <name> <document>...
    brill --help | --version

`extract` reads every source and writes one record per fact. A source is a report package (`.zip`), a document
(`.xhtml`, `.html`, `.htm`), a directory of those, or a text file with one path per line. Packages are read straight
from the zip, in memory; nothing is unpacked to disk.

| Option | Meaning |
|---|---|
| `-f`, `--format csv\|ndjson\|json` | output format (default `csv`) |
| `-o`, `--output <file>` | where the facts go (default standard output) |
| `-e`, `--errors <file>` | one CSV row per file that could not be read |
| `-r`, `--report <file>` | quality report for the run, as JSON |
| `-j`, `--jobs <n>` | worker threads (default: every available core) |
| `-q`, `--quiet` | no summary on standard error |

Exit status is 0 when everything was read, 1 when some file or rule failed, 2 for a wrong command line or an output
file that cannot be written.

A file that cannot be read never stops the run: it becomes a row in the error file and the next file is read.

`set` reads the documents as one Inline XBRL 1.1 document set, checks the rules of the specification and writes the
facts, footnotes and relationships per target, or the errors.

### Records

One record per fact, with the same 22 fields in CSV (RFC 4180), NDJSON and JSON.

| Field | Content |
|---|---|
| `package`, `document` | the source without its extension, and the document inside it |
| `target` | the target document, when the report has more than one |
| `seq` | the fact's number in the document, from 1 |
| `entity_scheme`, `entity_id` | the reporting entity as written in the report |
| `period_type`, `period_start`, `period_end` | `duration`, `instant` or `forever`, and the dates as written; an instant is in `period_end` |
| `concept` | the fact's name as `{namespace}localname` |
| `tuple` | the tuple the fact sits in: `[["{namespace}name",2]]` is the second tuple of that name |
| `dimensions` | `{"{namespace}axis":"{namespace}member"}`; the value of a typed dimension starts with `typed:` |
| `type`, `nil` | `numeric`, `text` or `tuple`; `nil` is `true` for an explicitly empty fact |
| `unit` | the measures, with ` / ` before the denominator: `{http://www.xbrl.org/2003/iso4217}SEK` |
| `decimals`, `precision` | the accuracy as written (`-3` is whole thousands, `INF` is exact) |
| `value` | the number after format, scale and sign, with a decimal point: `-1234500`. A string in JSON too, so no digits are lost |
| `text`, `lang` | the text of a non-numeric fact (markup when the fact has `escape`), and its language |
| `duplicate` | empty, `equal`, `rounded` or `conflicting`, see below |
| `error` | empty, or why the value could not be read: `FormatUndefined`, `InvalidDataType` or `Unsupported` |

### Duplicates

Reports state the same fact more than once, typically in a multi-year summary in thousands next to the income
statement in units. brill marks every such record instead of picking a winner:

- `equal`: the values are the same.
- `rounded`: the values differ, but each number lies within the accuracy the others declare. This is Arelle's rule
  for consistent duplicates (`areWithinRoundingError`).
- `conflicting`: everything else. Numbers whose intervals do not meet, texts that differ, a nil fact next to one
  with a value.

In the Swedish archive, 1,059,617 facts are `rounded` and 289,526 are `conflicting`, the latter spread over 147,486
documents.

### Quality report

Every run can write a report (`-r`): what was read, which files failed and why, which values could not be read, and
the duplicate counts. It contains no timestamps and no paths, so the same sources give the same report.

    {
      "tool": "brill 0.3.0",
      "sources": {"read": 544689, "with_errors": 0, "documents": 643833},
      "facts": {"total": 89053167, "numeric": 65219803, "text": 21714461, "tuples": 2118903, "nil": 0},
      "errors": {"total": 0, "by_code": {}, "first": []},
      "values_not_read": {"total": 0, "FormatUndefined": 0, "InvalidDataType": 0, "Unsupported": 0},
      "duplicates": {
        "equal": {"facts": 6900029, "rows": 14786480, "documents": 544402},
        "rounded": {"facts": 1059617, "rows": 2124724, "documents": 300329},
        "conflicting": {"facts": 289526, "rows": 686295, "documents": 147486, "numeric_facts": 253850, "text_facts": 35676}
      }
    }

## Correctness

Four checks. None of them is the program's own opinion.

**Against Arelle.** The same reports are read by Arelle 2.49.0 with its taxonomies (and SEC's EDGAR plugin for the
international sample) and by brill without any.

A report passes only when no fact is missing and none is extra, comparing name, entity, period, unit, dimensions,
tuple, accuracy, language and value.

| Sample | Packages | Facts | Equal to Arelle |
|---|---|---|---|
| Swedish annual reports, seen during development | 300 | 48,513 | 300 of 300 |
| Swedish annual reports, drawn after development | 1,000 | 161,477 | 1,000 of 1,000 |
| Swedish annual reports, never seen | 20,000 | 3,261,679 | 20,000 of 20,000 |
| ESEF filings from filings.xbrl.org, 27 countries, financial years 2018 to 2026 | 108 | 48,518 | 108 of 108 |
| SEC 10-K from EDGAR, 2019 to 2026 | 39 | 73,654 | 39 of 39 |
| SEC 10-Q from EDGAR, 2019 to 2026 | 38 | 44,389 | 38 of 38 |
| SEC 8-K from EDGAR, 2019 to 2026 | 38 | 911 | 38 of 38 |
| SEC 40-F, S-1 and DEF 14A from EDGAR, December 2026 | 15 | 40,102 | 15 of 15 |
| UK annual accounts from Companies House, filed 12 December 2026 | 1,250 | 86,254 | 1,250 of 1,250 |

The UK sample is 1,000 accounts drawn at random from the 15,301 in that day's file, and 250 more from the 762
written in Inline XBRL 1.0 with the transformation registry under its 2008 address.

brill reads that address (`http://www.xbrl.org/2008/inlineXBRL/transformation`) as the 2010 registry, as Arelle
does. All 15,301 accounts are read with no value left unread.

The international reports were written by many programs: Workiva, DFIN, Toppan Merrill, ParsePort, IRIS CARBON,
converters built on pdf2htmlEX and others.

The first run against a new sample usually did not pass: 186 of 300 on the first Swedish sample, 0 of 2 on the
first ESEF filings, 23 of 30 on the first SEC filings.

Each difference was traced to Arelle's source and fixed in the reader, never in the comparison. The differences
that remain are deliberate and listed under Limits.

**Against the specification.** `brill set` passes all 419 cases of XBRL International's conformance suite for
Inline XBRL 1.1 (`inlineXBRL-1.1-conformanceSuite-2020-04-08`).

In the 237 valid cases, facts, footnotes and relationships must equal the expected target document. In the 182
invalid cases, the reader must give exactly the expected error code and no other.

This is the suite XBRL International's software certification is built on. The certification itself costs money
and has not been applied for.

**Against the transformation registries.** All five registries are implemented, 270 formats. The 2010 registry is
covered by the conformance suite.

The four later ones (246 formats) are tested on 7,016 generated texts against two judges: the registry's own
pattern decides whether a text belongs to the format, and Arelle's implementation says what value it gives.

7,016 of 7,016 are right. The places where brill follows the registry and Arelle does not are listed with reasons
in `expected/format-deviations.txt`.

SEC's own transformations (`ixt-sec`, 18 formats) have no specification with patterns. The reference is SEC's
EDGAR plugin for Arelle; the patterns, code lists and number words are read from its source at a pinned commit.

4,783 generated texts give what the plugin gives, and all 787 of SEC's own test cases pass.

**Unusual documents.** 104 small documents state the same facts in unusual ways: UTF-16 with and without a byte
order mark, ISO-8859-15, a DOCTYPE with its own entities, unknown entities, stray `&`, characters XML does not
allow, the 2008 registry address.

88 give the facts Arelle gives. On the other 16 brill answers differently on purpose, each listed with its reason
in `expected/edge-case-deviations.txt`.

**Broken and hostile input.** 3,000 damaged documents, 3,000 damaged edge cases and 2,000 damaged zip packages
(truncated, flipped bytes, huge scales, broken tags): none crashes or hangs the reader.

A second test has files built on purpose: 74 documents, 71 packages, 6,084 packages cut or altered around
the end record, and 41 broken command lines. Each runs under a 6 GB memory cap and a time limit.

A zip that unpacks the same 50 MB three thousand times, a context with 50,000 dimensions, an entity that grows
tenfold in nine steps: each ends in an error (`BadZip`, `TooLarge`, `BadXml`), never in a hang.

The limits sit far above real reports; none of the 2,788 reports in the samples reaches one.

## Limits

- **No taxonomy.** brill does not read or validate against the taxonomy, and does not know a concept's data type.
  It writes each value as the report's format gives it.
- **Inline XBRL 1.0** (the 2008 namespace) is read by `extract` and refused by `set`.
- **The 2024 transformation registry** (registry 6) is a draft and is not included.
- **Zip64, encrypted packages and compression other than deflate** give the error `Unsupported`.
- **Encodings** other than UTF-8, UTF-16 and ISO-8859-15 give `NotUtf8`. brill does not guess.
- **Size limits.** The documents of one package may be 4 GB together, and one document's facts 64 MB or sixteen
  times the document. Beyond that the answer is `BadZip` or `TooLarge`.
- **Linux on x86-64** is the only target.

Where brill differs from Arelle on purpose; none of it occurs in the samples, and the full list with reasons is in
`expected/edge-case-deviations.txt`:

- Arelle parses unformatted numbers with Python's `Decimal`, which accepts `1e3`, `1_000` and `INF`. They are not
  `xs:decimal`, and brill gives `InvalidDataType`.
- Arelle rounds a number with more than 28 digits to 28, or loses it. brill gives the number as written.
- Arelle tries to repair a document that is not well-formed XML. brill gives `BadXml` for that document.
- A fraction (`ix:fraction`) without a loaded taxonomy becomes `NaN` in Arelle.

## Build
brill is built from source with the scripts in `scripts/`. [BUILDING.md](BUILDING.md) says what the build needs,
what it proves about the program, and how to rerun every check and write the certificate again.

## Siffra Labs

brill is built by [Siffra Labs](https://siffralabs.se) in Sweden. Siffra Labs works with Swedish company data, and
the archive in the benchmark is its collection of digital annual reports filed with Bolagsverket, the Swedish
Companies Registration Office.

brill started as the question of whether a format this old could be read a thousand times faster without giving up
a single fact.

Most of the code was written by an AI coding agent under the direction of Siffra Labs. Trust in brill should
therefore not rest on who wrote it.

It rests on what can be rerun: the comparison with Arelle report by report, the conformance suite, and the
certificate that ties the results to this exact source.

If you use brill, tell us at hej@siffralabs.se. We would be glad to show what you built with it. Need the facts
checked against the taxonomy, or with their official labels? Get in touch at the same address.

The conformance suite, the registry specifications and the schema are © XBRL International
(https://www.xbrl.org/legal). They are downloaded from xbrl.org by the scripts and are not part of this repository.

## License

brill is released under the [Apache License 2.0](LICENSE). Copyright 2026 Siffra Labs.
