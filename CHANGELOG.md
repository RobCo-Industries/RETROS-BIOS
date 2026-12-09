# Changelog

All notable changes to RETROS-BIOS are listed here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-09

### Added

- RobCo-Core moves to `5ea3890`. Its boot info block is version 1 and its `BOOT` images carry ABI major 1. Both were 2. RETROS-BIOS seals its own image with major 1 and asks major 1 of the boot agent. A boot agent built with an earlier library says major 2 and is refused with `E07`: build both stages on the same library. No field of the boot info block moves, and no screen changes. The library also moves the `ROM1` and `ROBCO78` images to ABI major 1, and adds console brightness, holotape data, audio, text and label images, the card check commands of its tools and spec text. No file of the BIOS follows from those.
- RobCo-Core is now at `5e7a229`. It brings the TCA8418 keypad scanner driver, the keymap, the terminal's layout and the input backend `input_kbd_start()`. With it the BIOS reads the terminal's matrix keyboard. The self test gains a ninth probe, `keyboard`, last in the table. It starts the keyboard once per boot and prints a `keyboard` marker. `POST` in the shell reads the chip's status once more, so a chip that stopped answering is not `OK`. After a failed memory test the probe is skipped, and the BIOS starts the keyboard before the shell opens. The shell, its pager and the diagnostics take keyboard keys, and the key window names the source `keyboard`. `BOOT.CFG` has no setting for the keyboard. The eight golden pictures of the boot and error screens gain the `KEYBOARD` row. QEMU has no model of the chip, so the tests type through `kbd` lines, and the keyboard has not run on a board. The library also moves the Pip-Boy images to ABI major 2 and adds spec text. No file of the BIOS follows from those.
- A hardware checklist section in `docs/TESTING.md` that links to the chain checklist in UOS.
- `docs/TESTING.md` records the first run on a board: a Raspberry Pi Zero W on 2026-11-27, at `71c24f3`, with a serial line and no screen. The row's markers came in four boots of four, and the `rng` probe failed with `rc=-2` in each. Nobody checked the screen or the beep.
- `docs/TESTING.md` records the second run on a board: a Raspberry Pi Zero W on 2026-11-28, at `36572d3`, with a monitor. The self test reported no fault in three boots, and the `rng` probe read `result=ok rc=0`. A person saw the self test table on the screen. The monitor locked onto the signal only after the boot sequence had passed. `video result=ok` comes with or without a screen. Nobody listened for the beep.
- The BIOS checks its own image against its sealed CRC at boot with `rimg_self_check()`. It prints `selfcheck rc=<name> size=<n>`, adds a screen line when the check fails, and shows the result in `INFO`. The boot goes on.
- The emergency shell on the serial console and the matrix keyboard: `HELP`, `INFO`, `POST`, `VOL`, `DIR`, `TYPE`, `MEM`, `BOOT`, `CONTINUE`, `DIAG`, `REBOOT` and `CLS`. It opens from the key window, after a boot error, and from `shell` on the maintenance port. Every command ends with a `shell_cmd` marker. A line holds 71 characters, so it fits one row after the prompt.
- `POST` in the shell finds a card put in after power-on. `POST` drops the volume of a pulled card. A volume whose unmount fails shows as `what=held`, and the next `POST` with a card that answers frees it.
- Diagnostics: `DIAG MEM`, `SD`, `VIDEO`, `AUDIO`, `TIMER`, `RNG`, `RTC`, `INPUT` and `ALL`, each with a `diag` marker. `DIAG TIMER` stamps the system timer inside the tick interrupt over 200 ticks.
- `shell` and `paging` on the maintenance port.
- `docs/USER_MANUAL.md`.
- A power-on self test: memory, video, timer, SD card, FAT volume, RNG, RTC, audio and keyboard, with a table on screen and a marker per probe.
- A boot screen with the version, the memory size and the board, and two lore lines.
- `[bios]` settings in `/ROBCO/BOOT.CFG`: `delay_ms`, `beep` and `scheme`.
- A power-on beep and a key window.
- Loading `/ROBCO/MFBOOT.SYS` with `/ROBCO/MFBOOT.BAK` as the fallback, and the handoff with the boot info as BOOT_PROTOCOL.md says.
- Error lines and codes for each load failure, and an idle loop that answers `state`, `dump` and `reboot` on the maintenance port.
- A test second stage, host tests, QEMU target tests on four boards and CI through RobCo-Core's reusable workflow.

