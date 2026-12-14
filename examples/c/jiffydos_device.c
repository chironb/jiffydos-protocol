/*
 * jiffydos_device.c - portable reference implementation of the DEVICE side
 * of the JiffyDOS serial protocol. See jiffydos_device.h and
 * docs/jiffydos-protocol.md.
 *
 * Original code written for this specification. It does not contain or
 * derive from any JiffyDOS ROM code.
 */
#include "jiffydos_device.h"

/* ---------------------------------------------------------------- helpers */

static bool time_reached(uint32_t start_ns, uint32_t offset_ns)
{
    /* Wrap-safe: true once (now - start) >= offset. */
    return (uint32_t)(jd_hal_now_ns() - start_ns) >= offset_ns;
}

static void wait_until(uint32_t start_ns, uint32_t offset_ns)
{
    while (!time_reached(start_ns, offset_ns)) {
        /* busy wait: these windows are a few microseconds wide */
    }
}

static void wait_for(uint32_t duration_ns)
{
    wait_until(jd_hal_now_ns(), duration_ns);
}

/* Wait until a line (CLK or DATA) reaches the wanted level. Gives up on
 * ATN, and, if timeout_ns is not 0, after timeout_ns. If seen_at_ns is not
 * NULL it receives the time taken just BEFORE the read that saw the level:
 * the closest estimate of when the edge happened. That matters for GO
 * edges, because everything after GO is timed from it. */
static jd_result_t wait_for_line(bool watch_clock, bool want_high,
                                 uint32_t timeout_ns, uint32_t *seen_at_ns)
{
    uint32_t start_ns = jd_hal_now_ns();
    for (;;) {
        uint32_t before_read_ns = jd_hal_now_ns();
        jd_bus_levels_t bus = jd_hal_read_bus();
        if (!bus.atn_high) return JD_ATN;
        bool level = watch_clock ? bus.clock_high : bus.data_high;
        if (level == want_high) {
            if (seen_at_ns) *seen_at_ns = before_read_ns;
            return JD_OK;
        }
        if (timeout_ns != 0 && (uint32_t)(before_read_ns - start_ns) >= timeout_ns) return JD_TIMEOUT;
    }
}

static jd_result_t wait_for_data(bool want_high, uint32_t timeout_ns)
{
    return wait_for_line(false, want_high, timeout_ns, NULL);
}

/* Device -> host: a line RELEASED (high) means 1 (§4.3). So to send a 1 bit
 * we release the line, to send a 0 bit we pull it. */
static void put_talk_pair(bool clock_bit, bool data_bit)
{
    jd_hal_drive_bus(!clock_bit, !data_bit);
}

/* Put the four bit pairs of a device->host byte on the wires at the
 * scheduled times, counted from go_ns. Pair order: (b0,b1) (b2,b3) (b4,b5)
 * (b6,b7), CLK carries the even bit, DATA the odd bit. Used by both the
 * normal byte transfer and LOAD block mode (§6.2, §8.3). */
static void send_four_pairs(uint8_t value, uint32_t go_ns)
{
    static const uint32_t pair_time_ns[4] = {
        JD_TALK_PAIR1_NS, JD_TALK_PAIR2_NS, JD_TALK_PAIR3_NS, JD_TALK_PAIR4_NS
    };
    for (int pair_index = 0; pair_index < 4; pair_index++) {
        bool clock_bit = (value >> (2 * pair_index)) & 1;
        bool data_bit = (value >> (2 * pair_index + 1)) & 1;
        wait_until(go_ns, pair_time_ns[pair_index]);
        put_talk_pair(clock_bit, data_bit);
    }
}

/* ------------------------------------------------------------- detection */

bool jd_is_detection_for_me(uint8_t seven_bits, uint8_t my_device)
{
    uint8_t command = seven_bits & 0x7f;      /* bit 7 has not arrived yet */
    uint8_t command_type = command & 0x60;    /* 0x20 LISTEN, 0x40 TALK */
    uint8_t device_number = command & 0x1f;
    if (command_type != 0x20 && command_type != 0x40) return false;
    return device_number == my_device;
}

