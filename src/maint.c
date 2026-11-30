/*
 * Input backends and the maintenance port. The console and the port
 * start in step 1. The matrix keyboard starts later, in
 * bios_kbd_start(), since its bus waits on the timer. The port is the
 * mini UART script channel: in QEMU it is the second serial port. On
 * hardware the mini UART reaches no pin, see BOARD_SUPPORT.md.
 *
 * Project commands, besides the library's built-in ones:
 *   state   one line: phase, error, shell_requested, post
 *   dump    the screen text, through console_dump()
 *   reboot  restarts the board through the watchdog
 *   shell   asks for the emergency shell at the end of the key window
 *   paging on|off   the shell's pager, on by default
 */

#include <robco/audio.h>
#include <robco/console.h>
#include <robco/i2c.h>
#include <robco/input.h>
#include <robco/kbd.h>
#include <robco/klibc.h>
#include <robco/power.h>
#include <robco/timer.h>
#include <robco/uart.h>
#include <robco/uart_mini.h>

#include "bios.h"
#include "boot.h"

static input_script_reply_t *dump_reply;

static void dump_char(char c)
{
    char s[2] = { c, '\0' };

    dump_reply->write(s);
}

static const char *phase_name(int phase)
{
    switch (phase) {
    case BIOS_PHASE_INIT:   return "init";
    case BIOS_PHASE_POST:   return "post";
    case BIOS_PHASE_KEYS:   return "keys";
    case BIOS_PHASE_LOAD:   return "load";
    case BIOS_PHASE_HALTED: return "halted";
    case BIOS_PHASE_SHELL:  return "shell";
    default:                return "unknown";
    }
}

static int command(int argc, char *argv[], input_script_reply_t *reply, void *ctx)
{
    char line[96];

    (void)ctx;
    if (k_strcmp(argv[0], "state") == 0 && argc == 1) {
        k_snprintf(line, sizeof(line), "phase=%s error=%s shell_requested=%d post=%s\n",
                   phase_name(bios.phase), bios.error != 0 ? bios_err_name(bios.error) : "none",
                   bios.shell_requested, bios.post_fatal != 0 ? "fail" : "ok");
        reply->write(line);
        return 0;
    }
    if (k_strcmp(argv[0], "dump") == 0 && argc == 1) {
        if (!bios.fb_ok) {
            reply->reason = "no screen";
            return -1;
        }
        dump_reply = reply;
        console_dump(dump_char);
        return 0;
    }
    if (k_strcmp(argv[0], "shell") == 0 && argc == 1) {
        switch (bios.phase) {
        case BIOS_PHASE_INIT:
        case BIOS_PHASE_POST:
        case BIOS_PHASE_KEYS:
            bios.shell_maint = 1;
            return 0;
        case BIOS_PHASE_SHELL:
            reply->reason = "shell is open";
            return -1;
        case BIOS_PHASE_HALTED:
            reply->reason = "timer stopped, no shell";
            return -1;
        default:
            reply->reason = "past the key window";
            return -1;
        }
    }
    if (k_strcmp(argv[0], "paging") == 0 && argc == 2 &&
        (k_strcmp(argv[1], "on") == 0 || k_strcmp(argv[1], "off") == 0)) {
        shell_set_paging(argv[1][1] == 'n');
        return 0;
    }
    if (k_strcmp(argv[0], "reboot") == 0 && argc == 1) {
        BIOS_MARK("reboot");
        uart_flush();
        power_reboot();
    }
    reply->reason = "unknown command";
    return -1;
}

void maint_start(void)
{
    int mini = uart_mini_init(115200);
    int serial;
    int script = INPUT_ERR_NO_UART;

    input_init();
    serial = input_serial_start(INPUT_SERIAL_MAIN);
    input_script_set_handler(command, NULL);
    if (mini == 0) {
        script = input_script_start();
    }
    BIOS_MARK("input serial=%d mini=%d script=%d", serial, mini, script);
}

void bios_kbd_start(void)
{
    uint32_t t0;
    int i2c;

    if (bios.kbd_started) {
        return;
    }
    bios.kbd_started = 1;
    t0 = timer_now_ms();
    i2c = i2c_init(100000);
    /* Flags 0: a held character key types one character. */
    bios.kbd_rc = input_kbd_start(&kbd_terminal, 500, 150, 0);
    BIOS_MARK("keyboard result=%s rc=%d attach=%d i2c=%d ms=%u",
              post_kbd_result(bios.kbd_rc, input_kbd_attach_rc()), bios.kbd_rc,
              input_kbd_attach_rc(), i2c, (unsigned)(timer_now_ms() - t0));
}

void maint_idle(void)
{
    input_event_t ev;

    bios.phase = BIOS_PHASE_HALTED;
    BIOS_MARK("idle");
    if (bios.timer_bad) {
        /*
         * input_wait() times out on the system timer and sleeps until the
         * tick, which runs on it too. Poll instead: input_poll() serves
         * the script channel without waiting on time. No sound plays.
         */
        for (;;) {
            (void)input_poll(&ev);
        }
    }
    for (;;) {
        /* Console and keyboard keys are read and dropped; script lines are answered. */
        (void)input_wait(&ev, 1000);
        audio_poll();
    }
}
