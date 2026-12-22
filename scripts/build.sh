#!/bin/bash
set -euo pipefail
if [ "${1:-}" = "--help" ]; then
  cat <<'HELP'
Builds brill with Rattle's verdict (https://github.com/anthropics/rattle) into data/build/brill.

  scripts/build.sh          optimized (-O3): the build that the checks and the benchmark use
  scripts/build.sh -O0      arguments go to the verdict step in place of -O3

The verdict step writes the binary only when the whole program, and the part of the standard library
it reaches, is proved. No step here takes --unproved. Bazel is not needed: the steps are the ones
Rattle's Bazel rules run.

Environment:
  RATTLE          Rattle's source directory, with the compiler built in build/
                  (default ~/.local/share/rattle/repo/rattle)
  RATTLE_PROOFS   where the checked logic and standard library proofs are kept
                  (default ~/.local/share/rattle/proofs)
  SOURCE          the directory with src/, specs/ and proofs/ (default: this repository)
  OUT             where the binary goes (default data/build)

The first build checks Rattle's logic and the standard library's proofs (scripts/proof_base.sh):
about three minutes and 7 GB of disk. After that a build takes about ten seconds.
HELP
  exit 0
fi
ROT=$(cd "$(dirname "$0")/.." && pwd)
R=${RATTLE:-$HOME/.local/share/rattle/repo/rattle}
B=${RATTLE_PROOFS:-$HOME/.local/share/rattle/proofs}
SOURCE=${SOURCE:-$ROT}
OUT=${OUT:-$ROT/data/build}
BIBLIOTEK="core os access heap global alloc std"

mkdir -p "$ROT/data"
"$ROT/scripts/proof_base.sh" > "$ROT/data/proof-base.log" 2>&1 || { tail -5 "$ROT/data/proof-base.log" >&2; exit 1; }

# Ett gammalt program får inte ligga kvar om något steg nekar.
rm -rf "$OUT"
mkdir -p "$OUT"
cd "$R"
logik() { sed 's/^/--logic\n/' "$B/$1.mappar"; }
granssnitt=() kontrakt=() satser=() kroppar=()
for k in core alloc std; do granssnitt+=(--interface "$B/$k.rti"); done
for k in $BIBLIOTEK; do
  kontrakt+=(--contracts "$B/$k.contracts"); satser+=("$B/$k.theorem"); kroppar+=(--bodies "$B/$k.rtb")
done
kod=(); for k in core alloc std; do kod+=(--codegen-interface "$B/$k.rtc"); done
# Läsarens egna regler (specs/) och bevis (proofs/), med namnet räknat från sin mapp som i Rattles Bazel-regler.
egna=()
for f in $(cd "$SOURCE" && find specs -name '*.antt' | sort); do egna+=(--spec "${f#specs/}=$SOURCE/$f"); done
for f in $(cd "$SOURCE" && find proofs -name '*.antt' | sort); do egna+=(--antt "${f#proofs/}=$SOURCE/$f"); done

# Kropparna styr bara optimeringen i utlåtandet; de bevisar ingenting.
build/rattle bodies --crate-name brill --output "$OUT/brill.rtb" "${granssnitt[@]}" "${kod[@]}" \
  --export-output "$OUT/brill.rtg" "$SOURCE/src/main.rt"

build/rattle theorem --crate-name brill --threads 12 --output "$OUT/brill.theorem" \
  --logic-hashes "$B/logic.hashes" $(logik logic) --checked-logic "$B/logic" \
  "${granssnitt[@]}" "${kontrakt[@]}" --untracked "${egna[@]}" "$SOURCE/src/main.rt"

# Utlåtandet: länkar satserna, typkontrollerar det programmet når och kompilerar den bevisade koden.
build/rattle verdict --crate-name brill --threads 12 --output "$OUT/brill" \
  --logic-hashes "$B/linux.hashes" $(logik linux) --checked-logic "$B/linux" --sliced "${@:--O3}" \
  "${kroppar[@]}" --bodies "$OUT/brill.rtb" "${satser[@]}" "$OUT/brill.theorem"

[ -x "$OUT/brill" ] || { echo "verdict-steget gav inget program" >&2; exit 1; }
echo "utlåtande givet: ${OUT#$ROT/}/brill, $(( $(stat -c %s "$OUT/brill") / 1000 )) kB, ur rattle verdict"
