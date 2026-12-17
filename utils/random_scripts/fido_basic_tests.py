#!/usr/bin/env python3
"""
Basic FIDO2 (CTAP2) and U2F (CTAP1) test suite for the CanoKey token.

Built on the teammate's verify_attestation.py (same device opening, same
attestation checks) and extended with: authentication, signature counters,
negative cases, U2F, persistence across a re-plug, repetition with timing, and
a JSON report.

Tests
  FIDO2: getinfo, register, attestation, authenticate, negative, [persistence]
  U2F  : version, register, authenticate, negative, [persistence]
  Every check that verifies a signature also runs a tamper check (a changed
  message must be rejected), so a verifier that always says "ok" is caught.

Transport
  --transport hid    USB FIDO HID. On Windows this needs an ADMINISTRATOR terminal.
  --transport pcsc   CTAP over the CCID reader. No admin needed.
  --transport auto   (default) try hid, then pcsc.

Touch
  With a DUMB_DONGLE build nothing waits for a touch. Otherwise use --touch to
  print a prompt before each operation that needs presence.

Examples
  python fido_basic_tests.py
  python fido_basic_tests.py --ca ca.pem --expect-aaguid 244eb29e-e090-4e49-81fe-1f20f8d3b8f4
  python fido_basic_tests.py --suite u2f --report u2f_run.json
  python fido_basic_tests.py --save-state state.json     # then unplug and re-plug
  python fido_basic_tests.py --load-state state.json     # persistence check only
  python fido_basic_tests.py --repeat 50 --report bench.json

Needs: pip install fido2 cryptography pyscard   (tested API: fido2 2.2.1)
"""

import argparse
import hashlib
import json
import os
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from importlib.metadata import version as pkg_version

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from fido2 import cbor
    from fido2.cose import CoseKey
    from fido2.ctap import CtapError
    from fido2.ctap1 import APDU, ApduError, Ctap1
    from fido2.ctap2 import Ctap2
except ImportError:
    sys.exit("Missing packages. Run: pip install fido2 cryptography pyscard")

AAGUID_OID = x509.ObjectIdentifier("1.3.6.1.4.1.45724.1.1.4")
RP_ID = "fido-basic-test.local"
OTHER_RP_ID = "other-site.local"
APP_ID = "https://fido-basic-test.local"
TOUCH_TIMEOUT = 30


# ---------------------------------------------------------------- helpers
def sha256(data):
    return hashlib.sha256(data).digest()


def rnd(n=32):
    return os.urandom(n)


def fmt_uuid(b):
    h = bytes(b).hex()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def describe(e):
    if isinstance(e, CtapError):
        return f"CtapError {getattr(e.code, 'name', e.code)}"
    if isinstance(e, ApduError):
        return f"ApduError SW={e.code:04X}"
    return f"{type(e).__name__}: {e}"


def verify_es256(pub, sig, data):
    pub.verify(sig, data, ec.ECDSA(hashes.SHA256()))


def must_fail(fn):
    """True if fn raises (used for tamper checks)."""
    try:
        fn()
    except Exception:
        return True
    return False


def cert_aaguid(cert):
    try:
        raw = cert.extensions.get_extension_for_oid(AAGUID_OID).value.value
    except x509.ExtensionNotFound:
        return None
    return raw[2:] if raw[:2] == b"\x04\x10" and len(raw) == 18 else None


def on_curve(cose_key):
    try:
        ec.EllipticCurvePublicNumbers(int.from_bytes(cose_key[-2], "big"),
                                      int.from_bytes(cose_key[-3], "big"),
                                      ec.SECP256R1()).public_key()
        return True
    except (ValueError, KeyError, TypeError):
        return False


