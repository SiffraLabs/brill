#!/bin/bash
set -uo pipefail
if [ "${1:-}" = "--help" ]; then
  cat <<'HELP'
Every check in one command. The last line is "kontroll: GRÖN" (green) or "kontroll: RÖD" (red).

  scripts/check.sh

Green only when the build gets its verdict, no function has lost its proof level
(expected/levels.txt), the build refuses the deliberately wrong variants, brill returns exactly
Arelle's facts on every sample (as JSON from the packages and as records), no malformed or hostile
file crashes it, the tables in the source are the ones the registries and the schema give, the
formats give the right values, the Inline XBRL 1.1 conformance suite passes, and certificate.json
is the one written for the source as it stands.

The samples and Arelle's answers are outside git, in data/. A sample that is missing is reported
as a failure, with the command that fetches it.
HELP
  exit 0
fi
cd "$(dirname "$0")/.."
fel=0
steg() { local namn=$1; shift; if "$@" > data/check.log 2>&1; then echo "ok   $namn: $(tail -1 data/check.log)"; else echo "FEL  $namn: $(tail -3 data/check.log | tr '\n' ' ')"; fel=1; fi; }
mkdir -p data
# Tabellerna i src/main.rt ska vara de som registrens specifikationer och schemat ger (hämtas första gången).
steg "formatregistrens tabell" python3 scripts/format_registry.py --fetch
steg "SEC-formatens tabell" python3 scripts/sec_formats.py --fetch
steg "XHTML-schemats tabell" python3 scripts/xhtml_schema.py --fetch
steg "bygget" scripts/build.sh
# Bevisen: ingen funktion har tappat nivå, och bygget nekar en läsare som är farlig eller räknar fel.
steg "nivåerna" python3 scripts/levels.py
steg "bevisen biter" python3 scripts/test_proofs.py
steg "jämförelsens prov" python3 scripts/test_compare.py
steg "läsaren på sample" python3 scripts/run.py
steg "mot facit, sample" python3 scripts/compare.py data/output
steg "posternas prov" python3 scripts/test_records.py
steg "CSV på sample" python3 scripts/records.py
steg "CSV mot facit, sample" python3 scripts/compare.py data/output-records-sample
steg "NDJSON på sample" python3 scripts/records.py --format ndjson
steg "NDJSON mot facit, sample" python3 scripts/compare.py data/output-records-sample
if [ -f expected/sample2.txt ] && [ -d data/reference-sample2 ]; then
  steg "läsaren på sample2" python3 scripts/run.py --sample sample2
  steg "mot facit, sample2" python3 scripts/compare.py data/output-sample2 --sample sample2
  steg "CSV på sample2" python3 scripts/records.py --sample sample2
  steg "CSV mot facit, sample2" python3 scripts/compare.py data/output-records-sample2 --sample sample2
  steg "NDJSON på sample2" python3 scripts/records.py --sample sample2 --format ndjson
  steg "NDJSON mot facit, sample2" python3 scripts/compare.py data/output-records-sample2 --sample sample2
else
  echo "FEL  sample2 saknar facit: kör scripts/reference.py --sample sample2"; fel=1
fi
if [ -f expected/international.txt ] && [ -d data/international ] && [ -d data/reference-international ]; then
  steg "facit för international" python3 scripts/checksums.py international
  steg "läsaren på international" python3 scripts/run.py --sample international
  steg "mot facit, international" python3 scripts/compare.py data/output-international --sample international
  steg "CSV på international" python3 scripts/records.py --sample international
  steg "CSV mot facit, international" python3 scripts/compare.py data/output-records-international --sample international
  steg "NDJSON på international" python3 scripts/records.py --sample international --format ndjson
  steg "NDJSON mot facit, international" python3 scripts/compare.py data/output-records-international --sample international
else
  echo "FEL  international saknar paket eller facit: kör scripts/international.py --fetch och scripts/reference.py --sample international"; fel=1
fi
if [ -f expected/uk.txt ] && [ -d data/uk ] && [ -d data/reference-uk ]; then
  steg "facit för uk" python3 scripts/checksums.py uk
  steg "läsaren på uk" python3 scripts/run.py --sample uk
  steg "mot facit, uk" python3 scripts/compare.py data/output-uk --sample uk
  steg "CSV på uk" python3 scripts/records.py --sample uk
  steg "CSV mot facit, uk" python3 scripts/compare.py data/output-records-uk --sample uk
  steg "NDJSON på uk" python3 scripts/records.py --sample uk --format ndjson
  steg "NDJSON mot facit, uk" python3 scripts/compare.py data/output-records-uk --sample uk
else
  echo "FEL  uk saknar paket eller facit: kör scripts/uk.py --fetch och scripts/reference.py --sample uk"; fel=1
fi
steg "mängdläget på svenska dokument" python3 scripts/test_set_mode.py
steg "trasiga filer" python3 scripts/test_malformed.py
steg "elaka filer" python3 scripts/test_hostile.py
steg "formaten" python3 scripts/test_formats.py
steg "SEC:s format" python3 scripts/test_sec_formats.py
steg "kantfallen" python3 scripts/test_edge_cases.py
steg "provsamlingens prov" python3 scripts/test_conformance.py
# XBRL Internationals provsamling för Inline XBRL 1.1. Den ligger utanför git och hämtas från xbrl.org första gången.
steg "provsamlingen" python3 scripts/conformance.py --fetch
steg "intyget" python3 scripts/certificate.py --check
[ $fel -eq 0 ] && echo "kontroll: GRÖN" || echo "kontroll: RÖD"
exit $fel
