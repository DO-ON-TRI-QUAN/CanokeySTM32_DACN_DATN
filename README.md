# CanoKey on STM32
[![FOSSA Status](https://app.fossa.com/api/projects/git%2Bgithub.com%2Fcanokeys%2Fcanokey-stm32.svg?type=shield)](https://app.fossa.com/projects/git%2Bgithub.com%2Fcanokeys%2Fcanokey-stm32?ref=badge_shield)

CanoKey is an open-source USB/NFC security token, providing the following functions:

- OpenPGP Card V3.4 (RSA, ECDSA, ED25519 supported)
- PIV Card
- TOTP / HOTP (RFC6238 / RFC4226)
- U2F
- FIDO2 (WebAuthn)

It works on modern Linux/Windows/macOS operating systems without additional driver required.

**THERE IS ABSOLUTELY NO SECURITY ASSURANCE OR WARRANTY USING THE STM32 VERSION.**

**ANYONE WITH PHYSICAL ACCESS CAN RETRIEVE ANY DATA (INCLUDING SECRET KEYS) FROM THE KEY.**

**IT IS ALSO PRONE TO SIDE-CHANNEL ATTACKS.**

**YOU MUST USE IT AT YOUR OWN RISK.**

**A SECURE VERSION CAN BE FOUND AT https://canokeys.org**

---

# Latest updates for FIDO Conformance Tool tests (temporary, need clean up later)
## NEW Build modes

- `./build.sh` builds the normal Release firmware. Use this for real use and for quick checks.
- `./build.sh --conformance` builds the same Release firmware with `CONFORMANCE_RELAXED_TIMING` defined. It is for runs of the FIDO conformance tool, where a person touches the pad by hand, and must not be used as the real firmware. It relaxes three timers:
  1. The touch stays valid for 4000 ms instead of 1000 ms, because the tool re-sends U2F requests only every ~3.2 s.
  2. [the 10-second window after power-up for `authenticatorReset`]
  3. [the 30-second limit on the saved getAssertion state before getNextAssertion]

## Metadata for the conformance tool
- Each test suite in the tool need a metadata JSON file loaded in.
- For each new set of keys and certs (ca.* and dev.*), both metadata files (BK_CTAP2_metadata.json & BK_U2F_metadata.json) have to be patched (otherwise attestation mismatches will happen).
- For BK_U2F_base.json, this file is for checking the format of U2F metadata before patching. Do not use this file as main metadata or modify/delete it.

`utils/patch_all.sh` (Git Bash) runs `patch_metadata.py` commands for both the U2F and CTAP2 metadata files. Load the patched files, not the originals, into the tool.

## Utility clean up script
- `utils/clean_keys.sh` (Git Bash) will find all ca.* and dev.* in utils/ (not the patterns of .pem, .key ...) and delete them. 
- When the script is ran, all files to be deleted will be listed out (should be 7 of them), then a [y/N] option appears. Any keys pressed other than `y` or `Y` will cancel the operation. Otherwise it will start and delete those files.


## Building this fork (STYL Solutions)

This fork differs from upstream in three ways:

1. **There are no git submodules.** All dependencies are normal files in this
   repository. A plain `git clone` gives you a complete tree. Do not run
   `git submodule` commands.
2. **`CMakePresets.json` holds the build settings.** STM32CubeIDE and
   `build.sh` read the same presets and share the same build folders.
3. **The build checks the mbedtls Ed25519 patch.** Upstream does not.

### Requirements

- **STM32CubeIDE** supplies the ARM compiler, CMake and Ninja. Nothing else
  to install. Tested with 2.1.1 on Windows.
- **Git for Windows** supplies Git Bash and GNU `patch`.

### Build from Git Bash

```shell
git clone <this-repository-url> cano-key
cd cano-key
./build.sh
```

| Command | Output folder |
|---|---|
| `./build.sh` | `build/release/` |
| `./build.sh --dumb` | `build/dumb/` (user presence disabled, see below) |
| `--clean` added to either | deletes that output folder first |

Each output folder holds:

- `canokey`: ELF file, for the debugger
- `canokey.bin`: raw image, flash at `0x08000000`
- `canokey.hex`: Intel HEX, the address is inside the file

The first build takes several minutes. Later builds recompile only changed
files.

### Build from STM32CubeIDE

| Configuration | Preset | Output folder |
|---|---|---|
| `release` | `release` | `build/release/` |
| `debug_touchbypass` | `dumb` | `build/dumb/` |

CubeIDE and `build.sh` share these folders. A build from one is reused by the
other.

### Build from WSL (not being updated or checked for now since the flow is on Windows mostly)

```shell
./build-wsl.sh [--dumb] [--clean]
```

Output goes to `build/wsl-release/` or `build/wsl-dumb/`. WSL needs
`gcc-arm-none-eabi`, CMake and Make. WSL keeps separate folders because its
CMake cache stores Linux paths.

### The mbedtls patch rule

The build copies mbedtls into `canokey-core/canokey-crypto/patched/` and runs
`patch` on it to add Ed25519 support. CMake never checks the result.

- `build.sh` deletes `patched/` before every configure, then checks that the
  patch applied. It stops if the patch is missing. **Do not remove this
  check.** Without the patch, the firmware still compiles and runs, then fails
  when OpenPGP uses an Ed25519 key. The failure looks like a firmware bug.
- A configure that `build.sh` did not start reuses the old `patched/` folder.
  The patch then fails on files that are already patched, with no error.
  Configure through `./build.sh --clean`, then build from either place.

### Adding or removing a source file

CMake lists the files in `Src/` only during configure. After you add or remove
a file, run `./build.sh --clean` (and `./build.sh --dumb --clean`) once.

### Flash budget

The linker script gives the firmware 190 KiB (194,560 bytes). The last 66 KiB
of Flash holds littlefs storage. A Release build uses about 181,700 bytes, or
93%. Read the size line after every build.

### Build options

| Option | Default | Effect |
|---|---|---|
| `-DENABLE_DEBUG_OUTPUT=ON` | ON | Debug messages on USART2 (PA2/PA15). Also enables the UART touch emulator: send `T` for a short touch, `L` for a long touch. |
| `-DENABLE_DUMB_DONGLE=ON` | OFF | **Removes all user-presence checks.** Development only. Set by the `dumb` preset. |

`ENABLE_DUMB_DONGLE` does more than skip the touch wait. It also makes
`strong_user_presence_test()` succeed with no user action, and that function
guards sensitive admin operations. Any test run with it on proves nothing
about user presence. It must be off in any build presented as the real
implementation.

On a NUCLEO-L432KC board, which has no touch sensor, prefer the UART touch
emulator above. It exercises the real presence path.

### Expected linker warning

`canokey has a LOAD segment with RWX permissions` comes from the linker script
and does not stop the build.

---

## Attestation Provisioning (old, may delete later. Instead, read the new one involves mass-production.py)

This section describes how to provision the attestation key and certificate to the CanoKey STM32 device after flashing the firmware.

### File Locations

Place the provisioning files in `canokey-stm32/utils/`, alongside `device-config-init.sh`.

The default mode of `provision_attestation.py` reads the demo key and certificate directly from `device-config-init.sh`, so you do not need to copy the long hexadecimal values manually. This also makes it clear which values correspond to the demo identity.

Create the Python virtual environment at the project root and exclude it from version control.

```text
canokey-stm32/
├── .venv/
├── .gitignore
└── utils/
    ├── device-config-init.sh
    ├── provision_attestation.py
    └── requirements.txt
```

Ensure `.gitignore` contains:

```gitignore
.venv/
```

### Step 0: One-Time Setup

Run these commands in **PowerShell from the project root**.

1. **Install Python 3.** Download it from [python.org](https://www.python.org/downloads/) and enable **Add python.exe to PATH** during installation.

   Verify the installation:

   ```powershell
   python --version
   ```

2. **Create the virtual environment.**

   ```powershell
   python -m venv .venv
   ```

3. **Activate the virtual environment.**

   ```powershell
   .venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks script execution, run the following command once:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```

   Alternatively, use Command Prompt and activate the environment with:

   ```bat
   .venv\Scripts\activate.bat
   ```

4. **Install the required packages.**

   ```powershell
   pip install -r utils\requirements.txt
   ```

   If `pyscard` fails to build, first upgrade `pip` and retry:

   ```powershell
   python -m pip install --upgrade pip
   pip install -r utils\requirements.txt
   ```

   If the build still fails, a missing C++ build toolchain may be the cause.

**For subsequent sessions, only activate the existing virtual environment.**

### Step 1: Flash the Firmware

Build and flash the firmware using STM32CubeIDE.

Make sure the firmware is built with `ENABLE_DUMB_DONGLE` enabled, since the device does not yet have a touch sensor. Use the `debug_touchbypass` configuration in STM32CubeIDE, or `./build.sh --dumb`.

### Step 2: Connect the Device

Connect the token's **USB interface to the PC**, not just the ST-LINK debugging interface.

After connecting, Windows should enumerate the device again. Open Device Manager and verify that it appears as a smart card reader. A HID device should also appear for FIDO functionality.

### Step 3: Detect the Smart Card Reader

Open a terminal and navigate to the utilities directory:

```powershell
cd utils
```

Activate the virtual environment if it is not already active, then list the available readers:

```powershell
python provision_attestation.py --list
```

The output should include a reader whose name contains `Canokeys`.

If no readers are listed, check the following:

- The token is connected through its own USB interface.
- The device appears in Windows Device Manager.
- The Windows **Smart Card** service is running.

### Step 4: Provision the Attestation Data

Run the provisioning script in its default mode:

```powershell
python provision_attestation.py
```

The script should report `[OK]` for the following operations:

- Selecting the applet
- Verifying the PIN
- Writing the serial number
- Writing the attestation key
- Writing the attestation certificate

The NFC configuration operations may report `WARN` with status word `6F00`. This is expected when the NFC chip is not present, consistent with the original provisioning log.

### Step 5: Verify the Device

Test the token on a WebAuthn-compatible website, such as [webAuthn.me](https://webauthn.me/) or GitHub's security settings.

Confirm that the device can be detected and used for authentication.

### Using Your Own Key and Certificate

After generating your own `dev.key` and `dev.der` files using the OpenSSL commands in Git Bash, provision them with file mode:

```powershell
python provision_attestation.py --mode files --key dev.key --cert dev.der
```

Run this command from the `utils/` directory with the virtual environment activated. Generate the certificate in DER format as required by the script.

### Troubleshooting and Notes

- **Certificate write failures:** Writing the certificate uses a long, extended-length APDU command. Whether the Windows CCID driver passes this command through successfully cannot be determined in advance. If the operation fails, the script prints the error and stops. Keep the full error message for debugging.
- **Provisioning after flashing:** Re-run the provisioning script after any firmware flash that erases or overwrites the filesystem region containing the attestation data.
- **Demo identity:** Default mode provisions CanoKey's demo identity. This is suitable in the time being, but replace it with own identity before the final demonstration or deployment.
- **NFC warnings:** The `6F00` warnings from NFC configuration are expected when the NFC chip is absent; they do not necessarily indicate that attestation provisioning has failed.

---

## Attestation provisioning and basic tests

Background and the old/new identity comparison are in the provisioning report. This section covers only how to run the scripts and what not to break.

### Files (folder `utils`)

- `mass-production.py`: from the original CanoKey repo. Creates the CA (`--gen-ca`), generates a device key and certificate with OpenSSL, and writes serial, key, and certificate to the token through the smart-card reader.
- `attestation-ca-cert.cnf`, `attestation-device-cert.cnf`: identity settings (CA name, device CN/O/C, AAGUID). The AAGUID here must match `ctap.c`.
- `fido_basic_tests.py`: basic FIDO2 and U2F tests (registration, attestation, authentication, error cases, counters, persistence, repeat with timing).

### Setup (Windows)

- Python 3, OpenSSL on the PATH, then in a venv: `pip install fido2 cryptography pyscard`
- Use an administrator terminal for the default HID transport. `--transport pcsc` works without it.
- Make sure nothing else holds the token (for example `usbipd`; run `usbipd unbind` if it was shared).

### Provision once

1. Flash the firmware.
2. Create the CA once: `python mass-production.py --gen-ca`
3. Run `python mass-production.py`, enter an 8-digit hex serial, press Enter. When it reports "Successfully initialized", stop it with Ctrl-C (it loops and asks for the next serial).

### Test

```
python fido_basic_tests.py --ca ca.pem --expect-aaguid <AAGUID> --expect-subject "O=<your O>" --save-cert device_cert.pem --report <name>.json
```

Other useful options: `--suite fido2|u2f`, `--save-state state.json` then re-plug then `--load-state state.json`, `--repeat N`, `--transport pcsc`. The suite should end with all checks passed.

### Rules

- **Do not remove the key and certificate patterns from `.gitignore`** (`*.pem`, `*.key`, `*.der`, `*.csr`, `ca.srl`, state and report files). `ca.key` and `dev.key` are private keys and must never be committed. If one is pushed by mistake, treat it as compromised and generate a new set.
- **Generate once, then test.** Every run of `mass-production.py` creates a new `dev.key`, `dev.pem`, and `dev.der`, even when writing to the token fails. A repeated or failed run leaves files that no longer match what is on the token.
- **Do not run `--gen-ca` again.** It overwrites `ca.key` and `ca.pem`, and the certificate on the token would no longer chain to the CA.
- **Do not wipe or re-provision the token without a reason.** The serial can only be set once per token. Redo the whole procedure (chip erase, flash, `--gen-ca`, provision, test) only when starting over on purpose, and back up the old files first.
- Keep the backup of `ca.key` private. It is needed to provision more tokens under the same CA.

### Known temporary deviations

- The build skips the user-presence check (`DUMB_DONGLE`, plus two touch checks in `u2f.c` wrapped by the same macro) because there is no touch sensor yet. Remove this when the sensor is integrated.
- The default admin PIN from the repo scripts is still in use.

## Hardware

This CanoKey-STM32 implementation is based on STM32L432KC MCU, which features a Cortex-M4 processor, 256KiB Flash, 64 KiB SRAM, and a full-speed USB controller. The linker script gives the firmware the first 190 KiB of Flash and littlefs the last 66 KiB.

### CanoKey NFC-A

This official hardware design features a USB Type-A plug, NFC antenna and touch sensing. It's an open-source hardware design. Schematics and PCB design files are published at [canokey-hardware](https://github.com/canokeys/canokey-hardware).

### NUCLEO-L432KC (Development Board)
For demonstration purposes, you may run this project on the [NUCLEO-L432KC](https://os.mbed.com/platforms/ST-Nucleo-L432KC/) development board with the following hardware connection:

- D2 (PA12) <-> USB D+
- D10 (PA11) <-> USB D-
- D9 (PA8) <-> Button's SIG/IO
- GND <-> USB GND

Then connect the micro USB on NUCLEO to PC for powering and firmware downloading.

![wiring](doc/wiring.jpg)

**The micro USB port on board connects to ST-LINK. Do not confuse it with USB signal pins of MCU.**

The NFC and touch sensing functions are unavailable on NUCLEO board.

## Build and test
### Build the Firmware

Upstream builds on Linux with plain CMake and git submodules. This fork has
no submodules. Use **Building this fork** above. On Linux or WSL, use
`./build-wsl.sh`.

Then download the firmware file `canokey.bin` to the STM32 with flash programming tools (e.g., ST-Link Utility if you use the NUCLEO-L432KC, or the [dfu-util](https://github.com/z4yx/dfu-util), or the [WebDFU](https://dfu.canokeys.org)).

### Initialize and Test

Prerequisites:

- Linux OS with pcscd, pcsc_scan and scriptor installed

Connect the CanoKey to PC, an USB CCID device should show up. The `pcsc_scan` command should be able to detect a smart card:

```shell
$ pcsc_scan
Using reader plug'n play mechanism
Scanning present readers...
0: Canokeys [OpenPGP PIV OATH] (00000000) 00 00
 
Sat Jan 22 20:26:49 2022
 Reader 0: Canokeys [OpenPGP PIV OATH] (00000000) 00 00
  Event number: 0
  Card state: Card inserted, 
  ATR: 3B F7 11 00 00 81 31 FE 65 43 61 6E 6F 6B 65 79 99

ATR: 3B F7 11 00 00 81 31 FE 65 43 61 6E 6F 6B 65 79 99
+ TS = 3B --> Direct Convention
+ T0 = F7, Y(1): 1111, K: 7 (historical bytes)
  TA(1) = 11 --> Fi=372, Di=1, 372 cycles/ETU
    10752 bits/s at 4 MHz, fMax for Fi = 5 MHz => 13440 bits/s
  TB(1) = 00 --> VPP is not electrically connected
  TC(1) = 00 --> Extra guard time: 0
  TD(1) = 81 --> Y(i+1) = 1000, Protocol T = 1 
-----
  TD(2) = 31 --> Y(i+1) = 0011, Protocol T = 1 
-----
  TA(3) = FE --> IFSC: 254
  TB(3) = 65 --> Block Waiting Integer: 6 - Character Waiting Integer: 5
+ Historical bytes: 43 61 6E 6F 6B 65 79
  Category indicator byte: 43 (proprietary format)
+ TCK = 99 (correct checksum)

Possibly identified card (using /home/zhang/.cache/smartcard_list.txt):
3B F7 11 00 00 81 31 FE 65 43 61 6E 6F 6B 65 79 99
        Canokey (Other)
        http://canokeys.org/
```

Then, initialize the CanoKey by running `device-config-init.sh`. This script will login as admin with default PIN `123456`, set device serial number to current Unix timestamp, configure the NFC AFE chip (if presents), then write an attestation certificate used by FIDO. Refer to [admin doc](https://doc.canokeys.org/development/protocols/admin/) if you want to customize these steps.

```shell
$ cd utils
$ ./device-config-init.sh 'Canokeys [OpenPGP PIV OATH] (00000000) 00 00'
Reader name: Canokeys [OpenPGP PIV OATH] (00000000) 00 00
Using given card reader: Canokeys [OpenPGP PIV OATH] (00000000) 00 00
Using T=1 protocol
Reading commands from STDIN
> 00 A4 04 00 05 F0 00 00 00 00 
< 90 00 : Normal processing.
> 00 20 00 00 06 31 32 33 34 35 36 
< 90 00 : Normal processing.
> 00 FF 01 01 09 03 B0 05 72 03 00 B3 99 00 
< 6F 00 : No precise diagnosis.
> 00 FF 01 01 03 03 91 00 
< 90 00 : Normal processing.
> 00 FF 01 01 06 03 A0 44 00 04 20 
< 6F 00 : No precise diagnosis.
> 00 30 00 00 04 61 eb fc 55
< 90 00 : Normal processing.
> 00 01 00 00 20 cc d3 ee 4d ea 2a 3c ca d8 ce 3d 6a 47 f5 45 9c 80 79 7a d9 15 d6 f4 62 8b 5d 36 ef f2 76 d6 87
< 90 00 : Normal processing.
> 00 02 00 00 00 02 7b 30 82 02 77 30 82 01 5f a0 03 02 01 02 02 01 0d 30 0d 06 09 2a 86 48 86 f7 0d 01 01 0b 05 00 30 31 31 2f 30 2d 06 03 55 04 03 0c 26 43 61 6e 6f 4b 65 79 73 20 46 49 44 4f 20 41 74 74 65 73 74 61 74 69 6f 6e 20 52 6f 6f 74 20 43 41 20 4e 6f 2e 31 30 1e 17 0d 32 30 30 37 31 35 30 31 35 35 30 30 5a 17 0d 33 30 30 34 31 34 30 31 35 35 30 30 5a 30 66 31 20 30 1e 06 03 55 04 03 0c 17 43 61 6e 6f 4b 65 79 20 53 65 72 69 61 6c 20 30 30 31 31 34 35 31 34 31 22 30 20 06 03 55 04 0b 0c 19 41 75 74 68 65 6e 74 69 63 61 74 6f 72 20 41 74 74 65 73 74 61 74 69 6f 6e 31 11 30 0f 06 03 55 04 0a 0c 08 43 61 6e 6f 4b 65 79 73 31 0b 30 09 06 03 55 04 06 13 02 43 4e 30 59 30 13 06 07 2a 86 48 ce 3d 02 01 06 08 2a 86 48 ce 3d 03 01 07 03 42 00 04 06 5c 77 8f 90 f3 5b 30 fc 64 c0 ff db 6a ea 64 bb c7 bd c5 63 89 01 60 96 c2 6d ac 83 cf 54 63 47 07 d0 57 72 e2 55 06 4a 55 c4 00 c7 d3 67 32 4a b6 26 82 e3 58 22 06 1e b9 9a 52 2c 97 54 99 a3 30 30 2e 30 09 06 03 55 1d 13 04 02 30 00 30 21 06 0b 2b 06 01 04 01 82 e5 1c 01 01 04 04 12 00 00 24 4e b2 9e e0 90 4e 49 81 fe 1f 20 f8 d3 b8 f4 30 0d 06 09 2a 86 48 86 f7 0d 01 01 0b 05 00 03 82 01 01 00 40 e1 20 47 e0 53 70 85 8c 1b db 55 db a6 8b 1e 4c a3 9a c6 e4 54 b5 d9 e9 35 65 04 7a c8 0a 3e 9a 9f 61 79 ec 86 d4 e5 87 20 a3 4b 1c 60 21 98 71 a4 6d c4 a4 5a 22 bd f4 aa c4 0a c4 b1 c3 5d ad 4c 1f 52 a0 ec 22 0c 53 38 54 57 55 2b 83 a6 71 9a ad 1d 03 1e a6 30 87 f7 17 d1 53 86 96 88 17 6d 14 4e 9e d5 b9 f2 50 38 5a 86 c6 75 50 fa 42 f9 1d ec 3d 03 35 13 d4 fc 20 fc 44 e4 86 cd a2 21 99 a6 1b 42 23 fe 56 36 6b 2c ed 45 39 fc 47 32 bb 25 92 08 fb 0f e6 c3 2f 14 3c 87 af f5 11 36 3a fc 5a 62 19 dd b3 b6 e4 b7 88 e3 7f 31 b6 a3 8a 24 79 10 1b 16 e0 ec 87 23 0c 48 b4 33 2a 9b 8c 78 fd 1e 91 fe 45 e6 eb 32 22 eb 91 72 0d e5 f2 1f 52 52 bf e7 5a 61 7b f7 15 c4 4b 01 48 8b 40 35 4e 39 8c 80 5c a7 99 df c6 4c 27 75 43 cd 1f 96 8d a1 f2 2c 9e a5 d1 ea 87 41 64 02
< 90 00 : Normal processing.
```

After initialization, you are free to use CanoKey with applications, such as:

- GPG, e.g. `gpg --card-status`
- SSH with pkcs11, e.g. `ssh -I /usr/lib/x86_64-linux-gnu/opensc-pkcs11.so user@host`
- piv-tool
- Websites with U2F enabled, e.g., https://github.com/settings/security
- Websites with WebAuthn enabled, e.g., https://webauthn.me/
- CanoKey Web Console: https://console.canokeys.org/

### Internals

The hardware-independent code (including applets, storage, cryptography and USB stack) is in `canokey-core/`. It is a copy of upstream [canokey-core](https://github.com/canokeys/canokey-core), tracked as normal files.

Major hardware-dependent components in this repo:

- `Drivers`: STM32 HAL Drivers
- `Src/device.c`: Hardware operations called by canokey-core
- `Src/lfs_init.c`: Flash operations used by file system
- `Src/main.c`: Hardware initialization
- `Src/usb.c`: USB interface
- `Src/retarget.c`: Glue logic between printf and UART
- `Src/syscalls.c`: newlib system call stubs
- `Src/admin_vendor.c`: Vendor-specific commands implementation

## Documentation

Check out our official [documentation](https://doc.canokeys.org).

## License

All software, unless otherwise noted, is licensed under Apache 2.0.

Unless you explicitly state, otherwise, any contribution intentionally submitted for inclusion in the work by you, as defined in the Apache-2.0 license without any additional terms or conditions.

All hardware, unless otherwise noted, is dual licensed under CERN and CC-BY-SA. You may use CanoKey hardware under the terms of either the CERN 1.2 license or CC-BY-SA 4.0 license.

All documentation, unless otherwise noted, is licensed under CC-BY-SA. You may use CanoKey documentation under the terms of the CC-BY-SA 4.0 license

[![FOSSA Status](https://app.fossa.com/api/projects/git%2Bgithub.com%2Fcanokeys%2Fcanokey-stm32.svg?type=large)](https://app.fossa.com/projects/git%2Bgithub.com%2Fcanokeys%2Fcanokey-stm32?ref=badge_large)
