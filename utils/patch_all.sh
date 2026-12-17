#!/bin/bash
# Usage: ./utils/patch_all.sh
# Patches CTAP2 and U2F metadata from the current ca.pem / dev.pem.
# Run after generating a new set of keys and certs.

set -e
cd "$(dirname "${BASH_SOURCE[0]}")"   # run from utils/

PYTHON="${PYTHON:-python}"
AAGUID="f8341586-7d13-455b-b95d-4a02bb0acf26"

for f in ca.pem dev.pem patch_metadata.py \
         "../canokey-core/FIDO2 Conformance Testing.json" BK_U2F_base.json; do
  [ -e "$f" ] || { echo "ERROR: missing $f" >&2; exit 1; }
done

echo "== 1/2  CTAP2 metadata"
"$PYTHON" patch_metadata.py "../canokey-core/FIDO2 Conformance Testing.json" \
  BK_CTAP2_metadata.json \
  --ca ca.pem --dev dev.pem \
  --aaguid "$AAGUID" \
  --description "BK Custom Token Authenticator"

echo "== 2/2  U2F metadata"
"$PYTHON" patch_metadata.py BK_U2F_base.json BK_U2F_metadata.json \
  --ca ca.pem --dev dev.pem \
  --aaguid "$AAGUID"

echo "Patched: utils/BK_CTAP2_metadata.json, utils/BK_U2F_metadata.json"