void jd_answer_detection(void)
{
    jd_hal_drive_bus(false, true);    /* pull DATA: "I speak JiffyDOS" */
    wait_for(JD_DETECT_HOLD_NS);
    jd_hal_drive_bus(false, false);   /* release; host now sends bit 7 */
}

/* ------------------------------------------------- device -> host (talk) */

void jd_talk_start_delay(void)
{
    wait_for(JD_TALK_START_DELAY_NS);
}

jd_result_t jd_send_byte(uint8_t value, jd_send_status_t status)
{
    /* 1. Ready: release CLK. The host is still pulling DATA. */
    jd_hal_drive_bus(false, false);

    /* 2. Wait (no time limit) for the host's GO: it releases DATA. */
    uint32_t go_ns = 0;
    jd_result_t result = wait_for_line(false, true, 0, &go_ns);
    if (result != JD_OK) return result;

    /* 3. Four bit pairs at fixed times after GO. */
    send_four_pairs(value, go_ns);

    /* 4. Status slot (§6.4). */
    wait_until(go_ns, JD_TALK_STATUS_NS);
    switch (status) {
    case JD_SEND_MORE:    jd_hal_drive_bus(true, false);  break; /* CLK low, DATA high */
    case JD_SEND_LAST:    jd_hal_drive_bus(false, true);  break; /* CLK high, DATA low */
    case JD_SEND_NO_DATA: jd_hal_drive_bus(false, false); break; /* both high */
    }

    if (status == JD_SEND_LAST) {
        /* While we pull DATA we cannot see the host's acknowledgement, so
         * hold the EOI status well past the host's sample, then return to
         * the talker idle state and look for the ack. */
        wait_until(go_ns, JD_TALK_EOI_HOLD_NS);
        jd_hal_drive_bus(true, false);
    } else {
        /* Give our own DATA release time to rise before watching for the
         * host pulling it (the host does so about 62-64 us after GO). */
        wait_until(go_ns, JD_TALK_ACK_WAIT_FROM_NS);
    }

    /* 5. Acknowledge: the host pulls DATA. */
    result = wait_for_data(false, JD_ACK_TIMEOUT_NS);
    if (status == JD_SEND_NO_DATA) jd_hal_drive_bus(false, false);
    return result;
}

/* ------------------------------------------------ host -> device (listen) */

jd_result_t jd_receive_byte(uint8_t *value, bool *end_or_identify)
{
    /* 1. Ready: release DATA. The host is pulling CLK. */
    jd_hal_drive_bus(false, false);

    /* 2. Wait (no time limit) for the host's GO: it releases CLK. */
    uint32_t go_ns = 0;
    jd_result_t result = wait_for_line(true, true, 0, &go_ns);
    if (result != JD_OK) return result;

    /* 3. Sample four bit pairs. Host -> device: a line PULLED (low) means 1,
     * and the pairs arrive as (b4,b5) (b6,b7) (b3,b1) (b2,b0) - CLK first,
     * DATA second in each pair (§4.3). */
    static const uint32_t sample_time_ns[4] = {
        JD_LISTEN_PAIR1_NS, JD_LISTEN_PAIR2_NS, JD_LISTEN_PAIR3_NS, JD_LISTEN_PAIR4_NS
    };
    static const uint8_t clock_bit_number[4] = { 4, 6, 3, 2 };
    static const uint8_t data_bit_number[4] = { 5, 7, 1, 0 };

    uint8_t received = 0;
    for (int pair_index = 0; pair_index < 4; pair_index++) {
        wait_until(go_ns, sample_time_ns[pair_index]);
        jd_bus_levels_t bus = jd_hal_read_bus();
        if (!bus.clock_high) received |= (uint8_t)(1u << clock_bit_number[pair_index]);
        if (!bus.data_high) received |= (uint8_t)(1u << data_bit_number[pair_index]);
    }

    /* 4. Status slot: CLK released = EOI (last byte), CLK pulled = more. */
    wait_until(go_ns, JD_LISTEN_STATUS_NS);
    bool eoi = jd_hal_read_bus().clock_high;

    /* 5. Acknowledge by pulling DATA; keep pulling it (= busy) until the
     * caller is ready for the next byte. */
    wait_until(go_ns, JD_LISTEN_ACK_NS);
    jd_hal_drive_bus(false, true);

    *value = received;
    *end_or_identify = eoi;
    return JD_OK;
}

