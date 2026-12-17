#!/usr/bin/env python3
"""
Convert an old-format (numeric codes) U2F metadata statement to the schema-3 format
that the FIDO conformance tool's "Metadata-Stmt" tests check. Writes a COPY.

What it does
  - numeric codes -> short names (keyProtection, matcherProtection, attestationTypes,
    userVerificationDetails, authenticationAlgorithms, publicKeyAlgAndEncodings)
  - adds schema = 3, upv 1.1 and 1.2, tcDisplay = [], attachmentHint (default external + wired)
  - removes the old single-value and deprecated fields (assertionScheme, isSecondFactorOnly, ...)
  - refuses to run if it meets a code it does not know, and checks the result only
    contains fields from the tool's allowed list
  - keeps attestationCertificateKeyIdentifiers, attestationRootCertificates and icon as they are
    (run patch_metadata.py on the result afterwards to set your CA and key identifier)

Example:
  python convert_u2f_metadata.py "utils/CanoKey Secp256R1 FIDO2 Conformance Testing U2F Authenticator.json" \
      BK_U2F_base.json --description "BK Custom Token U2F Authenticator"
"""
import argparse
import json
import sys

ALLOWED = {
    "legalHeader", "aaid", "aaguid", "attestationCertificateKeyIdentifiers", "friendlyNames", "description",
    "alternativeDescriptions", "authenticatorVersion", "protocolFamily", "schema", "upv",
    "authenticationAlgorithms", "publicKeyAlgAndEncodings", "attestationTypes", "userVerificationDetails",
    "keyProtection", "isKeyRestricted", "isFreshUserVerificationRequired", "matcherProtection", "cryptoStrength",
    "attachmentHint", "tcDisplay", "tcDisplayContentType", "tcDisplayPNGCharacteristics",
    "attestationRootCertificates", "ecdaaTrustAnchors", "icon", "iconDark", "providerLogoLight",
    "providerLogoDark", "supportedExtensions", "multiDeviceCredentialSupport", "authenticatorGetInfo",
    "cxpConfigURL",
}
KEY_PROTECTION = {1: "software", 2: "hardware", 4: "tee", 8: "secure_element", 16: "remote_handle"}
MATCHER_PROTECTION = {1: "software", 2: "tee", 4: "on_chip"}
ATTESTATION = {15879: "basic_full", 15880: "basic_surrogate"}
UV_METHOD = {1: "presence_internal", 2: "fingerprint_internal", 4: "passcode_internal"}
AUTH_ALG = {1: "secp256r1_ecdsa_sha256_raw"}
KEY_ENC = {256: "ecc_x962_raw", 260: "cose"}


def bits(value, table, what):
    if isinstance(value, list):
        return value
    out = [name for bit, name in table.items() if value & bit]
    rest = value & ~sum(table)
    if rest or not out:
        sys.exit(f"{what}: code {value} has bits I do not know; edit by hand")
    return out


def one(value, table, what):
    if isinstance(value, str):
        return value
    if value not in table:
        sys.exit(f"{what}: unknown code {value}; edit by hand")
    return table[value]


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("src")
ap.add_argument("dst")
ap.add_argument("--description")
ap.add_argument("--attachment", default="external,wired", help="attachmentHint values, comma separated")
a = ap.parse_args()
if a.src == a.dst:
    sys.exit("dst must differ from src")

old = json.load(open(a.src, encoding="utf-8"))
if old.get("protocolFamily") != "u2f":
    sys.exit("this script is for protocolFamily u2f")
new = {}
for k in ("description", "attestationCertificateKeyIdentifiers", "authenticatorVersion", "protocolFamily",
          "cryptoStrength", "attestationRootCertificates", "icon"):
    if k in old:
        new[k] = old[k]
if a.description:
    new["description"] = a.description
new["schema"] = 3
new["upv"] = [{"major": 1, "minor": 1}, {"major": 1, "minor": 2}]
new["authenticationAlgorithms"] = [one(old.get("authenticationAlgorithm", 1), AUTH_ALG, "authenticationAlgorithm")]
new["publicKeyAlgAndEncodings"] = [one(old.get("publicKeyAlgAndEncoding", 256), KEY_ENC, "publicKeyAlgAndEncoding")]
new["attestationTypes"] = [one(t, ATTESTATION, "attestationTypes") for t in old.get("attestationTypes", [15879])]
new["userVerificationDetails"] = [
    [{"userVerificationMethod": one(d.get("userVerificationMethod", d.get("userVerification")), UV_METHOD,
                                    "userVerification")} for d in group]
    for group in old["userVerificationDetails"]]
new["keyProtection"] = bits(old["keyProtection"], KEY_PROTECTION, "keyProtection")
new["matcherProtection"] = bits(old["matcherProtection"], MATCHER_PROTECTION, "matcherProtection")
new["attachmentHint"] = [x.strip() for x in a.attachment.split(",") if x.strip()]
new["tcDisplay"] = []
extra = sorted(set(new) - ALLOWED)
if extra:
    sys.exit(f"not allowed fields in result: {extra}")
json.dump(new, open(a.dst, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
dropped = sorted(set(old) - set(new))
print("wrote", a.dst)
print("  removed fields:", dropped)
print("  keyProtection:", new["keyProtection"], "| matcherProtection:", new["matcherProtection"])
print("  attachmentHint:", new["attachmentHint"], "| attestationTypes:", new["attestationTypes"])
