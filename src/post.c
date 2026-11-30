#include "post.h"

#include "boot.h"

#include <robco/input.h>
#include <robco/kbd.h>
#include <robco/klibc.h>

static const char *const names[POST_COUNT] = {
    "memory", "video", "timer", "sd", "fat", "rng", "rtc", "audio", "keyboard",
};

static const char *const labels[POST_COUNT] = {
    "MEMORY", "VIDEO", "TIMER", "SD CARD", "FAT", "RNG", "RTC", "AUDIO", "KEYBOARD",
};

const char *post_name(unsigned probe)
{
    return probe < POST_COUNT ? names[probe] : "unknown";
}

const char *post_label(unsigned probe)
{
    return probe < POST_COUNT ? labels[probe] : "UNKNOWN";
}

const char *post_result_name(int result)
{
    switch (result) {
    case POST_OK:     return "ok";
    case POST_FAIL:   return "fail";
    case POST_ABSENT: return "absent";
    case POST_SKIPPED: return "skipped";
    default:          return "unknown";
    }
}

void post_table_init(post_table_t *t)
{
    unsigned i;

    for (i = 0; i < POST_COUNT; i++) {
        t->item[i].result = POST_SKIPPED;
        t->item[i].detail[0] = '\0';
    }
}

void post_count(const post_table_t *t, post_counts_t *out)
{
    unsigned i;

    out->ok = out->fail = out->absent = out->skipped = 0;
    for (i = 0; i < POST_COUNT; i++) {
        switch (t->item[i].result) {
        case POST_OK:      out->ok++; break;
        case POST_FAIL:    out->fail++; break;
        case POST_SKIPPED: out->skipped++; break;
        default:           out->absent++; break;
        }
    }
}

int post_stops(const post_table_t *t, unsigned probe)
{
    if (probe != POST_MEMORY && probe != POST_TIMER) {
        return 0;
    }
    return t->item[probe].result != POST_OK;
}

int post_runs_after(unsigned stop, unsigned probe)
{
    return stop == POST_MEMORY && probe == POST_TIMER;
}

int post_timer_bad(const post_table_t *t)
{
    return t->item[POST_TIMER].result != POST_OK;
}

unsigned post_fatal_probe(const post_table_t *t)
{
    static const unsigned order[] = { POST_MEMORY, POST_TIMER, POST_SD, POST_FAT };
    size_t i;

    for (i = 0; i < sizeof(order) / sizeof(order[0]); i++) {
        if (t->item[order[i]].result != POST_OK) {
            return order[i];
        }
    }
    return POST_COUNT;
}

int post_fatal(const post_table_t *t)
{
    switch (post_fatal_probe(t)) {
    case POST_MEMORY: return BIOS_ERR_MEMTEST;
    case POST_TIMER:  return BIOS_ERR_TIMER;
    case POST_SD:
    case POST_FAT:    return BIOS_ERR_IO;
    default:          return 0;
    }
}

void post_continue_refused(char *buf, size_t size, const post_table_t *t)
{
    char tag[BIOS_ERR_TAG_MAX];

    bios_err_tag(tag, sizeof(tag), post_fatal(t));
    k_snprintf(buf, size, "Cannot continue: the POST failed at %s, %s. Use BOOT or REBOOT.",
               post_label(post_fatal_probe(t)), tag);
}

const char *post_kbd_result(int start_rc, int attach_rc)
{
    if (start_rc == 0) {
        return "active";
    }
    if (start_rc == INPUT_ERR_NO_CHIP && attach_rc == KBD_ERR_ABSENT) {
        return "absent";
    }
    return "error";
}

void post_kbd_row(post_item_t *it, int status, int start_rc, int attach_rc)
{
    switch (status) {
    case INPUT_KBD_ACTIVE:
        it->result = POST_OK;
        k_snprintf(it->detail, sizeof(it->detail), "TCA8418");
        break;
    case INPUT_KBD_LOST:
        it->result = POST_FAIL;
        k_snprintf(it->detail, sizeof(it->detail), "not answering");
        break;
    case INPUT_KBD_ABSENT:
        if (attach_rc == KBD_ERR_ABSENT) {
            it->result = POST_ABSENT;
            k_snprintf(it->detail, sizeof(it->detail), "no keyboard chip");
        } else {
            it->result = POST_FAIL;
            k_snprintf(it->detail, sizeof(it->detail), "attach error %d", attach_rc);
        }
        break;
    default:
        it->result = POST_FAIL;
        k_snprintf(it->detail, sizeof(it->detail), "start error %d", start_rc);
        break;
    }
}

