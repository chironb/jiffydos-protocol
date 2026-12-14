/*
 * sim_test.c - runs the reference device code (../jiffydos_device.c)
 * against a simulated JiffyDOS host (C64).
 *
 * What it proves: the reference device code meets the host timing in the
 * specification (§9) for every byte value, on PAL and NTSC hosts, with a
 * slow or fast device CPU and with slow rising edges on the bus.
 * What it cannot prove: anything the specification itself gets wrong.
 * Only a real C64 and a logic analyzer can do that (§12).
 *
 * Build and run:  cc -O2 -Wall -o sim_test sim_test.c ../jiffydos_device.c && ./sim_test
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../jiffydos_device.h"

/* ---------------------------------------------------------------- model */

typedef struct { double time_ns; bool pull_clock; bool pull_data; } drive_event_t;

#define MAX_EVENTS 20000
typedef struct { drive_event_t events[MAX_EVENTS]; int count; } drive_history_t;

static double now_ns;              /* virtual time */
static double cpu_step_ns;         /* device CPU time per HAL call */
static double rise_ns;             /* a released line reads high this long after the last puller lets go */
static double host_cycle_ns;       /* 1014.973 (PAL) or 977.778 (NTSC) */
static drive_history_t device_history, host_history;
static bool host_pulls_atn;        /* not used by these tests; ATN stays high */

static void history_reset(drive_history_t *history, bool pull_clock, bool pull_data)
{
    history->count = 0;
    history->events[0] = (drive_event_t){ -1e12, pull_clock, pull_data };
    history->count = 1;
}

static void history_add(drive_history_t *history, double time_ns, bool pull_clock, bool pull_data)
{
    if (history->count >= MAX_EVENTS) { fprintf(stderr, "history overflow\n"); exit(2); }
    history->events[history->count++] = (drive_event_t){ time_ns, pull_clock, pull_data };
}

/* Did this driver pull the line (0 = CLK, 1 = DATA) at any moment in
 * (time - rise_ns, time]?  Models slow rising edges: a line only reads high
 * rise_ns after the last driver released it. Falling edges are instant. */
static bool pulled_recently(const drive_history_t *history, int line, double time_ns)
{
    double from_ns = time_ns - rise_ns;
    /* Walk backwards: any pulling state that began in (from, time], or the
     * state in force at 'from', means the line is (still) low. */
    for (int i = history->count - 1; i >= 0; i--) {
        const drive_event_t *event = &history->events[i];
        bool pulls = line == 0 ? event->pull_clock : event->pull_data;
        if (event->time_ns > time_ns) continue;
        if (pulls) return true;
        if (event->time_ns <= from_ns) return false;
    }
    return false;
}

static bool line_high(int line, double time_ns)
{
    return !pulled_recently(&device_history, line, time_ns) &&
           !pulled_recently(&host_history, line, time_ns);
}

/* ------------------------------------------------------------ host model */

typedef enum { SCENARIO_TALK, SCENARIO_LISTEN, SCENARIO_LOAD } scenario_t;

typedef struct {
    scenario_t scenario;
    int state;
    double next_ns;        /* time of the host's next action */
    double go_ns;
    int step;
    /* talk */
    uint8_t received_value; int received_status; /* 0 more, 1 eoi, 2 error */
    /* listen */
    uint8_t send_value; bool send_eoi; bool ack_seen;
    /* load */
    uint8_t load_bytes[4096]; int load_count; int blocks_seen; bool eof_ok; bool eof_error;
    bool failed; const char *failure;
} host_t;

static host_t host;
static bool host_clock_pull, host_data_pull;

static void host_drive(double time_ns, bool pull_clock, bool pull_data)
{
    host_clock_pull = pull_clock; host_data_pull = pull_data;
    history_add(&host_history, time_ns, pull_clock, pull_data);
}

static double cycles(double count) { return count * host_cycle_ns; }
static double random_between(double low, double high) { return low + (high - low) * (rand() / (double)RAND_MAX); }

/* Host raster wait before GO: usually short, sometimes a whole badline row. */
static double raster_delay(void)
{
    return (rand() % 4 == 0) ? random_between(cycles(20), cycles(130)) : random_between(cycles(5), cycles(20));
}

static void host_fail(const char *why) { if (!host.failed) { host.failed = true; host.failure = why; } }