class Ctx:
    """Everything a test needs, plus the recorded results."""

    def __init__(self, args, ctap2=None, ctap1=None):
        self.args = args
        self.ctap2 = ctap2
        self.ctap1 = ctap1
        self.rows = []
        self.test = ""
        self.state = {}
        self.timings = {}
        self.bench = {}

    def check(self, ok, label, detail=""):
        ok = bool(ok)
        self.rows.append({"test": self.test, "label": label, "ok": ok, "detail": str(detail)})
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f": {detail}" if detail else ""))
        return ok

    def info(self, label, detail=""):
        self.rows.append({"test": self.test, "label": label, "ok": None, "detail": str(detail)})
        print(f"  [INFO] {label}" + (f": {detail}" if detail else ""))


def need(ctx, key, what):
    if key in ctx.state:
        return True
    ctx.check(False, f"prerequisite missing: {what}", "an earlier test did not finish")
    return False


def prompt(ctx, what):
    if ctx.args.touch:
        print(f"  >>> touch the key ({what}) <<<")


def pin_kwargs(ctx, permission_name, cdh, rp_id):
    pin = ctx.args.fido_pin or os.environ.get("FIDO_PIN")
    if not pin:
        return {}
    from fido2.ctap2.pin import ClientPin
    cp = ClientPin(ctx.ctap2)
    token = cp.get_pin_token(pin, getattr(ClientPin.PERMISSION, permission_name), rp_id)
    return {"pin_uv_param": cp.protocol.authenticate(token, cdh),
            "pin_uv_protocol": cp.protocol.VERSION}


def retry_touch(ctx, fn, what, timeout=TOUCH_TIMEOUT):
    """U2F reports 'conditions not satisfied' until the key is touched."""
    start = time.monotonic()
    prompted = False
    while True:
        try:
            return fn()
        except ApduError as e:
            if e.code != APDU.USE_NOT_SATISFIED or time.monotonic() - start > timeout:
                raise
            if not prompted:
                print(f"  >>> touch the key ({what}) <<<")
                prompted = True
            time.sleep(0.2)


def expect_ctap(ctx, fn, allowed, label):
    try:
        fn()
    except CtapError as e:
        name = getattr(e.code, "name", str(e.code))
        ctx.check(name in allowed, label, f"got {name}, expected {' or '.join(sorted(allowed))}")
        return
    except Exception as e:
        ctx.check(False, label, describe(e))
        return
    ctx.check(False, label, "no error returned")


def expect_apdu(ctx, fn, allowed, label):
    try:
        fn()
    except ApduError as e:
        ctx.check(e.code in allowed, label,
                  f"got SW={e.code:04X}, expected {' or '.join(f'{c:04X}' for c in sorted(allowed))}")
        return
    except Exception as e:
        ctx.check(False, label, describe(e))
        return
    ctx.check(False, label, "no error returned")


