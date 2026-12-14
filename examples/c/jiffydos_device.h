/*
 * jiffydos_device.h - portable reference implementation of the DEVICE side
 * of the JiffyDOS serial protocol (the side a disk drive, SD2IEC-style
 * device, bus bridge or printer interface plays).
 *
 * Companion to docs/jiffydos-protocol.md. Section numbers (§) refer to it.
 *
 * This is reference code: it favours clarity over speed and has been
 * verified only in simulation (tests/sim_test.c), not yet on hardware.
 *
 * Integration in one paragraph:
 *   Your firmware already speaks the standard Commodore serial protocol.
 *   While receiving a command byte under ATN, when 7 bits have arrived and
 *   the host has not released CLK for bit 7 within JD_DETECT_TIMEOUT_NS,
 *   call jd_is_detection_for_me(); if it says yes, call
 *   jd_answer_detection() and remember "JiffyDOS active" until the next ATN
 *   (§5). While that flag is set, move DATA bytes with jd_send_byte() /
 *   jd_receive_byte() instead of the standard byte routines (§6, §7), and
 *   serve TALK with secondary address 0x61 with the jd_load_*() calls (§8).
 *   Command bytes under ATN always use the standard protocol.
 *
 * Run the byte functions with interrupts disabled: the timed sections last
 * under 100 microseconds each.
 */
#ifndef JIFFYDOS_DEVICE_H
#define JIFFYDOS_DEVICE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* ------------------------------------------------------------------------
 * Hardware abstraction: provide these three functions for your board.
 * ------------------------------------------------------------------------ */

/* Current level of the three bus lines. true = line is HIGH (released by
 * everybody), false = line is LOW (somebody pulls it). Read the real wire,
 * not your own output latch. */
typedef struct {
    bool atn_high;
    bool clock_high;
    bool data_high;
} jd_bus_levels_t;

jd_bus_levels_t jd_hal_read_bus(void);

/* Pull (true) or release (false) CLK and DATA. The bus is open-collector:
 * "release" must mean "stop driving" (high impedance or open-drain off),
 * never "drive high". */
void jd_hal_drive_bus(bool pull_clock, bool pull_data);

/* Free-running nanosecond counter. May wrap; only differences are used.
 * Resolution of 1 microsecond or better is required; 100 ns or better is
 * recommended. */
uint32_t jd_hal_now_ns(void);

/* ------------------------------------------------------------------------
 * Timing constants (nanoseconds). Values come from tools/timing_model.py;
 * see §9 of the spec for how they were chosen and their margins.
 * ------------------------------------------------------------------------ */

/* Device -> host byte: when to put each item on the wires, after GO. */
#define JD_TALK_PAIR1_NS          7000u
#define JD_TALK_PAIR2_NS         20500u
#define JD_TALK_PAIR3_NS         31000u
#define JD_TALK_PAIR4_NS         41500u
#define JD_TALK_STATUS_NS        52500u
#define JD_TALK_ACK_WAIT_FROM_NS 58000u  /* start looking for the host ack */
#define JD_TALK_EOI_HOLD_NS      80000u  /* keep EOI status until here */

/* Host -> device byte: when to sample each item, after GO. */
#define JD_LISTEN_PAIR1_NS       17000u
#define JD_LISTEN_PAIR2_NS       29000u
#define JD_LISTEN_PAIR3_NS       40500u
#define JD_LISTEN_PAIR4_NS       53000u
#define JD_LISTEN_STATUS_NS      67000u
#define JD_LISTEN_ACK_NS         70000u  /* pull DATA; host checks at >= 77.2 us */

/* LOAD block mode. */
#define JD_LOAD_AFTER_BYTE_NS    60000u  /* release lines / show block end */
#define JD_LOAD_BLOCK_READY_HOLD_NS 80000u
#define JD_LOAD_EOF_PULSE_NS    100000u

/* Detection and start-up. */
#define JD_DETECT_TIMEOUT_NS    200000u  /* no CLK release for bit 7 this long */
#define JD_DETECT_HOLD_NS       100000u  /* pull DATA this long to answer */
#define JD_TALK_START_DELAY_NS  360000u  /* after turnaround, before 1st byte */

/* How long to wait for a host acknowledgement before giving up. */
#define JD_ACK_TIMEOUT_NS      2000000u

/* ------------------------------------------------------------------------
 * API
 * ------------------------------------------------------------------------ */

typedef enum {
    JD_OK = 0,
    JD_ATN,      /* host pulled ATN: abort and run your normal ATN handling */
    JD_TIMEOUT   /* host did not acknowledge in time */
} jd_result_t;

typedef enum {
    JD_SEND_MORE,     /* more bytes follow */
    JD_SEND_LAST,     /* this is the last byte (EOI) */
    JD_SEND_NO_DATA   /* error / file not found: host sets ST = $42 (§6.4) */
} jd_send_status_t;

/* §5 Detection. seven_bits = the first seven bits of the command byte
 * (bit 0 first, as received). Returns true if they form TALK or LISTEN to
 * my_device (0..30). */
bool jd_is_detection_for_me(uint8_t seven_bits, uint8_t my_device);

/* §5 Pull DATA for JD_DETECT_HOLD_NS, then release it. Call only after the
 * timeout has expired with CLK still pulled by the host. */
void jd_answer_detection(void);

/* §6 Send one byte to the host (device is talker). Precondition: the
 * device is pulling CLK, the host is pulling DATA (normal talker idle). For
 * the first byte after a TALK turnaround, call jd_talk_start_delay() first.
 * After JD_SEND_MORE / JD_SEND_LAST the device is left pulling CLK. With
 * JD_SEND_NO_DATA it is left with both lines released. */
jd_result_t jd_send_byte(uint8_t value, jd_send_status_t status);
void jd_talk_start_delay(void);

/* §7 Receive one byte from the host (device is listener). Precondition:
 * the device is pulling DATA, the host is pulling CLK. On return the
 * device is pulling DATA again (busy) until the next call. */
jd_result_t jd_receive_byte(uint8_t *value, bool *end_or_identify);

/* §8 LOAD block mode (after TALK with secondary address 0x61). Send the
 * file starting at offset 2: the host already has the two load-address
 * bytes. Call jd_load_begin() once, then jd_load_send_block() for each
 * block (1..255 bytes is safe; 254 matches a real drive), then
 * jd_load_end_of_file(). */
jd_result_t jd_load_begin(void);
jd_result_t jd_load_send_block(const uint8_t *bytes, size_t count);
jd_result_t jd_load_end_of_file(void);

#endif