/* Advance the host model up to time_ns, acting on the bus as it goes. */
static void host_advance_to(double time_ns)
{
    while (host.next_ns <= time_ns && host.state >= 0) {
        double t = host.next_ns;
        if (host.scenario == SCENARIO_TALK) {
            static const int sample_cycles[4] = { 16, 26, 37, 48 };
            switch (host.state) {
            case 0: /* wait for CLK released (device ready), polling every 9 cycles */
                if (line_high(0, t)) { host.go_ns = t + raster_delay(); host.state = 1; host.next_ns = host.go_ns; }
                else host.next_ns = t + cycles(9);
                break;
            case 1: /* GO: release DATA */
                host_drive(t, false, false); host.step = 0; host.received_value = 0;
                host.state = 2; host.next_ns = host.go_ns + cycles(sample_cycles[0]);
                break;
            case 2: { /* sample a pair: released = 1, (CLK, DATA) = (b2k, b2k+1) */
                int k = host.step;
                if (line_high(0, t)) host.received_value |= (uint8_t)(1 << (2 * k));
                if (line_high(1, t)) host.received_value |= (uint8_t)(1 << (2 * k + 1));
                host.step++;
                if (host.step < 4) host.next_ns = host.go_ns + cycles(sample_cycles[host.step]);
                else { host.state = 3; host.next_ns = host.go_ns + cycles(59); }
                break; }
            case 3: { /* status */
                bool clock_high = line_high(0, t), data_high = line_high(1, t);
                host.received_status = !clock_high ? 0 : (!data_high ? 1 : 2);
                host.state = 4; host.next_ns = host.go_ns + cycles(63);
                break; }
            case 4: /* ack: pull DATA */
                host_drive(t, false, true); host.state = -1;
                break;
            }
        } else if (host.scenario == SCENARIO_LISTEN) {
            static const int write_cycles[4] = { 11, 24, 35, 48 };
            static const int clock_bits[4] = { 4, 6, 3, 2 }, data_bits[4] = { 5, 7, 1, 0 };
            switch (host.state) {
            case 0: /* wait for DATA released (device ready), polling every 7 cycles */
                if (line_high(1, t)) { host.go_ns = t + raster_delay(); host.state = 1; host.next_ns = host.go_ns; }
                else host.next_ns = t + cycles(7);
                break;
            case 1: /* GO: release CLK */
                host_drive(t, false, false); host.step = 0;
                host.state = 2; host.next_ns = host.go_ns + cycles(write_cycles[0]);
                break;
            case 2: { /* write a pair: pulled = 1 */
                int k = host.step;
                host_drive(t, (host.send_value >> clock_bits[k]) & 1, (host.send_value >> data_bits[k]) & 1);
                host.step++;
                if (host.step < 4) host.next_ns = host.go_ns + cycles(write_cycles[host.step]);
                else { host.state = 3; host.next_ns = host.go_ns + cycles(host.send_eoi ? 60 : 61); }
                break; }
            case 3: /* status: DATA released, CLK pulled = more / released = EOI */
                host_drive(t, !host.send_eoi, false);
                host.state = 4; host.next_ns = host.go_ns + cycles(host.send_eoi ? 75 : 76);
                break;
            case 4: /* re-pull CLK */
                host_drive(t, true, false);
                host.state = 5; host.next_ns = host.go_ns + cycles(host.send_eoi ? 79 : 80);
                break;
            case 5: /* check device ack */
                host.ack_seen = !line_high(1, t); if (!host.ack_seen) host_fail("listen: no ack from device in time");
                host.state = -1;
                break;
            }
        } else { /* SCENARIO_LOAD */
            static const int sample_cycles[4] = { 16, 26, 37, 48 };
            switch (host.state) {
            case 0: /* FB0C-like: wait for CLK released, polling every 7 cycles */
                if (line_high(0, t)) { host.state = 1; host.next_ns = t + cycles(4) + ((rand() % 3 == 0) ? cycles(43) : 0); }
                else host.next_ns = t + cycles(7);
                break;
            case 1: /* check DATA: low = block follows, high = end of file */
                if (!line_high(1, t)) { host.blocks_seen++; host.state = 2; host.next_ns = t + cycles(7); }
                else { host.state = 10; host.step = 0; host.next_ns = t + cycles(11); }
                break;
            case 2: /* wait for DATA released = first byte ready */
                if (line_high(1, t)) { host.go_ns = t + raster_delay(); host.state = 3; host.next_ns = host.go_ns; }
                else host.next_ns = t + cycles(7);
                break;
            case 3: /* GO: pull DATA */
                host_drive(t, false, true); host.state = 4; host.next_ns = host.go_ns + cycles(4);
                break;
            case 4: /* CLK check: high = byte follows, low = block end */
                if (line_high(0, t)) { host.state = 5; host.next_ns = host.go_ns + cycles(12); }
                else { host.state = 8; host.next_ns = t + random_between(80e3, 250e3); } /* STOP-key check */
                break;
            case 5: /* release DATA */
                host_drive(t, false, false); host.step = 0;
                host.load_bytes[host.load_count] = 0;
                host.state = 6; host.next_ns = host.go_ns + cycles(sample_cycles[0]);
                break;
            case 6: { int k = host.step;
                if (line_high(0, t)) host.load_bytes[host.load_count] |= (uint8_t)(1 << (2 * k));
                if (line_high(1, t)) host.load_bytes[host.load_count] |= (uint8_t)(1 << (2 * k + 1));
                host.step++;
                if (host.step < 4) host.next_ns = host.go_ns + cycles(sample_cycles[host.step]);
                else {
                    host.load_count++;
                    /* next GO: 84..90 cycles after this GO, sometimes later (raster wait) */
                    host.go_ns = host.go_ns + cycles(84 + rand() % 7) + ((rand() % 5 == 0) ? raster_delay() : 0);
                    host.state = 3; host.next_ns = host.go_ns;
                }
                break; }
            case 8: /* FB06: release DATA, then wait for CLK release */
                host_drive(t, false, false); host.state = 0; host.next_ns = t + cycles(8);
                break;
            case 10: /* EOF path: CLK must be pulled again within 100 polls of 11 cycles */
                if (!line_high(0, t)) { host.eof_ok = true; host.state = -1; }
                else if (++host.step >= 100) { host.eof_error = true; host.state = -1; }
                else host.next_ns = t + cycles(11);
                break;
            }
        }
    }
}

