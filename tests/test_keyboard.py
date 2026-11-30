"""The matrix keyboard: the start, the key window and the shell.

QEMU has no model of the TCA8418, so the start finds no chip and every
key comes from a "kbd <key> <1|0>" line on the maintenance port. The
line goes through the real layout and the keymap. Lines that must keep
a guest-time gap go out in one write with a "wait <ms>" line between
them, so no check depends on host timing.
"""

import time

from retros import (EMPTY_SD_SLOT, KBD, KEY_WINDOW, KEY_WINDOW_END, PRIMARY, PROMPT, READY,
                    SHELL_OPEN, TIMEOUT, bios_order, booted, card, events, kbd_lines, kbd_type,
                    one, open_shell, sh, stage2_checks)

WINDOW_MS = 3000
CFG = f"[bios]\ndelay_ms = {WINDOW_MS}\nbeep = off\n".encode()


def kbd_cmd(vm, keys):
    """Types `keys` on the keyboard and waits for the next shell_cmd marker."""
    before = len(events(vm, "shell_cmd"))
    kbd_type(vm, keys)
    deadline = time.monotonic() + TIMEOUT
    while len(events(vm, "shell_cmd")) <= before:
        assert time.monotonic() < deadline, f"no shell_cmd for {keys!r}\n{vm.serial}"
        time.sleep(0.05)
    return events(vm, "shell_cmd")[before]


def held(key, ms=800):
    """The lines that hold `key` down for `ms` of guest time."""
    return [f"kbd {KBD[key]} 1", f"wait {ms}", f"kbd {KBD[key]} 0"]


def keyboard_posts(vm):
    return [m for m in events(vm, "post") if m["name"] == "keyboard"]


def test_keyboard_absent_and_the_boot_goes_on(board, bios_image, stage2, need_mtools, tmp_path):
    with booted(bios_image, board, card(tmp_path, {PRIMARY: stage2})) as vm:
        vm.wait_for(READY, timeout=TIMEOUT)
        k = one(vm, "keyboard")
        assert (k["result"], k["rc"], k["attach"], k["i2c"]) == ("absent", "-8", "-41", "0"), k
        assert int(k["ms"]) < 1000, k
        [p] = keyboard_posts(vm)
        assert (p["result"], p["rc"], p["attach"], p["status"]) == \
            ("absent", "-8", "-41", "absent"), p
        stage2_checks(vm)


def test_a_keyboard_key_opens_the_shell(board, bios_image, stage2, need_mtools, tmp_path):
    with booted(bios_image, board, card(tmp_path, {PRIMARY: stage2}, cfg=CFG)) as vm:
        vm.wait_for(KEY_WINDOW, timeout=TIMEOUT)
        kbd_type(vm, ["SPACE"])
        shell = open_shell(vm)
        assert (shell["reason"], shell["available"]) == ("key", "1")
        assert one(vm, "shell_request")["source"] == "keyboard"
        assert one(vm, "key_window_end")["key"] == "1"
        kbd_type(vm, list("continue"))
        # RETURN goes on with the boot, and the BIOS may jump before it
        # answers a later line. So the press goes alone and nothing waits
        # for its reply.
        vm.send(f"kbd {KBD['RETURN']} 1\n", port=1)
        vm.wait_for(READY, timeout=TIMEOUT)
        m = one(vm, "shell_cmd")
        assert (m["name"], m["rc"]) == ("continue", "0"), m
        stage2_checks(vm)


def test_a_modifier_alone_opens_nothing(board, bios_image, stage2, need_mtools, tmp_path):
    with booted(bios_image, board, card(tmp_path, {PRIMARY: stage2}, cfg=CFG)) as vm:
        vm.wait_for(KEY_WINDOW, timeout=TIMEOUT)
        lines = []
        for key in ("SHIFT", "CTRL", "LOCK", "ALT"):
            lines += [f"kbd {KBD[key]} 1", f"kbd {KBD[key]} 0"]
        lines += [f"kbd {KBD['ALT']} 1", f"kbd {KBD['a']} 1", f"kbd {KBD['a']} 0",
                  f"kbd {KBD['ALT']} 0"]
        assert kbd_lines(vm, lines) == ["ok"] * len(lines), vm.serial2
        assert not events(vm, "key_window_end"), vm.serial
        vm.wait_for(KEY_WINDOW_END, timeout=TIMEOUT)
        assert one(vm, "key_window_end")["key"] == "0"
        assert not events(vm, "shell_request")
        vm.wait_for(READY, timeout=TIMEOUT)


