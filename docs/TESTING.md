# Testing

`make test` runs everything: host tests, then the target tests on four QEMU boards. Every test can fail.

## Host tests

`make test-host` runs, in this order:

1. `make check-pins`: the CI workflow calls RobCo-Core's reusable workflow at the submodule commit with the image tag from `ci/IMAGE_TAG`, and every RobCo-Core link in the Markdown files points at that commit. It also runs `make check-workflows`, RobCo-Core's guard: no `${{ }}` in a `run:` block, and every `uses:` pinned by a full commit.
2. `tests/host/check_pins_test.sh`: the pin and link checks pass on this tree, fail on a wrong commit, a wrong tag and a stale link, and `check-pins` runs both. The workflow guard passes on this tree, fails on a bad workflow, and runs in the CI goal.
3. `tests/host/sdimage_test.sh`: `make sdimage` puts the expected files on the card, and `STAGE2=` replaces the second stage.
4. `tests/host/test_*.c`, built with `-Werror` and the sanitizers, linked with the pure files:

| Test | Covers |
|---|---|
| `test_bootlines.c` | Every screen line, with numbers at the limits of their types, and the `KEYBOARD` rows |
| `test_settings.c` | Defaults, every key, clamps, bad values, unknown keys, syntax errors |
| `test_post.c` | The memory test on good memory, a stuck data bit, a stuck bit in one word and a shorted address line. The fatal rules and the counts. The timer probe after a failed memory test, and the shell rule for every memory and timer result. The keyboard row for each state of the backend, the result word of the `keyboard` marker, and that the keyboard never stops the boot. |
| `test_shcmd.c` | Every command, every bad form, case, no abbreviations, the 71-character limit and its help line, hex and decimal numbers at their limits, the MEM address rules, the hex dump line, the pager count, the `DIR` listing from a fake folder that ends, overflows or fails partway, and the `DIR` count line with byte totals below and above 2^32, and the input sources the shell reads. No target test checks a total past 4 GiB: that needs a card image over 4 GiB. |
| `test_diagcalc.c` | The default `DIAG MEM` window for each board's memory size and around a framebuffer, the allowed windows, the patterns on good memory and with a stuck bit or a shorted address line, the RNG rule at its edges, the timer ppm with exact inputs, its limit and missed ticks, and the SD speed |
| `test_bootvol.c` | Which MBR entries count as FAT, which one boots, and the release of an earlier volume when the unmount fails |
| `test_boot.c` | Error codes against `rimg_strerror()`, every error line within 79 columns, the boot fields of the boot info |

## Target tests

`make test-target` boots the BIOS in QEMU through RobCo-Core's harness. `BOARD=raspi0` runs one board. The tests build their cards with mtools. Most cards set `delay_ms = 0` to save time. A timeout is not a speed bound: it only stops a test that hangs. Each line of shell output scrolls the screen, about 3 ms in QEMU on a Mac. `TYPE` of a 16 KiB file prints 1025 lines and fits the default 60 s. The CI runner was 20 times slower on raspi3b while the spare cores of that board spun. RobCo-Core's harness now parks them, so the longer per-line timeout is gone.