### Changed

- RobCo-Core is now at `99a7d1a`, the commit of the library's 0.1.0. No source file changed with the move.
- The BIOS starts the hardware RNG in step 1, so it warms up before the self test reads it. The `rng` probe's marker gains `us`, the time the probe took, and `since_us`, the time since the start of the generator.
- RobCo-Core is now at `dc51599`. Its input library gains a switch event, four dials, the key codes `light` and `power`, a backend for buttons and a switch on a port expander, and the key value `INPUT_LOST` for a key whose source was lost. Its script channel takes `switch <i> <pos>` and `dial <i> <n>`. Its RNG driver gains reads that take the caller's time limit. The BIOS still takes a character or a key press and nothing else. No source file changed with the move.
- RobCo-Core is now at `9f45fcc`. Its RNG driver waits for a word by time, up to 3 s on the system timer, where it gave up after a million status reads. A real generator gives no word while it warms up after its start, so the `rng` probe of the self test could fail on a real board although the generator was sound. The probe failed this way on a Raspberry Pi Zero W on 2026-11-27, before this change. With the change, the probe passed on a Raspberry Pi Zero W on 2026-11-28, in three boots.
- `make check-pins` runs RobCo-Core's workflow guard, `make check-workflows`, so CI fails on a `${{ }}` in a `run:` block or an unpinned `uses:`.
- RobCo-Core is now at `300e5a3`. Its `fs_unmount()` drops the volume of a pulled card, so `POST` after a card pull shows `FAT ABSENT no card` and `Boot volume: none` instead of a held volume.
- RobCo-Core is now at `25f36d8`. Its harness parks the spare cores of QEMU's raspi3b, so `TYPE` and `MEM` in `test_shell.py` keep the default timeout and lose the longer one added for the slow CI runner. No source file changed with the bump.
- The `fat` probe finds the boot volume with RobCo-Core's `fs_mount_boot()`. The rule is the same, with one addition: after the FAT entries, it tries the other entries, so a FAT volume behind a wrong type byte now boots. The error codes and lines stay the same.
- The board line and `INFO` take the board name from RobCo-Core's `board_model_name()`. Compute modules now read `Raspberry Pi Compute Module <n>`. Old-style codes name the model, such as `Raspberry Pi 1 Model B`, not `Raspberry Pi 1`. An unknown code reads `Raspberry Pi (unknown model)`. The Pi 4, 400, Compute Module 4 and 5 get their names.

- Rebuilt the BIOS on RobCo-Core, a submodule at `external/robco-core`. The prototype is gone.
- A boot error now opens the shell instead of halting. Only a stopped timer still halts, with `shell available=0`.
- A key in the key window opens the shell. The boot goes on with `CONTINUE`.

### Fixed

- A line pasted on the console runs whole, and several pasted lines run in order. RobCo-Core `f5bba36` leaves console bytes in the UART until its input queue has room.
- The BIOS now finds its boot volume on cards with more than one partition. It tries the FAT entries of the MBR in slot order and mounts the first one that holds `/ROBCO/MFBOOT.SYS` or `MFBOOT.BAK` as a non-empty file. Before, it mounted the first entry of any type, so a card with a non-FAT partition first did not boot. The `mount` marker and the POST row name the slot.
- A `delay_ms` with ten or more digits now clamps to 10000. It was rejected as bad, and the default of 1000 applied.
- With `delay_ms = 0` the BIOS now prints `key_window_end key=0` after `key_window ms=0`, so the window always has a closing marker.
- A stopped system timer now stops the boot with `E17 TIMER`. The timer probe runs third, after memory and video. After a stopped timer, no later probe runs: each shows `SKIPPED`, and no step waits on the timer. After a failed memory test, only the timer probe runs. The shell opens with a warning when the timer passes. When it is stopped too, the BIOS shows `E16 MEMTEST` and halts. Before, the BIOS went on to the audio probe, which waits on the timer and could hang.
