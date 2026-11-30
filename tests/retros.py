"""Helpers for the RETROS-BIOS target tests."""

import contextlib
import os
import re
import struct
import subprocess
import tempfile
import time
import zlib

from PIL import Image

from harness.boot import boot, parse_markers
from harness.env import minimal_env
from harness.sdimage import make_sd_image

PRIMARY = "/ROBCO/MFBOOT.SYS"
BACKUP = "/ROBCO/MFBOOT.BAK"
CFG = "/ROBCO/BOOT.CFG"
SLOT = 0x00200000
PART_LBA = 2048
MACH = {"raspi0": 0xC42, "raspi1ap": 0xC42, "raspi2b": 0xC43, "raspi3b": 0xC43}
BOOT_FALLBACK = 1 << 0
BOOT_COLD = 1 << 2
TIMEOUT = 60
GOLDEN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden")

# rimg header offsets, IMAGE_FORMAT.md.
OFF_MAGIC = 0x20
OFF_HDR_VERSION = 0x28
OFF_LOAD_ADDR = 0x30
OFF_FILE_SIZE = 0x34
OFF_CRC = 0x3C
OFF_ABI = 0x40

# A short key window keeps the tests that do not need it fast.
FAST_CFG = b"[bios]\ndelay_ms = 0\n"

READY = re.compile(r"@RC stage=stage2 ev=ready\r?\n")
IDLE = re.compile(r"@RC stage=bios ev=idle\r?\n")
KEY_WINDOW = re.compile(r"@RC stage=bios ev=key_window ms=\d+\r?\n")
KEY_WINDOW_END = re.compile(r"@RC stage=bios ev=key_window_end [^\n]*\n")
JUMP = re.compile(r"@RC stage=bios ev=jump [^\n]*\n")


def events(vm, name, stage="bios"):
    return [m for m in vm.markers() if m.get("stage") == stage and m.get("ev") == name]


def one(vm, name, stage="bios"):
    found = events(vm, name, stage)
    assert len(found) == 1, f"{stage} {name}: {len(found)} found\n{vm.serial}"
    return found[0]


def card(tmp_path, files, cfg=FAST_CFG, name="sd.img"):
    """An SD card image with `files` ({"/ROBCO/X": bytes}) and BOOT.CFG (None: none)."""
    content = {k.lstrip("/"): v for k, v in files.items()}
    if cfg is not None:
        content[CFG.lstrip("/")] = cfg
    if not content:
        content["ROBCO/"] = b""
    sd = tmp_path / name
    make_sd_image(sd, 16, content)
    return sd


def mbr_card(tmp_path, slots, mib=16, name="mbr.img"):
    """A card with up to four MBR entries, written here rather than by mksdimage.sh.

    `slots` has one item per MBR slot: None for an empty slot, or
    (type, start_lba, sectors, files). For a FAT type, `files` is a dict
    as in card() and the volume is formatted with mtools at its offset. A
    path ending in "/" makes a folder.
    For any other type, `files` is None and the blocks are filled with 0xA5.
    """
    sd = tmp_path / name
    entries = b""
    for slot in list(slots) + [None] * (4 - len(slots)):
        if slot is None:
            entries += bytes(16)
        else:
            ptype, lba, sectors, _ = slot
            entries += struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", ptype, b"\xfe\xff\xff",
                                   lba, sectors)
    with open(sd, "wb") as f:
        f.write(bytes(446) + entries + b"\x55\xaa")
        f.truncate(mib << 20)
    env = minimal_env(MTOOLS_SKIP_CHECK="1")

    def mt(*args):
        subprocess.run(list(args), check=True, env=env, capture_output=True)

    for i, slot in enumerate(slots):
        if slot is None:
            continue
        _, lba, sectors, files = slot
        if files is None:
            with open(sd, "r+b") as f:
                f.seek(lba * 512)
                f.write(b"\xa5" * (sectors * 512))
            continue
        img = f"{sd}@@{lba * 512}"
        mt("mformat", "-i", img, "-c", "1", "-v", f"VOL{i}", "-T", str(sectors), "-h", "64",
           "-s", "32", "-H", str(lba), "::")
        made = set()
        with tempfile.TemporaryDirectory(prefix="mbrcard") as tmp:
            for j, (path, data) in enumerate(sorted(files.items())):
                parts = [p for p in path.split("/") if p]
                if path.endswith("/"):  # a folder, not a file
                    parts.append("")
                for k in range(1, len(parts)):
                    d = "/".join(parts[:k])
                    if d not in made:
                        mt("mmd", "-i", img, "::" + d)
                        made.add(d)
                if not parts[-1]:
                    continue
                src = os.path.join(tmp, f"f{j}")
                with open(src, "wb") as fh:
                    fh.write(data)
                mt("mcopy", "-i", img, src, "::" + "/".join(parts))
    return sd