void post_kbd_rerun_row(post_item_t *it, int status, int start_rc, int attach_rc,
                        int (*chip_status)(uint8_t *flags))
{
    uint8_t flags;

    if (status == INPUT_KBD_ACTIVE && chip_status(&flags) != 0) {
        status = INPUT_KBD_LOST;
    }
    post_kbd_row(it, status, start_rc, attach_rc);
}

#if defined(ROBCO_HOST) || defined(RETROS_FAULT_MEMTEST) || \
    defined(RETROS_FAULT_MEMTEST_LATE)
uint32_t (*memtest_read_hook)(volatile uint32_t *p, uint32_t value);

static uint32_t rd(volatile uint32_t *p)
{
    uint32_t v = *p;

    return memtest_read_hook != NULL ? memtest_read_hook(p, v) : v;
}
#else
static inline uint32_t rd(volatile uint32_t *p)
{
    return *p;
}
#endif

static int fail(memtest_fault_t *fault, volatile uint32_t *p, uint32_t expected,
                uint32_t actual, const char *step)
{
    if (fault != NULL) {
        fault->addr = (uint32_t)(uintptr_t)p;
        fault->expected = expected;
        fault->actual = actual;
        fault->step = step;
    }
    return -1;
}

/* A pattern that differs for every word and every address bit. */
static uint32_t pattern(volatile uint32_t *p)
{
    uint32_t a = (uint32_t)(uintptr_t)p;

    return (a * 0x9E3779B1u) ^ 0xA5C3F00Fu;
}

int memtest_run(volatile uint32_t *base, uint32_t words, memtest_fault_t *fault)
{
    uint32_t bit, off, i, v;

    if (base == NULL || words < 2 || (words & (words - 1)) != 0) {
        return fail(fault, base, 0, 0, "args");
    }

    /* Data bus: each bit alone, then its complement, on the first word. */
    for (bit = 1; bit != 0; bit <<= 1) {
        base[0] = bit;
        if ((v = rd(&base[0])) != bit) {
            return fail(fault, &base[0], bit, v, "data");
        }
        base[0] = ~bit;
        if ((v = rd(&base[0])) != ~bit) {
            return fail(fault, &base[0], ~bit, v, "data");
        }
    }

    /*
     * Address bus: 0xAAAAAAAA at offset 0 and at every power-of-two
     * offset. Then each of these words in turn gets 0x55555555 while the
     * others must keep their value. A stuck or shorted address line
     * makes two offsets share one word.
     */
    base[0] = 0xAAAAAAAAu;
    for (off = 1; off < words; off <<= 1) {
        base[off] = 0xAAAAAAAAu;
    }
    for (bit = 0; bit < words; bit = bit != 0 ? bit << 1 : 1) {
        base[bit] = 0x55555555u;
        for (off = 0; off < words; off = off != 0 ? off << 1 : 1) {
            if (off != bit && (v = rd(&base[off])) != 0xAAAAAAAAu) {
                return fail(fault, &base[off], 0xAAAAAAAAu, v, "address");
            }
        }
        base[bit] = 0xAAAAAAAAu;
    }

    /* Two full passes: a per-address pattern, then its complement. */
    for (i = 0; i < words; i++) {
        base[i] = pattern(&base[i]);
    }
    for (i = 0; i < words; i++) {
        if ((v = rd(&base[i])) != pattern(&base[i])) {
            return fail(fault, &base[i], pattern(&base[i]), v, "pattern");
        }
    }
    for (i = 0; i < words; i++) {
        base[i] = ~pattern(&base[i]);
    }
    for (i = 0; i < words; i++) {
        if ((v = rd(&base[i])) != ~pattern(&base[i])) {
            return fail(fault, &base[i], ~pattern(&base[i]), v, "pattern");
        }
    }
    return 0;
}