| File | Covers |
|---|---|
| `test_boot.py` | The happy path: every marker in order, every check of the test stage, the boot text, a golden of the screen after the jump |
| `test_bootvol.py` | Cards with several MBR entries: FAT in slot 1 after a Linux or an empty slot 0, the boot files on the second of two FAT volumes, both volumes with them, and no FAT entry |
| `test_load.py` | The fallback for a corrupt and for a missing primary, each bad image, both files missing, a bad primary and a bad backup, no card, a card with no FAT volume, a golden of the CRC error screen, `reboot` on the maintenance port |
| `test_keys.py` | A key on the console and on the maintenance port opens the shell and `CONTINUE` boots; `shell` on the maintenance port with `delay_ms = 0`; no key |
| `test_shell.py` | Every command and its error paths, the line edge: 71 characters in one row, a bell for the 72nd, backspace at the limit and at column 0, a damaged card whose folder and file chains break after the first cluster, `BOOT` with a good image, a bad one and an explicit path with no fallback, `CONTINUE` refused after a failure, a card-less shell, `REBOOT`, the pager with paging on, a golden of the help screen, a 71-character line and three commands sent in one write |
| `test_diag.py` | `DIAG ALL` on every board, without and with QEMU's `ds1338` clock chip; `DIAG TIMER` accuracy, best of three runs; `DIAG MEM` on a small window, a refused window, and the stuck bit of the memtest fault image; the `VIDEO` pattern pixels; `INPUT` with typed keys |
| `test_cardswap.py` | Card swaps through QMP: a card put in after a boot without a card, pulled out, and put back; a good card in place of one with no FAT volume. Each step runs `POST`, `VOL`, `DIR`, `INFO` or `BOOT`. |
| `test_settings.py` | `BOOT.CFG` settings take effect, the scheme on screen, the clamp, a bad file, a missing file |
| `test_post_faults.py` | A failed memory test and a stopped timer, through fault images: the later probes are skipped and the error shows. A failed memory test still runs the timer probe and opens the shell with a warning. A failed memory test with a stopped timer shows `E16`, halts and never prints the prompt. A stopped timer halts, nothing waits on the timer, the maintenance port answers and refuses `shell`. A shell `POST` that finds the timer stopped halts the same way. A shell `POST` that finds a failed memory test keeps the shell open with the warning. Also checks that the shipped image has no fault hook. |
| `test_keyboard.py` | The matrix keyboard with no chip: the `keyboard` marker and row, a keyboard key opens the shell, a modifier alone opens nothing, commands, erase and history typed on the keyboard, a held key types once, a `key` line types nothing, the shell with no card and after a failed memory test, a shell `POST` starts nothing, `DIAG INPUT` shows keyboard keys |
| `test_env_hygiene.py` | No test copies the host environment |

The bad images are the test stage with header bytes patched, resealed when the case needs a valid CRC.

## The test second stage

`tests/stage2` stands in for MFBootAgent. It prints one `ev=check` marker per check: the registers at entry, the CPU mode, SCTLR, the boot info CRC, the trust rule, the CRC of its own image as loaded, and the boot info fields. Then `ev=bootinfo` with the values and `ev=checks passed=<n> failed=<n>`.

## The timer checks

QEMU shares the host with other runs. When the host stalls, QEMU delivers tick interrupts late, and one timer reading can fall outside the bound. Each test has one job. `test_diag_timer` proves the accuracy: it passes when one of three `DIAG TIMER` runs is inside the bound. The `DIAG ALL` tests prove the table. The timer row must be there with well-formed numbers, and its result must follow from its own ppm and missed ticks under the rule of `src/diagcalc.h`. They do not bound the reading. `test_check_timer_row` checks that rule against sample markers.

## Fault images

QEMU cannot stop its timer, break its RAM or lose a tick interrupt from outside. The tests build the BIOS again under `build/fault_timer`, `build/fault_memtest` and `build/fault_tick` with `EXTRA_CFLAGS=-DRETROS_FAULT_TIMER=1`, `-DRETROS_FAULT_MEMTEST=1` or `-DRETROS_FAULT_TICK=1`. The timer hook makes the timer probe read a value that never changes. The memtest hook makes the memory test read bit 7 stuck at 1 in one word. The tick hook makes the `DIAG TIMER` callback lose every tenth tick interrupt, and `test_diag.py` checks that the test fails. `build/fault_pcm` defines `RETROS_FAULT_PCM`: `DIAG AUDIO` asks for a PCM rate above the library's limit, so `audio_play_pcm()` returns an error, and `test_diag.py` checks that the row fails at the `pcm` step. `build/fault_memtest_timer` defines both `RETROS_FAULT_MEMTEST` and `RETROS_FAULT_TIMER`. The host test `shell_needs_a_tested_timer` covers the shell `POST` with both faults: the boot and the shell share `post_timer_bad()`. `build/fault_memtest_late` defines `RETROS_FAULT_MEMTEST_LATE`: the memory test passes at boot and reads bit 7 stuck from the second POST run on. `test_post_faults.py` opens the shell from the key window, runs `POST`, and checks that `CONTINUE` is refused. `build/fault_timer_late` defines `RETROS_FAULT_TIMER_LATE`: the timer probe passes at boot and reads a stopped timer from the second POST run on, so a shell `POST` finds it. Each fault image prints a `fault_hook` marker. `make` never sets these flags, and a test checks that `build/retros.img` has none of the hooks.

