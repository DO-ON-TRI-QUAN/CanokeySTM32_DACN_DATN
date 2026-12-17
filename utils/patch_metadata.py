#!/usr/bin/env python3
"""
Write an edited COPY of a FIDO conformance-tool metadata statement for our identity.

Changes (only the fields the file actually has):
  aaguid                                   -> new AAGUID, with dashes
  authenticatorGetInfo.aaguid              -> new AAGUID, hex without dashes
  attestationRootCertificates              -> [our CA certificate, base64 DER, one line]
  attestationCertificateKeyIdentifiers     -> [key identifier of our device certificate]
  description                              -> only if --description is given

Example:
  python patch_metadata.py "utils/CanoKey Secp256R1 FIDO2 Conformance Testing CTAP2 Authenticator.json" \
      BK_CTAP2_metadata.json --ca ca.pem --dev dev.pem --aaguid f8341586-7d13-455b-b95d-4a02bb0acf26
"""
import argparse
import base64
import json
import sys
import uuid

from cryptography import x509
from cryptography.hazmat.primitives import serialization

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("src", help="original metadata JSON (left untouched)")
ap.add_argument("dst", help="edited copy to write")
ap.add_argument("--ca", required=True, help="our CA certificate (PEM)")
ap.add_argument("--dev", required=True, help="our device certificate (PEM)")
ap.add_argument("--aaguid", required=True, help="our AAGUID")
ap.add_argument("--description", help="new description text")
a = ap.parse_args()
if a.src == a.dst:
    sys.exit("dst must be a different file from src")

aaguid = uuid.UUID(a.aaguid)
ca = x509.load_pem_x509_certificate(open(a.ca, "rb").read())
dev = x509.load_pem_x509_certificate(open(a.dev, "rb").read())
dev.verify_directly_issued_by(ca)          # stops here if the two certificates do not belong together
try:
    ski = dev.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest.hex()
except x509.ExtensionNotFound:
    ski = x509.SubjectKeyIdentifier.from_public_key(dev.public_key()).digest.hex()

doc = json.load(open(a.src, encoding="utf-8"))
done = []
if "aaguid" in doc:
    doc["aaguid"] = str(aaguid)
    done.append("aaguid (dashes)")
if isinstance(doc.get("authenticatorGetInfo"), dict) and "aaguid" in doc["authenticatorGetInfo"]:
    doc["authenticatorGetInfo"]["aaguid"] = aaguid.hex
    done.append("authenticatorGetInfo.aaguid (no dashes)")
doc["attestationRootCertificates"] = [base64.b64encode(ca.public_bytes(serialization.Encoding.DER)).decode()]
done.append("attestationRootCertificates")
if "attestationCertificateKeyIdentifiers" in doc:
    doc["attestationCertificateKeyIdentifiers"] = [ski]
    done.append("attestationCertificateKeyIdentifiers = " + ski)
if a.description:
    doc["description"] = a.description
    done.append("description")
json.dump(doc, open(a.dst, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
print("wrote", a.dst)
for d in done:
    print("  changed:", d)