def test_a_command_typed_on_the_keyboard(board, bios_image, need_mtools, tmp_path):
    with booted(bios_image, board, card(tmp_path, {})) as vm:
        open_shell(vm)
        m = kbd_cmd(vm, list("help") + ["RETURN"])
        assert (m["name"], m["rc"]) == ("help", "0"), m
        # ESC erases like BACK.
        m = kbd_cmd(vm, list("helx") + ["ESC", "p", "RETURN"])
        assert (m["name"], m["rc"]) == ("help", "0"), m
        m = kbd_cmd(vm, list("infx") + ["BACK", "o", "RETURN"])
        assert (m["name"], m["rc"]) == ("info", "0"), m
        # ALT with I is UP: the last line again.
        before = len(events(vm, "shell_cmd"))
        lines = [f"kbd {KBD['ALT']} 1", f"kbd {KBD['i']} 1", f"kbd {KBD['i']} 0",
                 f"kbd {KBD['ALT']} 0", f"kbd {KBD['RETURN']} 1", f"kbd {KBD['RETURN']} 0"]
        assert kbd_lines(vm, lines) == ["ok"] * len(lines), vm.serial2
        deadline = time.monotonic() + TIMEOUT
        while len(events(vm, "shell_cmd")) <= before:
            assert time.monotonic() < deadline, vm.serial
            time.sleep(0.05)
        m = events(vm, "shell_cmd")[before]
        assert (m["name"], m["rc"]) == ("info", "0"), m


def typed_line(vm, start):
    """The echo of one command line typed after serial offset `start`."""
    return vm.serial[start:].split("\n", 1)[0].removeprefix(PROMPT).removesuffix("\r")


def test_a_held_key_types_once(board, bios_image, need_mtools, tmp_path):
    with booted(bios_image, board, card(tmp_path, {})) as vm:
        open_shell(vm)
        sh(vm, "CLS")
        start = len(vm.serial)
        assert kbd_lines(vm, held("a")) == ["ok"] * 3, vm.serial2
        kbd_cmd(vm, ["RETURN"])
        assert typed_line(vm, start) == "a", repr(vm.serial[start:])
        start = len(vm.serial)
        kbd_type(vm, ["b", "c"])
        assert kbd_lines(vm, held("BACK")) == ["ok"] * 3, vm.serial2
        kbd_cmd(vm, ["RETURN"])
        typed = typed_line(vm, start)
        # The shell drops repeats: a held BACK erases one character.
        assert typed == "bc\b \b", repr(typed)


def test_a_key_line_types_nothing(board, bios_image, need_mtools, tmp_path):
    with booted(bios_image, board, card(tmp_path, {})) as vm:
        open_shell(vm)
        before = len(events(vm, "shell_cmd"))
        assert vm.script("char h", timeout=TIMEOUT).status == "ok"
        assert vm.script("key select", timeout=TIMEOUT).status == "ok"
        m = kbd_cmd(vm, list("info") + ["RETURN"])
        cmds = events(vm, "shell_cmd")[before:]
        assert [c["name"] for c in cmds] == ["info"], cmds
        assert m["rc"] == "0", m


def test_the_shell_with_no_card(board, bios_image, need_mtools):
    with booted(bios_image, board, extra_args=EMPTY_SD_SLOT) as vm:
        shell = open_shell(vm)
        assert shell["reason"] == "io", shell
        m = kbd_cmd(vm, list("vol") + ["RETURN"])
        assert (m["name"], m["rc"]) == ("vol", "io"), m


def test_the_shell_after_a_failed_memory_test(board, fault_image, need_mtools, tmp_path):
    with booted(fault_image("memtest"), board, card(tmp_path, {})) as vm:
        open_shell(vm)
        [p] = keyboard_posts(vm)
        assert (p["result"], p["after"]) == ("skipped", "memory"), p
        one(vm, "keyboard")
        order = bios_order(vm)
        assert order.index("error") < order.index("keyboard") < order.index("shell"), order
        m = kbd_cmd(vm, list("info") + ["RETURN"])
        assert (m["name"], m["rc"]) == ("info", "0"), m


def test_post_in_the_shell_starts_nothing(board, bios_image, need_mtools, tmp_path):
    with booted(bios_image, board, card(tmp_path, {})) as vm:
        open_shell(vm)
        m, out = sh(vm, "POST")
        assert "  KEYBOARD ABSENT no keyboard chip" in out, out
        one(vm, "keyboard")
        posts = keyboard_posts(vm)
        assert [p["result"] for p in posts] == ["absent", "absent"], posts


def test_diag_input_shows_keyboard_keys(board, bios_image, need_mtools, tmp_path):
    with booted(bios_image, board, card(tmp_path, {})) as vm:
        open_shell(vm)
        vm.send("DIAG INPUT\r")
        vm.wait_for("Q or 10 seconds", timeout=TIMEOUT)
        lines = [f"kbd {KBD['a']} 1", f"kbd {KBD['a']} 0",
                 f"kbd {KBD['ALT']} 1", f"kbd {KBD['i']} 1", f"kbd {KBD['i']} 0",
                 f"kbd {KBD['ALT']} 0"]
        assert kbd_lines(vm, lines) == ["ok"] * len(lines), vm.serial2
        vm.wait_for("KEY  1 up", timeout=TIMEOUT)
        kbd_type(vm, ["q"])
        vm.wait_for("ev=shell_cmd", timeout=TIMEOUT)
        assert "CHAR 0x61 a" in vm.lines() and "KEY  1 up" in vm.lines(), vm.serial