## Driving the shell

Tests type each line on the PL011 console, serial port 0, as a person would, through `sh()` in `tests/retros.py`. It waits for the line's `shell_cmd` marker and returns the marker and the output lines. It sends the whole line and its Enter in one write. RobCo-Core leaves console bytes in the UART until the input queue has room, and QEMU holds back what the UART cannot take. `open_shell()` waits for `shell ... available=1` and sends `paging off` on the maintenance port. Only `test_pager` keeps the pager on.

QEMU has no model of the TCA8418, so the keyboard start always finds no chip. `test_keyboard.py` types through `kbd <key> <1|0>` lines on the maintenance port, which go through the real layout and keymap. `kbd_lines()` in `tests/retros.py` sends the lines in one write and waits for one reply per line, and `kbd_type()` presses and releases a key per character. `KBD` holds the key numbers. A `wait <ms>` line between two lines holds a key for guest time, so no check depends on host timing.

## Goldens

`tests/golden/boot_<board>.png`, `error_crc_<board>.png` and `shell_help_<board>.png` are screenshots. The boot and error screens show the self test table, so they change with it. The help screen is fixed text: `CLS`, then `HELP`. `ROBCO_UPDATE_GOLDEN=1` rewrites them. Look at the new images before you commit them.

A golden must not show text that depends on the toolchain: sizes, CRCs, build dates, compiler versions. CI runs in a container with its own `arm-none-eabi-gcc`, so the compiled test stage in `tests/stage2` has another size and CRC there than on your machine. The boot golden therefore loads a fixed stage instead: `tests/fixed_stage.py` seals three ARM words with `tools/rimg.py` into `build/fixed_stage.img` at test time. `test_fixed_stage_is_pinned` pins its size, CRC and SHA-256, and the golden test checks that the scenario shows no other image size or CRC. The functional tests keep the compiled stage and compute its expected size and CRC from the file they put on the card.

## Timing

`DIAG TIMER` stamps the system timer inside the tick interrupt, at the first tick and 200 ticks later, so only the difference of two interrupt latencies enters the result. It passes with no missed tick and within 5000 ppm, one tick period over the window. `test_diag.py` asserts 200 ticks, 200 periods, no missed tick and less than 5000 ppm. In QEMU on a busy computer the readings spread over about plus or minus 2500 ppm, because the guest gets no CPU time for some milliseconds. A pause over 10 ms shows as a missed tick and fails the run. `test_diag_timer` runs `DIAG TIMER` up to three times and passes when one run is inside the bound. It fails when all three are outside. The bound does not change. The host tests of the ppm math in `test_diagcalc.c` stay strict.

The key window test checks lower bounds only: a window with no key lasts at least `delay_ms` as seen from the host, and a key ends it at least 0.5 s early. Other QEMU runs on the same machine slow the guest down, so no test bounds a duration from above more tightly than that.

## Hardware checklist