/* ------------------------------------------------------- HAL for device */

static void advance_device_cpu(void)
{
    now_ns += cpu_step_ns * random_between(0.5, 1.5);
    host_advance_to(now_ns);
}

jd_bus_levels_t jd_hal_read_bus(void)
{
    advance_device_cpu();
    jd_bus_levels_t levels = { !host_pulls_atn, line_high(0, now_ns), line_high(1, now_ns) };
    return levels;
}

void jd_hal_drive_bus(bool pull_clock, bool pull_data)
{
    advance_device_cpu();
    history_add(&device_history, now_ns, pull_clock, pull_data);
}

uint32_t jd_hal_now_ns(void)
{
    advance_device_cpu();
    return (uint32_t)(uint64_t)now_ns;
}

/* ---------------------------------------------------------------- tests */

static void start(scenario_t scenario, bool device_pull_clock, bool device_pull_data,
                  bool host_pull_clock, bool host_pull_data)
{
    memset(&host, 0, sizeof host);
    host.scenario = scenario; host.state = 0; host.next_ns = now_ns + random_between(1e3, 30e3);
    history_reset(&device_history, device_pull_clock, device_pull_data);
    history_reset(&host_history, host_pull_clock, host_pull_data);
}

static int failures, runs;

static void check(bool ok, const char *what, int value, double step, double rise, const char *system)
{
    runs++;
    if (!ok) {
        failures++;
        if (failures <= 20)
            printf("FAIL %-32s value=%3d cpu_step=%4.0fns rise=%4.0fns %s %s\n",
                   what, value, step, rise, system, host.failure ? host.failure : "");
    }
}

int main(void)
{
    srand(1);
    const double steps[] = { 20, 150, 600 };
    const double rises[] = { 100, 1000 };
    const struct { const char *name; double ns; } systems[] = { { "PAL", 1e9 / 985248.6 }, { "NTSC", 1e9 / 1022727.3 } };

    for (int s = 0; s < 2; s++)
    for (int st = 0; st < 3; st++)
    for (int r = 0; r < 2; r++) {
        host_cycle_ns = systems[s].ns; cpu_step_ns = steps[st]; rise_ns = rises[r];

        for (int repeat = 0; repeat < 3; repeat++)
        for (int value = 0; value < 256; value++) {
            /* device -> host */
            jd_send_status_t status = (jd_send_status_t)(value % 3);
            start(SCENARIO_TALK, true, false, false, true);
            jd_result_t result = jd_send_byte((uint8_t)value, status);
            host_advance_to(now_ns + 1e6);
            check(result == JD_OK && host.received_value == value && host.received_status == (int)status,
                  "talk byte", value, cpu_step_ns, rise_ns, systems[s].name);

            /* host -> device */
            start(SCENARIO_LISTEN, false, true, true, false);
            host.send_value = (uint8_t)value; host.send_eoi = (value % 2) == 1;
            uint8_t received = 0; bool eoi = false;
            result = jd_receive_byte(&received, &eoi);
            host_advance_to(now_ns + 1e6);
            check(result == JD_OK && received == value && eoi == host.send_eoi && host.ack_seen,
                  "listen byte", value, cpu_step_ns, rise_ns, systems[s].name);
        }

        /* LOAD: 5 blocks of 254 bytes (last one shorter), then end of file */
        for (int repeat = 0; repeat < 4; repeat++) {
            uint8_t file[1200];
            for (int i = 0; i < (int)sizeof file; i++) file[i] = (uint8_t)rand();
            start(SCENARIO_LOAD, true, false, false, false);
            jd_result_t result = jd_load_begin();
            int offset = 0;
            while (result == JD_OK && offset < (int)sizeof file) {
                int count = (int)sizeof file - offset; if (count > 254) count = 254;
                result = jd_load_send_block(file + offset, (size_t)count);
                offset += count;
            }
            if (result == JD_OK) result = jd_load_end_of_file();
            host_advance_to(now_ns + 3e6);
            bool same = host.load_count == (int)sizeof file && memcmp(host.load_bytes, file, sizeof file) == 0;
            check(result == JD_OK && same && host.blocks_seen == 5 && host.eof_ok && !host.eof_error,
                  "load file", repeat, cpu_step_ns, rise_ns, systems[s].name);
        }
    }
    printf("%d of %d simulated transfers passed\n", runs - failures, runs);
    return failures ? 1 : 0;
}
