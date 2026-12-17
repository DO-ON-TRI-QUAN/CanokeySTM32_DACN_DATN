import os, time, hashlib
from fido2.hid import CtapHidDevice
from fido2.ctap2 import Ctap2
from fido2.ctap import CtapError

ctap = Ctap2(next(CtapHidDevice.list_devices()))
t0 = time.time()
def ka(status): print(f"{time.time()-t0:5.2f}s keepalive status {status}")
try:
    ctap.get_assertion("example.org", hashlib.sha256(b"x").digest(),
                       [{"type": "public-key", "id": os.urandom(32)}], on_keepalive=ka)
except CtapError as e:
    print(f"{time.time()-t0:5.2f}s error: {e}")