The checklist for the whole terminal chain lives in UOS: see its [hardware checklist](https://github.com/RobCo-Industries/UOS/blob/master/docs/TESTING.md#hardware-checklist). UOS's `make bootdir` writes the files of a real card for the chain, with `RETROS.IMG` and `boot/BOOT.CFG` from this repository. See [A real card](https://github.com/RobCo-Industries/UOS/blob/master/docs/BUILD.md#a-real-card) in UOS.

This stage's row has run on a board in two runs, each on a Raspberry Pi Zero W. On 2026-11-27 the board had a serial adapter and no screen. Every marker came in four boots of four, and the self test reported one fault, the `rng` probe. On 2026-11-28 the board had a monitor. The self test reported no fault in three boots, the `rng` probe passed, and a person saw the self test table on the screen. Nobody has listened for the beep. Three records follow the row: [The RNG probe on a board](#the-rng-probe-on-a-board), [The video probe on a board](#the-video-probe-on-a-board) and [The screen on a board](#the-screen-on-a-board). The full results live with the checklist in UOS, under its [results](https://github.com/RobCo-Industries/UOS/blob/master/docs/TESTING.md#results).

This stage owns three rows:

| Do | Proof on the serial console | Result |
|---|---|---|
| Power on and wait | The self test table and the power-on beep. `@RC stage=bios ev=post_done result=ok`, `ev=settings` with `beep=1`, `ev=beep state=played`, `ev=load path=/ROBCO/MFBOOT.SYS`, `ev=jump` | In part. 2026-11-27, at `71c24f3`: every marker came in four boots of four, and the `rng` probe failed. 2026-11-28, at `36572d3`: `ev=post_done result=ok ok=7 fail=0 absent=1` came in three boots, the `rng` probe passed, and a person saw the self test table on a screen. Not checked: the beep by ear. |

| Power on with the keyboard on the bus, then with it unplugged | `ev=keyboard result=active` and the row `KEYBOARD OK TCA8418`, then `result=absent` and `KEYBOARD ABSENT`. The boot goes on both times. | Open. Not run on a board. |
| Press the space bar in the key window, then type `INFO` and `RETURN` on the keyboard | `ev=shell_request source=keyboard`, then `ev=shell_cmd name=info rc=0` | Open. Not run on a board. |

`test_boot.py` checks these markers in order in QEMU, and `test_settings.py` checks `beep` in `ev=settings`. Only a board shows the Pi firmware, `config.txt`, the real card and the beep you hear. QEMU plays no sound.

Two tools help on a board. The [emergency shell](USER_MANUAL.md#the-emergency-shell) opens from a key in the key window or after a boot error. The [diagnostics](USER_MANUAL.md#diagnostics) run from the shell with `DIAG ALL`.

### The RNG probe on a board

On 2026-11-27 a Raspberry Pi Zero W rev 1.1 ran the BIOS at `71c24f3`, built on RobCo-Core `300e5a3`. The self test reported the generator as failed in each of four boots:

```
@RC stage=bios ev=post name=rng result=fail rc=-2
  RNG      FAILED error -2
POST: 6 OK, 1 FAILED, 1 ABSENT
@RC stage=bios ev=post_done result=ok ok=6 fail=1 absent=1 skipped=0 us=495694
```

`-2` is the library's `RNG_ERR_TIMEOUT`. The probe does not stop the boot, so the BIOS loaded the next stage each time. One boot has time stamps from the computer on the serial line. There the `rng` line came 0.37 s after the line before it.

At that commit the probe started the generator and read it at once, and the library gave up after a million status reads. A real generator gives no word while it warms up. That is the likely cause. It is not proven.

The BIOS has changed since. It starts the generator in step 1, before the self test, and the library, from `9f45fcc` on, waits for a word by time, up to 3 s. The `rng` marker now carries `us` and `since_us`.

That change ran on a board on 2026-11-28. A Raspberry Pi Zero W rev 1.1 ran the BIOS at `36572d3`, built on RobCo-Core `9f45fcc`. The probe passed in three boots, `ev=post name=rng result=ok rc=0`, and the self test ended with `ev=post_done result=ok ok=7 fail=0 absent=1`. `since_us`, the time since step 1 started the generator, read 762410, 770557 and 773512. That is about 0.77 s. This closes the fault on this board.

### The video probe on a board

`ev=post name=video result=ok` came on 2026-11-27 with no screen connected. On 2026-11-28 a monitor was connected, and the probe read the same. So the BIOS reports `video result=ok` with or without a screen, and that marker does not prove a picture.

This finding is open. No change has been made for it.

### The screen on a board

On 2026-11-28 a Raspberry Pi Zero W drove an HDMI monitor through a mini HDMI adapter, with the BIOS at `36572d3`. A person saw the BIOS text and the self test table on the screen. They stood above the boot agent's menu, which the agent draws below the BIOS text.

The monitor locked onto the signal only after the boot sequence had passed. Holding DOWN through power-on stops the agent's countdown and keeps the menu up, with the BIOS text above it.

Not checked on a board:

- The BIOS screen while the BIOS runs, and the key window.
- The beep by ear.
- The emergency shell and its `DIAG` commands.
- Any other monitor.
