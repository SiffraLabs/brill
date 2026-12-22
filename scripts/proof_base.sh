#!/bin/bash
set -euo pipefail
if [ "${1:-}" = "--help" ]; then
  cat <<'HELP'
Checks Rattle's logic and the standard library's proofs once, without Bazel, so that
scripts/build.sh can give brill a verdict.

  scripts/proof_base.sh     does what is missing; a finished step is skipped

The steps are the ones Rattle's Bazel rules run (bazel/proofs.bzl and bazel/rules.bzl in Rattle's
source): logic, and per library crate interface, bodies, contracts, theorem and typing.

The result belongs to the compiler, not to brill, and is kept beside it in
~/.local/share/rattle/proofs (change with RATTLE_PROOFS). If you rebuild the compiler, remove
that directory. RATTLE_THREADS sets the number of threads (default 12).
HELP
  exit 0
fi
R=${RATTLE:-$HOME/.local/share/rattle/repo/rattle}
B=${RATTLE_PROOFS:-$HOME/.local/share/rattle/proofs}
TRADAR=${RATTLE_THREADS:-12}
mkdir -p "$B"
cd "$R"

# Raden per bibliotek i logiken: namn, hash och filer, som kompilatorn väntar sig (bootstrap/steps.sh, hash_logic).
hasha() {
  local folder library files
  while read -r folder library; do
    files=$(find -L "$folder/src" -name '*.antt' -printf '%P\n' | LC_ALL=C.UTF-8 sort)
    bash bazel/hash_library.sh "$library" "$folder/src" $files
    echo "$library=$folder/src" >> "$1"
  done
}
# Biblioteken i ett eller flera logic()-block i bazel/BUILD.bazel, som "mapp namn".
block() {
  sed -En "/name = \"($1)\"/,/^\)/ s|.*\"//(.*)\": \"(.*)\",?\$|\1 \2|p; /name = \"($1)\"/,/^\)/ s|.*libraries = \{\"//(.*)\": \"(.*)\"\},|\1 \2|p" bazel/BUILD.bazel |
    sed 's|^antt:std|antt/lib|; s|^antt:native|antt/lib/native|; s|^antt:reals|antt/lib/reals|; s|^antt:text|antt/lib/native-text|; s|^antt:|antt/port/|' |
    sed 's|^logic/linux/table|build/call-table|'
}
if [ ! -s "$B/linux.hashes" ]; then
  rm -f "$B"/*.mappar
  block 'compiler_logic|stated_logic|logic' | hasha "$B/logic.mappar" > "$B/logic.hashes"
  cp "$B/logic.mappar" "$B/linux.mappar"
  { cat "$B/logic.hashes"; block 'linux_logic' | hasha "$B/linux.mappar"; } > "$B/linux.hashes.ny"
  mv "$B/linux.hashes.ny" "$B/linux.hashes"
fi
logik() { sed 's/^/--logic\n/' "$B/$1.mappar"; }

# steg <fil som ska finnas> <kommando...>: kör bara det som saknas, och lämnar inget halvfärdigt efter sig.
steg() {
  local ut=$1; shift
  [ -e "$ut.klar" ] && return 0
  rm -rf "$ut" "$ut.cache"
  local start=$SECONDS
  echo "$(date +%H:%M:%S) $(basename "$ut") ..."
  env MALLOC_ARENA_MAX=2 "$@" --output "$ut"
  touch "$ut.klar"
  echo "$(date +%H:%M:%S) $(basename "$ut") klar på $((SECONDS - start)) s"
}

# Logiken: först det som alla bevis får använda, sedan samma med beviset om Linux, som ett utlåtande kräver.
steg "$B/logic" build/rattle logic --crate-name checked_logic --threads "$TRADAR" \
  --logic-hashes "$B/logic.hashes" $(logik logic)
if [ ! -e "$B/linux.klar" ]; then
  rm -rf "$B/linux"; cp -RL "$B/logic" "$B/linux"; chmod -R u+w "$B/linux"
  env MALLOC_ARENA_MAX=2 build/rattle logic --crate-name checked_linux_logic --threads "$TRADAR" --output "$B/linux" \
    --logic-hashes "$B/linux.hashes" $(logik linux)
  touch "$B/linux.klar"
fi

# Standardbiblioteket, nedifrån och upp. Raderna följer library/*/BUILD.bazel:
# krat | kratar den namnger | max-type-depth | const_eval | moduler som lämnas obevisade
KRATAR='core||2||any-outline-unproved mem-unproved object-unproved slice-disjoint-unproved
os|core|1||
access|core os|0||
heap|core access os|4|ja|
global|core|||
alloc|core global|6|ja|alloc-unproved object-unproved vec-unproved
std|core access alloc global heap os|9|ja|error-unproved object-unproved rc-object-counts-unproved string-unproved sync-arc-object-counts-unproved'
ORDNING="core os access heap global alloc std"

