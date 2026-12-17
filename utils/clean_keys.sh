#!/bin/bash
# Usage: ./scripts/clean_keys.sh [extra_file ...]
# Deletes generated ca.* / dev.* key and cert files after confirmation.

set -e
cd "$(dirname "${BASH_SOURCE[0]}")/.."

KEY_DIR="utils"   # <-- directory that holds ca.* and dev.* (relative to repo root)

shopt -s nullglob
files=("$KEY_DIR"/ca.* "$KEY_DIR"/dev.*)
for extra in "$@"; do
  [ -e "$KEY_DIR/$extra" ] && files+=("$KEY_DIR/$extra")
done

if [ ${#files[@]} -eq 0 ]; then
  echo "Nothing to delete in $KEY_DIR."
  exit 0
fi

echo "Files to delete:"
tracked=0
for f in "${files[@]}"; do
  if git ls-files --error-unmatch "$f" >/dev/null 2>&1; then
    echo "  $f   [TRACKED by git]"
    tracked=1
  else
    echo "  $f"
  fi
done

if [ "$tracked" = "1" ]; then
  echo "WARNING: some files are tracked by git. Deleting them shows up as a change." >&2
fi

read -r -p "Delete these ${#files[@]} files? [y/N] " ans
case "$ans" in
  y|Y) rm -f -- "${files[@]}"; echo "Deleted." ;;
  *)   echo "Cancelled."; exit 1 ;;
esac