def break_chain(sd, path, lba=PART_LBA):
    """Damages a FAT12 or FAT16 card: the first cluster of `path` links to a free cluster.

    `path` is "/DIR/NAME" in 8.3 upper case. Every FAT copy gets the same
    change, so the chain of that file or folder breaks after its first
    cluster, as on a card whose FAT was half written.
    """
    with open(sd, "r+b") as f:
        f.seek(lba * 512)
        bs = f.read(512)
        bps, spc = struct.unpack_from("<HB", bs, 11)
        rsvd, nfats, root_ents, tot16 = struct.unpack_from("<HBHH", bs, 14)
        fat_sz = struct.unpack_from("<H", bs, 22)[0]
        tot = tot16 or struct.unpack_from("<I", bs, 32)[0]
        assert fat_sz != 0, "FAT32 is not handled here"
        root = rsvd + nfats * fat_sz
        data = root + (root_ents * 32 + bps - 1) // bps
        fat12 = (tot - data) // spc < 4085

        def read_fat(cl):
            f.seek((lba + rsvd) * bps + (cl * 3 // 2 if fat12 else cl * 2))
            v = struct.unpack("<H", f.read(2))[0]
            if fat12:
                v = v >> 4 if cl & 1 else v & 0xFFF
            return v

        def write_fat(cl, value):
            for i in range(nfats):
                off = (lba + rsvd + i * fat_sz) * bps + (cl * 3 // 2 if fat12 else cl * 2)
                f.seek(off)
                old = struct.unpack("<H", f.read(2))[0]
                if fat12:
                    keep = old & (0x000F if cl & 1 else 0xF000)
                    value12 = (value << 4) if cl & 1 else value
                    new = keep | value12
                else:
                    new = value
                f.seek(off)
                f.write(struct.pack("<H", new))

        def entries(cl):
            """Directory entries of the folder at cluster cl, or the root for 0."""
            if cl == 0:
                f.seek((lba + root) * bps)
                yield from (f.read(32) for _ in range(root_ents))
                return
            while 2 <= cl < (0xFF8 if fat12 else 0xFFF8):
                f.seek((lba + data + (cl - 2) * spc) * bps)
                for _ in range(spc * bps // 32):
                    yield f.read(32)
                cl = read_fat(cl)

        cl = 0
        for name in [p for p in path.split("/") if p]:
            base, _, ext = name.partition(".")
            want = base.ljust(8).encode() + ext.ljust(3).encode()
            found = [e for e in entries(cl) if e[:11] == want and not e[11] & 0x08]
            assert found, f"{name} not found on {sd}"
            cl = struct.unpack_from("<H", found[0], 26)[0]
        assert 2 <= read_fat(cl) < (0xFF8 if fat12 else 0xFFF8), f"{path} has one cluster"
        write_fat(cl, 0)


def reseal(data):
    data = bytearray(data)
    struct.pack_into("<I", data, OFF_CRC, 0)
    struct.pack_into("<I", data, OFF_CRC, zlib.crc32(data) & 0xFFFFFFFF)
    return bytes(data)


def patched(image, offset, fmt, value, seal=True):
    data = bytearray(image)
    struct.pack_into(fmt, data, offset, value)
    return reseal(data) if seal else bytes(data)


def header(image):
    return (struct.unpack_from("<I", image, OFF_FILE_SIZE)[0],
            struct.unpack_from("<I", image, OFF_CRC)[0])


@contextlib.contextmanager
def booted(bios_image, board, sd=None, extra_args=None):
    """Boots the BIOS with the maintenance port on serial 2."""
    with boot(bios_image, board, sd=sd, serial2=True, extra_args=extra_args) as vm:
        yield vm


SHELL_BANNER = "RETROS emergency shell. Type HELP for the commands."
SHELL_OPEN = re.compile(r"@RC stage=bios ev=shell [^\n]*available=1[^\n]*\n")
PROMPT = "RETROS> "
# QEMU's ds1338 model on the BSC1 bus, as RobCo-Core's test_rtc.py adds it.
RTC_DEVICE = ["-device", "ds1338,bus=i2c-bus.1,address=0x68"]


# QEMU names the first SD drive sd0. Without a card, this adds an empty slot.
EMPTY_SD_SLOT = ["-drive", "if=sd,id=sd0"]


def insert_card(vm, sd):
    """Puts the card image `sd` in the slot, in place of any card there."""
    vm.qmp.execute("blockdev-change-medium", device="sd0", filename=str(sd), format="raw")


def eject_card(vm):
    vm.qmp.execute("eject", device="sd0", force=True)


def open_shell(vm, paging=False):
    """Waits for the shell, then turns the pager off unless paging is True."""
    vm.wait_for(SHELL_OPEN, timeout=TIMEOUT)
    if not paging:
        reply = vm.script("paging off", timeout=TIMEOUT)
        assert reply.status == "ok", reply
    return one(vm, "shell")


def sh(vm, line, timeout=TIMEOUT):
    """Types one line on the console, as a person would, and waits for its shell_cmd marker.

    Returns (marker, output lines). The output lines are the PL011 text
    after the echoed line, markers left out.
    """
    before = len(events(vm, "shell_cmd"))
    start = len(vm.serial)
    vm.send(line + "\r")
    deadline = time.monotonic() + timeout
    while len(events(vm, "shell_cmd")) <= before:
        if time.monotonic() > deadline:
            raise AssertionError(f"no shell_cmd for {line!r}\n{vm.serial[start:]}")
        time.sleep(0.05)
    marker = events(vm, "shell_cmd")[before]
    text = vm.serial[start:]
    lines = text.replace("\r", "").split("\n")
    out = []
    for ln in lines[1:]:
        if "ev=shell_cmd" in ln:
            break
        if not ln.startswith("@RC "):
            out.append(ln)
    return marker, out


def bios_order(vm):
    return [m["ev"] for m in vm.markers() if m.get("stage") == "bios"]


def dump(vm):
    """The screen text from the maintenance port: (header marker, rows)."""
    reply = vm.script("dump", timeout=TIMEOUT)
    assert reply.status == "ok", reply
    head = parse_markers(reply.lines[0] + "\n")[0]
    rows = [line[1:] for line in reply.lines if line.startswith("|")]
    return head, rows


def state(vm):
    reply = vm.script("state", timeout=TIMEOUT)
    assert reply.status == "ok" and len(reply.lines) == 1, reply
    return dict(field.split("=", 1) for field in reply.lines[0].split())


def screenshot(vm, tmp_path, name="screen"):
    ppm = tmp_path / f"{name}.ppm"
    vm.screendump(ppm)
    with Image.open(ppm) as img:
        return img.convert("RGB")


def check_golden(img, name):
    """Compares with tests/golden/<name>.png. ROBCO_UPDATE_GOLDEN=1 rewrites it."""
    path = os.path.join(GOLDEN_DIR, f"{name}.png")
    if os.environ.get("ROBCO_UPDATE_GOLDEN") == "1":
        os.makedirs(GOLDEN_DIR, exist_ok=True)
        img.save(path)
    with Image.open(path) as golden:
        assert golden.size == img.size, f"size differs from {path}"
        assert golden.convert("RGB").tobytes() == img.tobytes(), f"screen differs from {path}"


# Key numbers of the terminal's matrix keyboard, from RobCo-Core's kbd.md.
# The arrows are ALT with I, J, K and L.
KBD = {
    "a": 22, "b": 36, "c": 34, "d": 24, "e": 14, "f": 25, "h": 27, "i": 19, "j": 28,
    "k": 29, "l": 61, "n": 37, "o": 51, "p": 52, "q": 12, "r": 15, "s": 23, "t": 16,
    "u": 18, "v": 35, "x": 33, " ": 67, "/": 72,
    "SPACE": 67, "RETURN": 64, "BACK": 45, "ESC": 56, "SHIFT": 31, "CTRL": 65,
    "ALT": 66, "LOCK": 21, "STOP": 75, "FN1": 47,
}


def port_replies(vm):
    """Every ok or err line of the maintenance port so far."""
    return [line for line in vm.lines(port=1) if line.startswith(("ok", "err"))]


def kbd_lines(vm, lines):
    """Sends the lines to the maintenance port in one write and returns one reply per line.

    A `wait <ms>` line among them holds the next line for guest time, so
    no check depends on host timing.
    """
    n = len(port_replies(vm))
    vm.send("".join(line + "\n" for line in lines), port=1)
    deadline = time.monotonic() + TIMEOUT
    while len(port_replies(vm)) < n + len(lines):
        assert time.monotonic() < deadline, vm.serial2
        time.sleep(0.02)
    return port_replies(vm)[n:n + len(lines)]


def kbd_type(vm, text):
    """Presses and releases the key of each character of `text`, in one write.

    `text` is a string or a list. In a list, a name in KBD such as
    "RETURN" stands for its key. Asserts that every reply is ok.
    """
    lines = []
    for key in text:
        num = KBD[key if key in KBD else key.lower()]
        lines += [f"kbd {num} 1", f"kbd {num} 0"]
    got = kbd_lines(vm, lines)
    assert got == ["ok"] * len(lines), (got, vm.serial2)


def stage2_checks(vm):
    """The test stage's check results as {name: marker}; asserts every check passed."""
    checks = {m["name"]: m for m in events(vm, "check", "stage2")}
    failed = [n for n, m in checks.items() if m["result"] != "pass"]
    assert not failed, f"failed checks {failed}\n{vm.serial}"
    summary = one(vm, "checks", "stage2")
    assert summary["failed"] == "0" and int(summary["passed"]) == len(checks), vm.serial
    return checks