antt_filer() { # antt_filer <krat> <specs|proofs> <--antt|--spec>
  local rot=library/$1 f namn
  if [ "$2" = specs ]; then
    for f in $(find -L "$rot/specs" "$rot/lemmas" -name '*.antt' 2>/dev/null | LC_ALL=C sort); do
      namn=${f#"$rot"/}; namn=${namn#specs/}
      case $namn in lemmas/*) namn=Lemmas/${namn#lemmas/};; esac
      echo "$3"; echo "$namn=$f"
    done
    for f in $(find -L "$rot/proofs" \( -path "$rot/proofs/Impls.antt" -o -path "$rot/proofs/Impls/*" \) -name '*.antt' 2>/dev/null | LC_ALL=C sort); do
      echo "$3"; echo "../${f#"$rot"/}=$f"
    done
  else
    for f in $(find -L "$rot/proofs" -name '*.antt' 2>/dev/null | LC_ALL=C sort); do
      echo "$3"; echo "${f#"$rot"/proofs/}=$f"
    done
  fi
}

under=""        # bibliotekskratarna under den som byggs, i ordning
while IFS='|' read -r krat deps djup konst obevisat; do
  rot=library/$krat/src/lib.rt
  gr=() kod=() kontrakt=()
  for d in $deps; do gr+=(--interface "$B/$d.rti"); kod+=(--codegen-interface "$B/$d.rtc"); done
  [ -n "$konst" ] || kod_for_konst=()
  [ -n "$konst" ] && kod_for_konst=("${kod[@]}") || kod_for_konst=()
  # Bevisen läser kontrakten för de kratar den namnger och för hela biblioteket under den.
  for d in $under; do kontrakt+=(--contracts "$B/$d.contracts"); done
  namn=(--crate-name "$krat" --library-crates "$(echo $under $krat | tr ' ' ,)")
  djupord=(); [ -n "$djup" ] && djupord=(--max-type-depth "$djup")
  urval=(); for m in $obevisat; do urval+=(--unproved-module "$m"); done
  mapfile -t specs < <(antt_filer "$krat" specs --antt)
  mapfile -t proofs < <(antt_filer "$krat" proofs --antt)

  steg "$B/$krat.rti" build/rattle interface "${namn[@]}" --threads 1 "${gr[@]}" "${kod[@]}" \
    --codegen-output "$B/$krat.rtc" "$rot"
  steg "$B/$krat.rtb" build/rattle bodies "${namn[@]}" --threads 1 "${gr[@]}" "${kod[@]}" \
    --export-output "$B/$krat.rtg" "$rot"
  steg "$B/$krat.contracts" build/rattle contracts "${namn[@]}" --threads "$TRADAR" \
    --logic-hashes "$B/logic.hashes" $(logik logic) --checked-logic "$B/logic" "${djupord[@]}" \
    "${gr[@]}" "${kod_for_konst[@]}" "${kontrakt[@]}" "${specs[@]}" --untracked "$rot"
  steg "$B/$krat.theorem" build/rattle theorem --crate-name "$krat" --library-crates "$krat" --threads "$TRADAR" \
    --logic-hashes "$B/logic.hashes" $(logik logic) --checked-logic "$B/logic" "${djupord[@]}" \
    "${gr[@]}" "${kod_for_konst[@]}" "${kontrakt[@]}" --contracts "$B/$krat.contracts" \
    "${urval[@]}" "${proofs[@]}" --sliced --untracked "$rot"
  alla=(); for d in $under $krat; do alla+=(--contracts "$B/$d.contracts"); done
  steg "$B/$krat.typing" build/rattle typing --crate-name "$krat" --library-crates "$krat" --threads "$TRADAR" \
    --logic-hashes "$B/logic.hashes" $(logik logic) --checked-logic "$B/logic" \
    "${alla[@]}" "$B/$krat.theorem" --sliced
  under="$under $krat"
done <<< "$KRATAR"
echo "bevisgrunden är klar i $B"