def check_cert(ctx, cert, tag):
    """Checks shared by the FIDO2 and the U2F attestation certificate."""
    print(f"       subject : {cert.subject.rfc4514_string()}")
    print(f"       issuer  : {cert.issuer.rfc4514_string()}")
    ctx.check(cert.version == x509.Version.v3, f"{tag}: certificate is X.509 v3")
    try:
        bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        ctx.check(not bc.ca, f"{tag}: basicConstraints CA:FALSE")
    except x509.ExtensionNotFound:
        ctx.check(False, f"{tag}: basicConstraints present")
    now = datetime.now(timezone.utc)
    ctx.check(cert.not_valid_before_utc <= now <= cert.not_valid_after_utc,
              f"{tag}: certificate is currently valid",
              f"{cert.not_valid_before_utc:%Y-%m-%d} to {cert.not_valid_after_utc:%Y-%m-%d}")
    if ctx.args.expect_subject:
        ctx.check(ctx.args.expect_subject in cert.subject.rfc4514_string(),
                  f"{tag}: subject contains '{ctx.args.expect_subject}'")
    ca = ctx.args.ca_cert
    if ca is not None:
        try:
            cert.verify_directly_issued_by(ca)
            ctx.check(True, f"{tag}: certificate is signed by the given CA", ca.subject.rfc4514_string())
        except Exception as e:
            ctx.check(False, f"{tag}: certificate is signed by the given CA", describe(e))
    if ctx.args.save_cert and tag == "FIDO2":
        with open(ctx.args.save_cert, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        print(f"       saved   : {ctx.args.save_cert}")


# ------------------------------------------------------------- FIDO2 tests
def fido2_getinfo(ctx):
    """authenticatorGetInfo"""
    info = ctx.ctap2.get_info()
    aaguid = bytes(info.aaguid)
    ctx.state["info"] = info
    ctx.info("versions", info.versions)
    ctx.info("AAGUID", fmt_uuid(aaguid))
    ctx.info("options", info.options)
    ctx.info("firmware_version", info.firmware_version)
    ctx.check("FIDO_2_0" in info.versions, "advertises FIDO_2_0")
    ctx.check("U2F_V2" in info.versions, "advertises U2F_V2")
    if ctx.args.expect_aaguid_bytes:
        ctx.check(aaguid == ctx.args.expect_aaguid_bytes, "AAGUID equals --expect-aaguid",
                  fmt_uuid(aaguid))


def fido2_register(ctx):
    """makeCredential: authenticator data and credential public key"""
    cdh = sha256(rnd())
    rp = {"id": RP_ID, "name": "FIDO basic tests"}
    user = {"id": rnd(16), "name": "tester"}
    prompt(ctx, "makeCredential")
    att = ctx.ctap2.make_credential(cdh, rp, user, [{"type": "public-key", "alg": -7}],
                                    **pin_kwargs(ctx, "MAKE_CREDENTIAL", cdh, RP_ID))
    ad = att.auth_data
    ctx.state.update(att=att, att_cdh=cdh)
    ctx.check(ad.rp_id_hash == sha256(RP_ID.encode()), "rpIdHash equals SHA-256(rp id)")
    ctx.check(ad.is_user_present(), "user-present flag set")
    ctx.check(ad.is_attested(), "attested-credential-data flag set")
    ctx.info("flags", f"0x{int(ad.flags):02X}  UV={ad.is_user_verified()}  counter={ad.counter}")
    cd = ad.credential_data
    if not ctx.check(cd is not None, "credential data present"):
        return
    pk = cd.public_key
    ctx.state.update(cred_id=cd.credential_id, pubkey=pk, counter=ad.counter)
    ctx.info("credential id length", len(cd.credential_id))
    ctx.check(len(cd.credential_id) > 0, "credential id is not empty")
    ctx.check(pk.get(1) == 2 and pk.get(3) == -7 and pk.get(-1) == 1, "COSE key is EC2 / ES256 / P-256")
    ctx.check(len(pk.get(-2, b"")) == 32 and len(pk.get(-3, b"")) == 32, "public key x and y are 32 bytes")
    ctx.check(on_curve(pk), "public key point is on the P-256 curve")


def fido2_attestation(ctx):
    """packed attestation: signature, certificate, AAGUID in three places"""
    if not need(ctx, "att", "registration"):
        return
    att, cdh = ctx.state["att"], ctx.state["att_cdh"]
    ad, stmt = att.auth_data, att.att_stmt
    ctx.check(att.fmt == "packed", "format is packed", att.fmt)
    if not ctx.check("x5c" in stmt and len(stmt["x5c"]) > 0, "attestation has a certificate (x5c)",
                     "" if "x5c" in stmt else "self attestation: no attestation key or certificate on the device?"):
        return
    ctx.check(stmt.get("alg") == -7, "attestation alg is ES256 (-7)", stmt.get("alg"))
    cert = x509.load_der_x509_certificate(bytes(stmt["x5c"][0]))
    ctx.state["fido2_cert"] = cert
    signed = bytes(ad) + cdh
    ok = not must_fail(lambda: verify_es256(cert.public_key(), bytes(stmt["sig"]), signed))
    ctx.check(ok, "attestation signature verifies with the certificate public key",
              "" if ok else "the private key on the device does not match the certificate")
    ctx.check(must_fail(lambda: verify_es256(cert.public_key(), bytes(stmt["sig"]),
                                             bytes(ad) + sha256(b"tampered"))),
              "verifier rejects tampered data")
    info_aaguid = bytes(ctx.state["info"].aaguid) if "info" in ctx.state else None
    ad_aaguid = bytes(ad.credential_data.aaguid)
    c_aaguid = cert_aaguid(cert)
    ctx.info("AAGUID authData", fmt_uuid(ad_aaguid))
    ctx.info("AAGUID certificate", fmt_uuid(c_aaguid) if c_aaguid else "MISSING")
    if info_aaguid is not None:
        ctx.check(ad_aaguid == info_aaguid, "AAGUID authData == getInfo")
    ctx.check(c_aaguid == ad_aaguid, "AAGUID certificate == authData",
              "" if c_aaguid == ad_aaguid else "firmware (ctap.c) and certificate (.cnf) disagree")
    if ctx.args.expect_aaguid_bytes:
        ctx.check(ad_aaguid == ctx.args.expect_aaguid_bytes, "AAGUID equals --expect-aaguid")
    check_cert(ctx, cert, "FIDO2")


def fido2_authenticate(ctx):
    """getAssertion: signature, flags, counter"""
    if not need(ctx, "cred_id", "registered credential"):
        return
    cred = {"type": "public-key", "id": ctx.state["cred_id"]}
    pub = ctx.state["pubkey"]
    counters = []
    last = None
    for i in (1, 2):
        cdh = sha256(rnd())
        prompt(ctx, "getAssertion")
        asr = ctx.ctap2.get_assertion(RP_ID, cdh, [cred], **pin_kwargs(ctx, "GET_ASSERTION", cdh, RP_ID))
        ad = asr.auth_data
        ctx.check(ad.rp_id_hash == sha256(RP_ID.encode()), f"assertion {i}: rpIdHash correct")
        ctx.check(ad.is_user_present(), f"assertion {i}: user-present flag set")
        ctx.check(not ad.is_attested(), f"assertion {i}: no attested credential data")
        ok = not must_fail(lambda: pub.verify(bytes(ad) + cdh, asr.signature))
        ctx.check(ok, f"assertion {i}: signature verifies with the registered public key")
        counters.append(ad.counter)
        last = (ad, cdh, asr)
    ctx.check(counters[1] > counters[0], "signature counter increases", counters)
    ad, cdh, asr = last
    ctx.check(must_fail(lambda: pub.verify(bytes(ad) + sha256(b"tampered"), asr.signature)),
              "verifier rejects tampered data")
    ctx.state["counter"] = counters[-1]


def fido2_negative(ctx):
    """errors the CTAP2 spec requires"""
    if not need(ctx, "cred_id", "registered credential"):
        return
    cid = ctx.state["cred_id"]
    cred = {"type": "public-key", "id": cid}
    cdh = sha256(rnd())
    expect_ctap(ctx, lambda: ctx.ctap2.get_assertion(OTHER_RP_ID, cdh, [cred]),
                {"NO_CREDENTIALS"}, "credential refused for a different RP id")
    expect_ctap(ctx, lambda: ctx.ctap2.get_assertion(RP_ID, cdh, [{"type": "public-key", "id": rnd(len(cid))}]),
                {"NO_CREDENTIALS"}, "unknown credential id refused")
    prompt(ctx, "makeCredential with exclude list")
    expect_ctap(ctx, lambda: ctx.ctap2.make_credential(
        cdh, {"id": RP_ID, "name": "FIDO basic tests"}, {"id": rnd(16), "name": "tester"},
        [{"type": "public-key", "alg": -7}], exclude_list=[cred],
        **pin_kwargs(ctx, "MAKE_CREDENTIAL", cdh, RP_ID)),
        {"CREDENTIAL_EXCLUDED"}, "registration refused when the credential is in the exclude list")
    expect_ctap(ctx, lambda: ctx.ctap2.make_credential(
        cdh, {"id": RP_ID, "name": "FIDO basic tests"}, {"id": rnd(16), "name": "tester"},
        [{"type": "public-key", "alg": -9999}], **pin_kwargs(ctx, "MAKE_CREDENTIAL", cdh, RP_ID)),
        {"UNSUPPORTED_ALGORITHM"}, "unsupported algorithm refused")


# --------------------------------------------------------------- U2F tests
U2F_APP = sha256(APP_ID.encode())


def u2f_version(ctx):
    """U2F version string"""
    v = ctx.ctap1.get_version()
    ctx.check(v == "U2F_V2", "version is U2F_V2", v)


def u2f_register(ctx):
    """U2F register: key, key handle, attestation"""
    cp = sha256(rnd())
    prompt(ctx, "U2F register")
    reg = retry_touch(ctx, lambda: ctx.ctap1.register(cp, U2F_APP), "U2F register")
    ctx.state.update(u2f_pub=reg.public_key, u2f_kh=reg.key_handle)
    ctx.check(len(reg.public_key) == 65 and reg.public_key[0] == 4, "public key is an uncompressed P-256 point")
    ctx.info("key handle length", len(reg.key_handle))
    ctx.check(0 < len(reg.key_handle) <= 255, "key handle length is 1..255")
    cert = x509.load_der_x509_certificate(reg.certificate)
    ok = not must_fail(lambda: reg.verify(U2F_APP, cp))
    ctx.check(ok, "registration signature verifies with the certificate public key")
    ctx.check(must_fail(lambda: reg.verify(U2F_APP, sha256(b"tampered"))), "verifier rejects tampered data")
    check_cert(ctx, cert, "U2F")
    f2 = ctx.state.get("fido2_cert")
    if f2 is not None:
        same = f2.public_bytes(serialization.Encoding.DER) == reg.certificate
        ctx.info("U2F certificate is the same as the FIDO2 one", same)


def u2f_authenticate(ctx):
    """U2F authenticate: signature, presence byte, counter"""
    if not need(ctx, "u2f_kh", "U2F registration"):
        return
    kh, pub = ctx.state["u2f_kh"], ctx.state["u2f_pub"]
    counters = []
    last = None
    for i in (1, 2):
        cp = sha256(rnd())
        prompt(ctx, "U2F authenticate")
        sd = retry_touch(ctx, lambda: ctx.ctap1.authenticate(cp, U2F_APP, kh), "U2F authenticate")
        ctx.check(sd.user_presence & 1 == 1, f"authentication {i}: user-presence byte set")
        ok = not must_fail(lambda: sd.verify(U2F_APP, cp, pub))
        ctx.check(ok, f"authentication {i}: signature verifies with the registered public key")
        counters.append(sd.counter)
        last = (sd, cp)
    ctx.check(counters[1] > counters[0], "signature counter increases", counters)
    sd, cp = last
    ctx.check(must_fail(lambda: sd.verify(U2F_APP, sha256(b"tampered"), pub)), "verifier rejects tampered data")
    ctx.state["u2f_counter"] = counters[-1]


def u2f_negative(ctx):
    """check-only requests and wrong parameters"""
    if not need(ctx, "u2f_kh", "U2F registration"):
        return
    kh = ctx.state["u2f_kh"]
    cp = sha256(rnd())
    expect_apdu(ctx, lambda: ctx.ctap1.authenticate(cp, U2F_APP, kh, check_only=True),
                {APDU.USE_NOT_SATISFIED}, "check-only with a known key handle (key is known)")
    expect_apdu(ctx, lambda: ctx.ctap1.authenticate(cp, U2F_APP, rnd(len(kh)), check_only=True),
                {APDU.WRONG_DATA}, "check-only with an unknown key handle is rejected")
    expect_apdu(ctx, lambda: ctx.ctap1.authenticate(cp, sha256(b"another app"), kh, check_only=True),
                {APDU.WRONG_DATA}, "key handle rejected for a different application")


# ------------------------------------------------- state across a re-plug
def save_state(ctx):
    st = ctx.state
    data = {"saved": datetime.now(timezone.utc).isoformat()}
    if "cred_id" in st:
        data["fido2"] = {"rp_id": RP_ID, "credential_id": st["cred_id"].hex(),
                         "public_key": cbor.encode(dict(st["pubkey"])).hex(),
                         "counter": st.get("counter", 0)}
    if "u2f_kh" in st:
        data["u2f"] = {"key_handle": st["u2f_kh"].hex(), "public_key": st["u2f_pub"].hex(),
                       "counter": st.get("u2f_counter", 0)}
    with open(ctx.args.save_state, "w") as f:
        json.dump(data, f, indent=2)
    print(f"\nState saved to {ctx.args.save_state}. Unplug, re-plug, then run with --load-state.")


def persistence(ctx):
    """credentials saved earlier still work after a re-plug"""
    with open(ctx.args.load_state) as f:
        data = json.load(f)
    ctx.info("state saved at", data.get("saved"))
    if "fido2" in data and ctx.ctap2 is not None:
        d = data["fido2"]
        cdh = sha256(rnd())
        pub = CoseKey.parse(cbor.decode(bytes.fromhex(d["public_key"])))
        cred = {"type": "public-key", "id": bytes.fromhex(d["credential_id"])}
        prompt(ctx, "getAssertion")
        asr = ctx.ctap2.get_assertion(d["rp_id"], cdh, [cred], **pin_kwargs(ctx, "GET_ASSERTION", cdh, d["rp_id"]))
        ok = not must_fail(lambda: pub.verify(bytes(asr.auth_data) + cdh, asr.signature))
        ctx.check(ok, "FIDO2: saved credential still signs correctly")
        ctx.check(asr.auth_data.counter > d["counter"], "FIDO2: counter kept increasing",
                  f"{d['counter']} -> {asr.auth_data.counter}")
    if "u2f" in data and ctx.ctap1 is not None:
        d = data["u2f"]
        kh, pub, cp = bytes.fromhex(d["key_handle"]), bytes.fromhex(d["public_key"]), sha256(rnd())
        sd = retry_touch(ctx, lambda: ctx.ctap1.authenticate(cp, U2F_APP, kh), "U2F authenticate")
        ok = not must_fail(lambda: sd.verify(U2F_APP, cp, pub))
        ctx.check(ok, "U2F: saved key handle still signs correctly")
        ctx.check(sd.counter > d["counter"], "U2F: counter kept increasing", f"{d['counter']} -> {sd.counter}")


# ------------------------------------------------------ repeat with timing
def timed(ctx, name, fn):
    t0 = time.perf_counter()
    try:
        fn()
        ctx.bench[name]["ok"].append(time.perf_counter() - t0)
    except Exception as e:
        ctx.bench[name]["fail"].append(describe(e))


def run_bench(ctx, n):
    run2 = ctx.args.suite in ("all", "fido2") and ctx.ctap2 is not None
    run1 = ctx.args.suite in ("all", "u2f") and ctx.ctap1 is not None
    names = (["fido2_register", "fido2_authenticate"] if run2 else []) + \
            (["u2f_register", "u2f_authenticate"] if run1 else [])
    ctx.bench = {k: {"ok": [], "fail": []} for k in names}
    print(f"\n== repeat x{n}")
    if not ctx.args.touch:
        print("  (no --touch: assuming a DUMB_DONGLE build or a UART touch emulator)")
    for _ in range(n):
        if run2:
            cred = {}

            def reg():
                cdh = sha256(rnd())
                att = ctx.ctap2.make_credential(cdh, {"id": RP_ID, "name": "bench"},
                                                {"id": rnd(16), "name": "bench"},
                                                [{"type": "public-key", "alg": -7}],
                                                **pin_kwargs(ctx, "MAKE_CREDENTIAL", cdh, RP_ID))
                cred["id"] = att.auth_data.credential_data.credential_id
                cred["pub"] = att.auth_data.credential_data.public_key

            def auth():
                cdh = sha256(rnd())
                asr = ctx.ctap2.get_assertion(RP_ID, cdh, [{"type": "public-key", "id": cred["id"]}],
                                              **pin_kwargs(ctx, "GET_ASSERTION", cdh, RP_ID))
                cred["pub"].verify(bytes(asr.auth_data) + cdh, asr.signature)

            timed(ctx, "fido2_register", reg)
            if "id" in cred:
                timed(ctx, "fido2_authenticate", auth)
        if run1:
            u = {}

            def ureg():
                cp = sha256(rnd())
                r = retry_touch(ctx, lambda: ctx.ctap1.register(cp, U2F_APP), "U2F register")
                r.verify(U2F_APP, cp)
                u["kh"], u["pub"] = r.key_handle, r.public_key

            def uauth():
                cp = sha256(rnd())
                s = retry_touch(ctx, lambda: ctx.ctap1.authenticate(cp, U2F_APP, u["kh"]), "U2F authenticate")
                s.verify(U2F_APP, cp, u["pub"])

            timed(ctx, "u2f_register", ureg)
            if "kh" in u:
                timed(ctx, "u2f_authenticate", uauth)
    print(f"  {'operation':20} {'ok/total':>9} {'min ms':>8} {'avg ms':>8} {'max ms':>8}")
    for k, v in ctx.bench.items():
        ts = [t * 1000 for t in v["ok"]]
        stats = (f"{min(ts):8.0f} {statistics.mean(ts):8.0f} {max(ts):8.0f}" if ts else f"{'-':>8} {'-':>8} {'-':>8}")
        print(f"  {k:20} {len(ts):>4}/{n:<4} {stats}")
        if v["fail"]:
            print(f"      failures: {sorted(set(v['fail']))}")


# ------------------------------------------------------------------ runner
FIDO2_TESTS = [fido2_getinfo, fido2_register, fido2_attestation, fido2_authenticate, fido2_negative]
U2F_TESTS = [u2f_version, u2f_register, u2f_authenticate, u2f_negative]


def run_test(ctx, fn):
    ctx.test = fn.__name__
    print(f"\n== {fn.__name__}: {fn.__doc__}")
    t0 = time.perf_counter()
    try:
        fn(ctx)
    except Exception as e:
        hint = ""
        if isinstance(e, CtapError) and getattr(e.code, "name", "") == "PIN_REQUIRED":
            hint = " (a FIDO PIN is required: use --fido-pin or the FIDO_PIN variable)"
        ctx.check(False, "finished without an unexpected error", describe(e) + hint)
    ctx.timings[fn.__name__] = round(time.perf_counter() - t0, 3)


def write_report(ctx, path):
    info = ctx.state.get("info")
    args = {k: v for k, v in vars(ctx.args).items()
            if k not in ("fido_pin", "ca_cert", "expect_aaguid_bytes")}
    report = {
        "date": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(), "platform": platform.platform(),
        "fido2": pkg_version("fido2"), "cryptography": pkg_version("cryptography"),
        "device_aaguid": fmt_uuid(info.aaguid) if info else None,
        "device_firmware_version": info.firmware_version if info else None,
        "args": args, "results": ctx.rows, "test_seconds": ctx.timings,
        "repeat": {k: {"ok": len(v["ok"]), "fail": v["fail"],
                       "ms": [round(t * 1000, 1) for t in v["ok"]]} for k, v in ctx.bench.items()},
    }
    with open(path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    print(f"Report written to {path}")


def run_all(ctx):
    a = ctx.args
    if a.load_state:
        run_test(ctx, persistence)
    else:
        if a.suite in ("all", "fido2") and ctx.ctap2 is not None:
            for t in FIDO2_TESTS:
                run_test(ctx, t)
        elif a.suite in ("all", "fido2"):
            print("\nCTAP2 not available on this device: FIDO2 tests skipped.")
        if a.suite in ("all", "u2f") and ctx.ctap1 is not None:
            for t in U2F_TESTS:
                run_test(ctx, t)
        if a.repeat:
            run_bench(ctx, a.repeat)
        if a.save_state:
            save_state(ctx)
    checks = [r for r in ctx.rows if r["ok"] is not None]
    failed = [r for r in checks if not r["ok"]]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed.")
    for r in failed:
        print(f"  FAILED  {r['test']}: {r['label']}" + (f" ({r['detail']})" if r["detail"] else ""))
    if a.report:
        write_report(ctx, a.report)
    return 0 if not failed else 1


def open_device(transport):
    errors = []
    if transport in ("auto", "hid"):
        try:
            from fido2.hid import CtapHidDevice
            dev = next(CtapHidDevice.list_devices(), None)
            if dev:
                print(f"Transport: HID ({dev})")
                return dev
            errors.append("hid: no FIDO HID device found (on Windows: run as Administrator)")
        except Exception as e:
            errors.append(f"hid: {e}")
    if transport in ("auto", "pcsc"):
        try:
            from fido2.pcsc import CtapPcscDevice
            dev = next(iter(CtapPcscDevice.list_devices()), None)
            if dev:
                print(f"Transport: PC/SC ({dev})")
                return dev
            errors.append("pcsc: no reader with a FIDO applet found")
        except Exception as e:
            errors.append(f"pcsc: {e}")
    sys.exit("No authenticator found.\n  " + "\n  ".join(errors))


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--transport", choices=["auto", "hid", "pcsc"], default="auto")
    ap.add_argument("--suite", choices=["all", "fido2", "u2f"], default="all")
    ap.add_argument("--ca", help="CA certificate (PEM): the attestation certificate must be issued by it")
    ap.add_argument("--expect-aaguid", help="AAGUID the device must report, e.g. 244eb29e-e090-4e49-81fe-1f20f8d3b8f4")
    ap.add_argument("--expect-subject", help="text the certificate subject must contain, e.g. 'O=MyProject'")
    ap.add_argument("--fido-pin", help="FIDO2 PIN if one is set (or use the FIDO_PIN variable)")
    ap.add_argument("--touch", action="store_true", help="print a prompt before operations that need a touch")
    ap.add_argument("--repeat", type=int, default=0, metavar="N", help="after the tests, run N timed rounds")
    ap.add_argument("--save-cert", help="write the FIDO2 attestation certificate (PEM) to this file")
    ap.add_argument("--save-state", help="save credentials to this file for a later --load-state run")
    ap.add_argument("--load-state", help="only check that credentials saved earlier still work")
    ap.add_argument("--report", help="write a JSON report to this file")
    args = ap.parse_args(argv)
    args.expect_aaguid_bytes = None
    if args.expect_aaguid:
        try:
            args.expect_aaguid_bytes = bytes.fromhex(args.expect_aaguid.replace("-", ""))
            assert len(args.expect_aaguid_bytes) == 16
        except (ValueError, AssertionError):
            sys.exit("--expect-aaguid must be 16 bytes in hex, with or without dashes")
    args.ca_cert = None
    if args.ca:
        with open(args.ca, "rb") as f:
            args.ca_cert = x509.load_pem_x509_certificate(f.read())
    return args


def main():
    args = parse_args()
    dev = open_device(args.transport)
    try:
        ctap2 = Ctap2(dev)
    except Exception:
        ctap2 = None
    ctap1 = Ctap1(dev)
    sys.exit(run_all(Ctx(args, ctap2, ctap1)))


if __name__ == "__main__":
    main()
