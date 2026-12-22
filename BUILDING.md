# Building brill

brill is written in [Rattle](https://github.com/anthropics/rattle), in its Rust dialect, and is built with Rattle's
compiler. This file is for those who want to build it themselves, see what the build proves, or rerun every check.
To just use brill, download the binary: see the [README](README.md#install).

## Build


    scripts/build.sh          # builds data/build/brill with proofs
    scripts/check.sh          # every test in one command, green or red
    scripts/release.sh        # the release archive and SHA256SUMS, in dist/

`scripts/` holds the build and the tests, `expected/` the expected answers they are checked against, and `data/`
(outside git) everything that is downloaded or built. `scripts/build.sh --help` lists what the build needs. The
program, its messages, its output, the file names and the options are in English. The comments in the source and
the messages of the test scripts are in Swedish, the language they were written in.

You need Python 3.10 or later with `defusedxml` and `lxml`, and Rattle built in `~/.local/share/rattle` (or `RATTLE`
set to its directory). The first build checks Rattle's logic and the standard library's proofs, which takes about
three minutes and 7 GB of disk; after that a build takes about ten seconds.

## What is proved


The source is 8,730 lines in four files, with no `unsafe`. No build step runs in unproved mode: the compiler writes a binary only when every function in the
program, and everything it reaches in the standard library, has a proof the checker accepts. The zip reader
(inflate and CRC-32) and the XML parser are part of the program and are covered the same way.

| Level | What the build has proved | Functions |
|---|---|---|
| `ensures` | The result follows a written rule (`specs/Lib.antt` or the line under the function head), and the function is `#[total]` | 5 |
| `#[total]` without `ensures` | Never aborts, always finishes, does no IO | 19 |
| `#[never_panics]` | Never aborts | 0 |
| No contract | Memory safe, but may abort or never finish | 198 |

What that gives, for any input:

- **No undefined behaviour.** The reader cannot read or write outside its memory, use memory after it is freed, or
  free it twice, however broken or hostile the file is.
- **The numeric core never aborts and always finishes** (24 functions in `src/kernel.rt`): format to number, scale,
  sign, accuracy, and the rule for duplicates.
- **Scaling follows a written rule.** For a number and a scale s, the decimal point moves exactly s places, and
  zeros are added only where digits are missing, exactly as many as are missing. The rules are 32 lines in
  `specs/Lib.antt`.
- **The sign follows a written rule.** Negative when exactly one of the report's two signs is set, never on zero.

What it does not give:

- **That the answer is right.** Outside the numeric core there are no contracts. That periods, texts and
  dimensions come out right is shown by the comparison with Arelle, not by a proof.
- **That digits are copied correctly.** The scaling rule says where the decimal point lands and how many zeros are
  added, not that the digits in between are the report's digits in order.
- **That the reader never stops.** Outside the core the program may abort on an index out of range or run out of
  memory. That it does not in practice is shown by the damaged-file and hostile-file tests, which are tests, not proofs.
- **Anything about time, memory use or side channels.**
- **That the trusted base is right.** The proofs rest on Rattle's checker, on the translation from source to its
  intermediate form (not proved), on the standard library's contracts, on the model of x86 and Linux, and on the
  `rattle` program itself. Rattle is a research preview. Two shell scripts here stand in for Rattle's Bazel rules
  and choose which files each step sees.

The proofs are tested too. `scripts/test_proofs.py` builds five copies of the reader with one change each (a write
ten places past the end of a list, the decimal point one step off, the scale in the wrong direction, a minus sign on
zero, an index without a bounds check) and passes only when the build refuses every one and names the changed
function.

## Reproduce


    python3 scripts/certificate.py            # run everything and write certificate.json
    python3 scripts/certificate.py --check    # does the certificate match the source as it stands?

The first command downloads the conformance suite, the four registry specifications and the Inline XBRL 1.1 schema
from xbrl.org and SEC's EDGAR plugin from GitHub, and checks them against pinned SHA-256 sums. It checks the tables
in the source against them, builds the reader with proofs, runs the conformance suite, the format tests, the SEC
format tests and the edge cases, and writes `certificate.json`: the counts per area and the SHA-256 of the suite,
the registries, the schema, the source, the rules and proofs, the expected-answer tables, the scripts and the
compiler. The file has no timestamps and no paths, so two runs of the same source give the same file. The one in
this repository is from our build. Exit status is 0 only when everything passes.

`--check` runs no tests. It recomputes the sums of the source, the proofs, the answer tables and the scripts and
compares them with the certificate. `scripts/check.sh` runs it, so a change to the reader does not pass until the
certificate has been written again.

Arelle is not needed: its answers are stored in `expected/format-tests.txt`, `expected/sec-format-tests.txt` and `expected/edge-cases.json`.

Expect the counts and every hash except the compiler's to match ours; that one is the hash of your own build of
Rattle. The built binary is not in the certificate, because it embeds the path of its source file for error
messages and its hash therefore depends on the directory. `scripts/release.sh` builds from a fixed path
(`/tmp/brill-build`) for that reason, and writes the archive and `SHA256SUMS` that are published as a release.

The comparison with Arelle on Swedish reports cannot be rerun from this repository alone, because the reports are
not in it. The international sample can: `python3 scripts/international.py --fetch` downloads the packages (1.2 GB) and
checks them against the sums in `expected/international-sources.txt`. The SEC part needs `--sender` with your name
and e-mail address, which SEC requires of programs that download from EDGAR. The UK sample can be rerun for as long
as Companies House publishes the daily file: `python3 scripts/uk.py --fetch` downloads it (128 MB), checks its
SHA-256 and unpacks the 1,250 accounts named in `expected/uk-sources.txt`. The accounts themselves are not in this
repository, because they name directors and accountants.