/* ------------------------------------------------------- LOAD block mode */

jd_result_t jd_load_begin(void)
{
    /* After the TALK / 0x61 turnaround the device pulls CLK and the host
     * pulls DATA. Wait the customary delay, then wait for the host to
     * release DATA: that means it is waiting for our first block. */
    jd_hal_drive_bus(true, false);
    wait_for(JD_TALK_START_DELAY_NS);
    return wait_for_data(true, 0);
}

jd_result_t jd_load_send_block(const uint8_t *bytes, size_t count)
{
    jd_result_t result;

    /* 1. Block ready: pull DATA first, then release CLK (§8.2). The host
     * sees CLK go high, then checks DATA: low means "a block follows".
     * Keep DATA low long enough for a host that hits a badline. */
    jd_hal_drive_bus(true, true);
    jd_hal_drive_bus(false, true);
    wait_for(JD_LOAD_BLOCK_READY_HOLD_NS);

    for (size_t byte_index = 0; byte_index < count; byte_index++) {
        /* 2. Ready for this byte: both lines released. */
        jd_hal_drive_bus(false, false);
        result = wait_for_data(true, JD_ACK_TIMEOUT_NS);   /* let DATA settle high */
        if (result != JD_OK) return result;

        /* 3. GO: the host PULLS DATA (opposite of the normal byte). */
        uint32_t go_ns = 0;
        result = wait_for_line(false, false, 0, &go_ns);
        if (result != JD_OK) return result;

        /* The host checks CLK about 4 us after GO: it must still be high
         * here (it is - our first pair goes out at 7 us). */
        send_four_pairs(bytes[byte_index], go_ns);

        /* 4. After the host's last sample: either stay released for the next
         * byte (the loop does that) or show "block end" (CLK low). */
        wait_until(go_ns, JD_LOAD_AFTER_BYTE_NS);
        if (byte_index + 1 == count) {
            jd_hal_drive_bus(true, false);
        } else {
            jd_hal_drive_bus(false, false);
        }
    }

    /* 5. Block end handshake: the host tries to start another byte (pulls
     * DATA), sees CLK low, checks its STOP key, then releases DATA when it
     * is ready for the next block or the end of file. Waiting for both
     * edges makes a fast device safe (§8.4).
     *
     * Trap: we only just released DATA ourselves (it may have carried b7 =
     * 0). On a real bus it rises slowly, so first wait until it actually
     * reads high - otherwise our own falling echo looks like the host. */
    result = wait_for_data(true, JD_ACK_TIMEOUT_NS);
    if (result != JD_OK) return result;
    result = wait_for_data(false, 0);
    if (result != JD_OK) return result;
    return wait_for_data(true, 0);
}

jd_result_t jd_load_end_of_file(void)
{
    /* End of file: CLK released with DATA released, then CLK pulled again
     * within the host's 1.1 ms window (§8.5). */
    jd_hal_drive_bus(false, false);
    wait_for(JD_LOAD_EOF_PULSE_NS);
    jd_hal_drive_bus(true, false);
    wait_for(JD_LOAD_EOF_PULSE_NS);
    jd_hal_drive_bus(false, false);
    return JD_OK;
}
