import sys, time, hashlib
from fido2.hid import CtapHidDevice
from fido2.ctap1 import Ctap1, ApduError

interval = float(sys.argv[1]) if len(sys.argv) > 1 else 0.3
ctap = Ctap1(next(CtapHidDevice.list_devices()))
ap = hashlib.sha256(b"app").digest()
t0, n = time.time(), 0
print(f"polling every {interval} s; tap the pad ONCE after the first 'waiting' line")
while time.time() - t0 < 30:
    try:
        ctap.register(hashlib.sha256(b"c").digest(), ap)
        print(f"{time.time()-t0:5.2f}s registered after {n} polls")
        break
    except ApduError as e:
        n += 1
        print(f"{time.time()-t0:5.2f}s waiting (SW={e.code:04X})")
        time.sleep(interval)
else:
    print("never registered in 30 s")