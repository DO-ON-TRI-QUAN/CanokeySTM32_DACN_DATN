from fido2.hid import CtapHidDevice

from fido2.ctap2 import Ctap2

info = Ctap2(next(CtapHidDevice.list_devices())).info

print(info)