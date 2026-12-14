# The JiffyDOS Serial Bus Protocol

### A specification for people building new devices that speak it

**Version 1.0-draft** · 2026-12-14 · Chiron Bramberger / Chiron-Studios, with Claude (Anthropic)

> **Status of this document.** This is a first edition. Everything in it was
> derived from written analyses of the original ROMs and cross-checked against
> three independent device implementations, and the reference code in this
> repository passes simulation tests built from these numbers. **None of it has
> yet been confirmed with an oscilloscope or logic analyzer on real hardware for
> this document.** Statements that still need a measurement are marked
> **[MEASURE]** and collected in §12. Please treat the numbers as well-founded
> but not yet field-verified, and report corrections (§14).

---

## Contents

1. [Introduction and scope](#1-introduction-and-scope)
2. [How to read this document](#2-how-to-read-this-document)
3. [Background: the Commodore serial bus in brief](#3-background-the-commodore-serial-bus-in-brief)
4. [JiffyDOS at a glance](#4-jiffydos-at-a-glance)
5. [Detection: how host and device agree to use JiffyDOS](#5-detection-how-host-and-device-agree-to-use-jiffydos)
6. [Sending a byte from the device to the host](#6-sending-a-byte-from-the-device-to-the-host)
7. [Sending a byte from the host to the device](#7-sending-a-byte-from-the-host-to-the-device)
8. [LOAD block mode](#8-load-block-mode)
9. [Timing reference](#9-timing-reference)
10. [Implementation guide](#10-implementation-guide)
11. [Pitfalls and lessons learned](#11-pitfalls-and-lessons-learned)
12. [Verification checklist: what to measure](#12-verification-checklist-what-to-measure)
13. [Known gaps and future work](#13-known-gaps-and-future-work)
14. [Sources, credits and how to contribute](#14-sources-credits-and-how-to-contribute)
- [Appendix A: Glossary](#appendix-a-glossary)
- [Appendix B: One-page quick reference](#appendix-b-one-page-quick-reference)

---

## 1. Introduction and scope

JiffyDOS is a replacement ROM for Commodore 8-bit computers and disk drives.
It dates from the mid-1980s, was long sold by Creative Micro Designs (CMD),
and is sold today by RETRO Innovations ([jiffydos.com](https://www.jiffydos.com/)). Among other
things it speeds up the serial bus between a Commodore 64 and its drives by
about ten times when both ends have JiffyDOS. Loading a 202-block file takes
about 127 seconds on a stock 1541 and about 13 seconds with JiffyDOS on both
the C64 and the drive (Jochen Adler's measurements, see §14).

Today the fast serial protocol is spoken by much more than the original ROMs:
SD2IEC-family devices, bus bridges and adapters, microcontroller libraries and
emulators. Every one of those had to reconstruct the protocol from ROM
analysis and source code. This document gathers that knowledge in one place.

**This document is for you if** you want to build a *new* device that speaks
the JiffyDOS protocol: a disk drive replacement, a bus bridge (such as an
IEC to IEEE-488 adapter), a network or SD card device, a test instrument, a
PC interface in the style of the ZoomFloppy, or your own C64-side software
that talks to JiffyDOS devices directly.

**In scope**

- The serial-bus protocol: how the host and a device discover that both
  speak JiffyDOS, how bytes move in both directions, and the LOAD block mode.
- Exact timing, with the reasoning behind every number.
- Implementation guidance, reference code in C, Raspberry Pi Pico PIO and
  6502 assembly, and a checklist of measurements to confirm it all.

**Out of scope**

- Recreating JiffyDOS itself. The KERNAL and drive ROM features (the DOS
  wedge, function keys, file copier, `@` commands and so on) are not
  described here. This document contains **no JiffyDOS ROM code**; ROM
  addresses appear only as references into the published analyses.
- The standard Commodore serial protocol, except where JiffyDOS changes it.
  §3 summarises it and points to good references.
- Other fast protocols (Commodore's Fast Serial for the 128 and 1571,
  DolphinDOS, SpeedDOS and the many software fastloaders).

Why publish this? More devices that speak JiffyDOS make a JiffyDOS ROM more
useful to own. The protocol is a fact about how the bus behaves; the ROMs that
implement it remain RETRO Innovations' product.

---

## 2. How to read this document

### 2.1 Words with a fixed meaning

| Term | Meaning in this document |
|---|---|
| **Host** | The computer: the C64. In Commodore terms, the *controller*. It owns ATN. |
| **Device** | Anything else on the bus: drive, printer, adapter, your new gadget. |
| **Talker / listener** | The side sending / receiving data bytes at this moment. The host can be either. |
| **Pull** a line | Drive it low (to 0 V). Any participant can pull any line it owns. |
| **Release** a line | Stop driving it. It then floats high (5 V) through pull-up resistors, unless somebody else pulls it. |
| **High / low** | The voltage actually on the wire. *Released* means "not driving"; the line is only high if *everyone* has released it. |
| **GO** | The single edge with which the host starts a timed transfer. Every timing in §6 to §8 is counted from it. |
| **Cycle** | One host CPU clock cycle. PAL C64: 1.014973 µs. NTSC C64: 0.977778 µs. |

The original Commodore and JiffyDOS documentation, and Jochen Adler's
analyses, use *active* for pulled and *inactive* for released. Commodore's
signal names (`ATN`, `CLK`, `DATA`) are kept, written without the overbars.

### 2.2 How sure is each statement?

Each important statement carries one of these marks:

| Mark | Meaning |
|---|---|
| **[V]** | Verified: at least two independent sources agree (for example the ROM analysis *and* a working device implementation). |
| **[S]** | Single source. Believed correct, not independently confirmed. |
| **[D]** | Derived in this document by calculation from [V] facts. The calculation is shown or lives in `tools/timing_model.py`. |
| **[MEASURE]** | Needs confirming on real hardware. Listed in §12. |

### 2.3 Where the numbers come from

All host timings are **C64 CPU cycle counts**: "the host samples the bus 16
cycles after GO" means 16 cycles from the instruction that writes GO to
`$DD00` to the instruction that reads `$DD00`, counted at the moment each
instruction touches the port. Microsecond values are those cycle counts
converted with the PAL and NTSC clock rates. Every number in §9 and every
diagram is generated by one script, `tools/timing_model.py`, so they cannot
drift apart.

---

## 3. Background: the Commodore serial bus in brief

The C64 talks to drives and printers over a 6-pin DIN cable usually called
the IEC bus. Three signals matter here:

- **ATN** (attention). Only the host drives it. While ATN is low, every byte
  on the bus is a *command* (LISTEN, TALK, secondary address and so on), and
  every device must take part.
- **CLK** (clock) and **DATA**. Both the host and the devices can pull them.

All three are **open-collector** lines: each participant can only pull a line
low or let go of it; a resistor pulls it high when nobody pulls. This is what
lets several devices share one wire without fighting, and it is why "the
line is high" really means "*nobody* is pulling it". A device must never
drive a line high. **[V]**

Standard byte transfer (the part JiffyDOS replaces) works like this in
outline: the talker releases CLK to say "ready to send"; every listener
releases DATA to say "ready for data"; then the talker sends eight bits,
least significant first, each one put on DATA while CLK is pulled and marked
valid by releasing CLK; at the end the listener pulls DATA to acknowledge the
byte. The last byte of a transmission is flagged (EOI, "end or identify") by
the talker simply waiting more than 200 µs before sending it, which the
listener acknowledges with a short DATA pulse. Every bit has a handshake, and
the routines in the stock KERNAL and 1541 ROM are slow, which together give
the bus its notorious speed of roughly 400 bytes per second. **[V]**

Michael Steil's article series on pagetable.com is the best modern
description of the standard protocol
([overview](https://www.pagetable.com/?p=1018),
[IEEE-488](https://www.pagetable.com/?p=1023)). The rest of this document
assumes the standard protocol is already implemented.

**C64 hardware detail you will meet again** **[V]**: the serial port is CIA 2
port A at `$DD00`. Writing a 1 to bit 3, 4 or 5 *pulls* ATN, CLK or DATA (the
outputs pass through an inverter). Reading bit 6 gives the CLK level and bit
7 the DATA level, *not* inverted (1 = high). Bits 0 to 2 belong to the VIC
bank select and the user port and must be preserved. The 1541's port at
`$1800` is inverted on both inputs and outputs.

---

## 4. JiffyDOS at a glance

### 4.1 What changes and what stays

| Part of the protocol | Standard | With JiffyDOS |
|---|---|---|
| ATN and command bytes (LISTEN, TALK, secondary addresses, UNLISTEN, UNTALK) | standard | **standard**, plus a pause before bit 7 of each command byte used for detection (§5) **[V]** |
| Turnaround (host and device swap talker and listener roles after TALK) | standard | **standard** **[V]** |
| Data bytes, device → host | 1 bit per handshake, ~400 B/s | **2 bits at a time, timed**, one handshake per byte (§6) **[V]** |
| Data bytes, host → device | 1 bit per handshake | **2 bits at a time, timed** (§7) **[V]** |
| End of transmission (EOI) | timing gap before the last byte | **status slot after every byte** (§6.4, §7.4) **[V]** |
| LOAD | byte by byte | **block mode**: no handshake per byte at all (§8) **[V]** |
| SAVE | byte by byte | JiffyDOS byte transfer (§7); no special mode **[S]** |

### 4.2 The core idea: two bits per step, timed by counting cycles

In a JiffyDOS byte, nobody handshakes individual bits. After one starting
edge (GO), the sender puts **two bits at once** on the wires, one on CLK and
one on DATA, four times in a row, and the receiver reads the wires at fixed
moments that both sides know in advance. A byte takes about 60 µs instead of
about 1 ms. **[V]**

The price is that both sides must hit their marks to within a few
microseconds. On the C64 that means: interrupts off, sprites off (sprite DMA
steals CPU cycles), and never letting a *badline* (a raster line on which the
VIC chip stalls the CPU for about 40 cycles to fetch screen data) fall inside
a transfer. The JiffyDOS KERNAL waits for a safe raster position before every
GO. **[V]** A device sees none of that directly, but it explains why the time
between "device ready" and GO varies, and why a device must never assume GO
will come quickly.

### 4.3 The bit-pair encodings (memorise this table)

The two directions use **different bit orders and opposite polarities**.
This asymmetry falls out of how the C64 and 1541 code was optimised, and it
is the single most common source of bugs. **[V]** (Jochen Adler's ROM
analysis; IECDevice; sd2iec; this repository's simulations.)

| | Device → host (§6, §8) | Host → device (§7) |
|---|---|---|
| A **1 bit** is sent as | line **released (high)** | line **pulled (low)** |
| Pair 1 (CLK, DATA) | (b0, b1) | (b4, b5) |
| Pair 2 (CLK, DATA) | (b2, b3) | (b6, b7) |
| Pair 3 (CLK, DATA) | (b4, b5) | (b3, b1) |
| Pair 4 (CLK, DATA) | (b6, b7) | (b2, b0) |

b0 is the least significant bit.

> **Worked check.** `$A5` = b7..b0 = 1 0 1 0 0 1 0 1. Device → host: pair 1
> carries b0 = 1 on CLK (released) and b1 = 0 on DATA (pulled). Host →
> device: pair 1 carries b4 = 0 on CLK (released) and b5 = 1 on DATA
> (pulled). §7.3 walks through a whole byte.

---

## 5. Detection: how host and device agree to use JiffyDOS

### 5.1 The idea

The host cannot simply start talking fast: an ordinary drive would be
confused. Instead, the JiffyDOS host adds a question to every command byte
it sends under ATN, in a way that ordinary devices ignore: after the 7th
bit, it **pauses before sending bit 7** and watches DATA. A JiffyDOS device
that notices the pause, and sees that the byte is TALK or LISTEN for its own
device number, answers by pulling DATA for a moment. **[V]**

![Detection timing diagram](diagrams/detection.svg)

*Figure 1. Detection, to scale from the end of bit 6. Generated by
`tools/timing_model.py`.*

### 5.2 Step by step

All of this happens inside an ordinary command byte under ATN, using the
standard bit handshake for bits 0 to 6 and bit 7.

1. The host sends bits 0 to 6 of the command byte normally. At the end of
   bit 6 it pulls CLK and releases DATA, exactly as between any two bits.
   **[V]**
2. **The host holds CLK pulled** instead of starting bit 7, and polls DATA
   for 31 loops of 12 cycles: 372 cycles, about 364 µs (NTSC) to 378 µs
   (PAL), longer if a badline intervenes. **[V]** (ROM analysis: C64 `$F8F9`
   to `$F903`.)
3. **The device** has received 7 bits and is waiting for CLK to be released
   for bit 7. If that does not happen within a timeout, it checks the 7 bits
   it has. Real devices use 200 to 218 µs (§9.4). **[V]**
4. If the 7 bits are **LISTEN or TALK addressed to this device** (`$20` +
   device number or `$40` + device number; bit 7 of those commands is always
   0, so 7 bits suffice), the device **pulls DATA for about 100 µs**, then
   releases it. **[V]** It also remembers "JiffyDOS active".
5. The host, if it saw DATA go low within its polling window, **waits (with
   no time limit) until DATA is released again**, records that this device
   speaks JiffyDOS, then sends bit 7. **[V]**
6. The rest of the command byte, and the rest of the ATN sequence (secondary
   address and so on), proceed in the standard way. **[V]**

### 5.3 Rules that follow

- **Only TALK and LISTEN to your own number get an answer.** The host pauses
  on *every* command byte, including secondary addresses, UNLISTEN and
  UNTALK. Do not answer those. **[V]** (Answering would make the host believe
  JiffyDOS is active for the wrong reason.)
- **The agreement lasts until the next ATN.** The 1541 clears its flag at
  every ATN, and the C64 clears its own at the start of every TALK and
  LISTEN; it is negotiated again each time. **[V]** A device should set
  "JiffyDOS active" when it answers and clear it whenever ATN is next pulled.
- **Hold time.** The 1541 holds DATA about 101 µs. sd2iec copies that;
  IECDevice uses 80 µs; Jochen Adler's IEC2IEEE firmware uses 410 µs. All
  work. Hold at least ~60 µs so the host cannot miss it even if a badline
  stalls its polling loop, and not much more than a few hundred µs, because
  the host waits for the release before it can continue. **Recommended: 100
  µs.** **[V]** (Jochen's prose gives 405 µs for the 1541; sd2iec's authors
  note that the ROM code shows only about 101 µs. This document follows the
  code.)
- **A host without JiffyDOS never pauses**, so a JiffyDOS device behaves
  exactly like a standard device with it. **[V]**
- **A JiffyDOS host with a standard device** pauses about 400 µs on every
  command byte and then carries on with the standard protocol. Jochen
  measured that sending data bytes to a standard drive is in fact *slower*
  with a JiffyDOS KERNAL (146 ms instead of 117 ms per 100 bytes). **[S]**

### 5.4 What the host remembers

On a C64 with the JiffyDOS KERNAL, zero-page location **`$A3`** holds the
result: **bit 6 = 1** means "the device addressed by the last TALK or LISTEN
answered; use the JiffyDOS byte routines". Bit 7 is the EOI flag, and during
LOAD it also marks block mode. **[S]** (Jochen Adler, "C64 JIFFYDOS
Memorymap", 1999.) `$A3` is cleared at the start of every TALK and LISTEN, so
read it straight after the LISTEN and before the UNLISTEN.
`examples/6502/jd_kernal_probe.s` does exactly that. On a stock KERNAL `$A3`
is a scratch byte of the serial routines, and its bit 6 means nothing.

### 5.5 Detection recipe for a device

```text
while receiving a command byte under ATN:
    for bit_number in 0..7:
        if bit_number == 7 and jiffydos_enabled:
            if CLK stays low for DETECT_TIMEOUT (200 us) after bit 6 ended:
                if first_seven_bits is LISTEN or TALK to my number:
                    pull DATA; wait DETECT_HOLD (100 us); release DATA
                    jiffydos_active = true
        receive the bit in the standard way
on every falling edge of ATN:
    jiffydos_active = false
```

Reference: `jd_is_detection_for_me()` and `jd_answer_detection()` in
`examples/c/jiffydos_device.c`.

---

## 6. Sending a byte from the device to the host

This is the transfer used whenever the device is the talker and JiffyDOS is
active: reading a file byte by byte, reading the error channel, reading the
directory, and the first two bytes of a LOAD.

![Device to host byte timing diagram](diagrams/byte-device-to-host.svg)

*Figure 2. One byte from device to host, to scale. Dashed lines: the moments
the host reads the bus (green NTSC, purple PAL). Orange ticks: this
document's recommended change times. Grey: where a real 1541 changes the
lines. Generated by `tools/timing_model.py`.*

### 6.1 Starting state

Between bytes, as in the standard protocol after a turnaround: **the device
pulls CLK** and **the host pulls DATA**. **[V]**

Before the *first* JiffyDOS byte after the TALK turnaround, the 1541 waits
about 360 µs, and sd2iec copies this "to make sure the C64 is" in its receive
routine. Whether a shorter delay would also work has not been established.
**Recommended: wait 360 µs.** **[V]** for the 1541 and sd2iec behaviour,
**[S]** for the reason. **[MEASURE]** (M5).

### 6.2 The sequence

1. **Device ready:** the device releases CLK. **[V]**
2. The host waits (no time limit) for CLK to go high, then waits for a
   badline-safe raster position (§4.2), which can take a large fraction of a
   millisecond, plus 1.25 ms if it had to switch sprites off. **[V]**
3. **GO:** the host releases DATA. **[V]**
4. The device puts the four bit pairs on the wires, one after another (§4.3:
   CLK carries the even bit, DATA the odd bit, released = 1). **[V]**
5. The device puts the **status** on the wires (§6.4). **[V]**
6. The host samples pairs 1 to 4 at 16, 26, 37 and 48 cycles after GO, and
   the status at 59 cycles. **[V]**
7. **Acknowledge:** at 63 cycles the host pulls DATA again. **[V]**
8. The device sees DATA low and goes back to the starting state (pulls CLK),
   ready for the next byte. **[V]**

### 6.3 When to change the lines

The device's lines must be stable at each host sample, on PAL *and* NTSC
machines. A change must therefore land **after the PAL sample of the
previous item** (the later of the two) and **before the NTSC sample of the
item being set** (the earlier). **[D]**

| Item | May change after | Must be stable by | Window | **Recommended** | Real 1541 |
|---|---:|---:|---:|---:|---:|
| pair 1 (b0, b1) | 0 (GO) | 15.64 µs | 15.6 µs | **7.0 µs** | 6–13 µs |
| pair 2 (b2, b3) | 16.24 µs | 25.42 µs | 9.2 µs | **20.5 µs** | 16–23 µs |
| pair 3 (b4, b5) | 26.39 µs | 36.18 µs | 9.8 µs | **31.0 µs** | 27–34 µs |
| pair 4 (b6, b7) | 37.55 µs | 46.93 µs | 9.4 µs | **41.5 µs** | 37–44 µs |
| status | 48.72 µs | 57.69 µs | 9.0 µs | **52.5 µs** | 48–55 µs |

The recommended times sit in the middle of each window, moved 0.5 µs earlier
to allow for the device's own reaction time to GO and for the slow rising
edges of the bus. That leaves **3.8 to 5.4 µs of margin on both sides.**
**[D]**

**Why does a real 1541 work with less?** Its waiting loop takes 7 µs, so it
reacts to GO anywhere from 0 to 7 µs late. In its earliest case it changes
pair 2 at 16 µs, the very moment a C64 samples pair 1. Jochen Adler pointed
this out and concluded that the 1541 relies on the propagation delays of the
chips and the cable (about 0.5 µs each way). That works, but it explains a
real bug he documented: a **PAL C128 with its internal 1571**, on a very
short internal cable, sometimes reads the status instead of bits 6 and 7.
**[S]** A new device has no reason to copy those tight edges; the
recommended times give it a margin the 1541 never had.

### 6.4 The status slot: more, last (EOI), or error

At about 52.5 µs the device shows one of three states, and the host reads
them at 59 cycles: **[V]**

| CLK | DATA | Meaning | Host result |
|---|---|---|---|
| pulled | released | **More** bytes follow | normal byte |
| released | pulled | **Last** byte (EOI) | byte, and ST bit 6 ($40) set |
| released | released | **Error / no data** (for example file not found) | ST = $42 (EOI + read time-out) |

Two consequences that are easy to miss:

- **EOI hides the acknowledgement.** In the EOI case the device itself pulls
  DATA, so it cannot see the host pull DATA at 63 cycles. The 1541 holds the
  EOI state for about 33 µs more, then releases DATA and pulls CLK (the normal
  "between bytes" state) and only then looks for the acknowledgement, which
  is already there. **Recommended:** hold EOI until 80 µs after GO, then
  switch to CLK pulled / DATA released, then wait for DATA low. **[V]**
  (sd2iec holds it about 50 µs; IECDevice releases DATA at about 62 µs. Both
  work, but 62 µs is only about 2 µs after a PAL host's sample.)
- **The "more" state already *is* the next starting state** (CLK pulled), so
  after the acknowledgement the device is immediately ready for the next
  byte. **[V]**

### 6.5 Acknowledgement and the "own echo" trap

The host pulls DATA at 63 cycles (61.6 to 63.9 µs). Before looking for that,
the device must make sure the DATA level it sees is no longer its own: if
pair 4 or an EOI status had DATA pulled, the line takes a moment to rise
after release (the bus is pulled up through resistors against the cable's
capacitance). **Start looking for the acknowledgement at about 58 µs**, or
better, wait until DATA has actually read high once. **[D]** See §11.1.

---

## 7. Sending a byte from the host to the device

Used whenever the host is the talker and JiffyDOS is active: writing a file
(SAVE included), sending commands to channel 15, the filename of an OPEN.

![Host to device byte timing diagram](diagrams/byte-host-to-device.svg)

*Figure 3. One byte from host to device, to scale. Dashed lines: when the
host changes the lines (green NTSC, purple PAL). Orange ticks: this
document's recommended sample times and acknowledgement. Generated by
`tools/timing_model.py`.*

### 7.1 Starting state

Between bytes: **the host pulls CLK** and **the device pulls DATA** (busy).
**[V]**

### 7.2 The sequence

1. **Device ready:** the device releases DATA. **[V]**
2. The host waits (no time limit) for DATA high, then for a badline-safe
   raster position. **[V]**
3. **GO:** the host releases CLK. **[V]**
4. The host puts four bit pairs on the wires at 11, 24, 35 and 48 cycles
   after GO (§4.3: here **pulled = 1**, and the pairs are (b4,b5), (b6,b7),
   (b3,b1), (b2,b0) as (CLK, DATA)). **[V]**
5. **Status:** at 61 cycles (60 for EOI) the host releases DATA and either
   pulls CLK (more bytes follow) or leaves CLK released (**this is the last
   byte, EOI**). **[V]**
6. At 76 cycles (75 for EOI) the host pulls CLK again. **[V]**
7. **Acknowledge:** the device must pull DATA before the host checks it at
   80 cycles (79 for EOI); otherwise the host reports a time-out. **[V]**
8. The device keeps DATA pulled until it is ready for the next byte. **[V]**

### 7.3 Worked example: the host sends `$A5`

`$A5` = `1010 0101`: b7=1 b6=0 b5=1 b4=0 b3=0 b2=1 b1=0 b0=1. Pulled = 1.

| Pair | Bits (CLK, DATA) | CLK | DATA |
|---|---|---|---|
| 1 | (b4, b5) = (0, 1) | released | pulled |
| 2 | (b6, b7) = (0, 1) | released | pulled |
| 3 | (b3, b1) = (0, 0) | released | released |
| 4 | (b2, b0) = (1, 1) | pulled | pulled |

The device reassembles: b4=0, b5=1, b6=0, b7=1, b3=0, b1=0, b2=1, b0=1 →
`1010 0101` = `$A5`.

### 7.4 When to sample

Each pair is on the wires from the host's PAL write (the later one) until its
NTSC write of the next item (the earlier one): **[D]**

| Item | Valid from | Valid until | Window | **Recommended sample** | Real 1541 samples |
|---|---:|---:|---:|---:|---:|
| pair 1 (b4, b5) | 11.16 µs | 23.47 µs | 12.3 µs | **17.0 µs** | 13–20 µs |
| pair 2 (b6, b7) | 24.36 µs | 34.22 µs | 9.9 µs | **29.0 µs** | 26–33 µs |
| pair 3 (b3, b1) | 35.52 µs | 46.93 µs | 11.4 µs | **40.5 µs** | 37–44 µs |
| pair 4 (b2, b0) | 48.72 µs | 58.67 µs | 9.9 µs | **53.0 µs** | 50–57 µs |
| status (CLK) | 61.91 µs | 73.33 µs | 11.4 µs | **67.0 µs** | 63–70 µs |
| acknowledge | | host checks at ≥ 77.24 µs | | **pull DATA at 70.0 µs** | 69–76 µs |

Margins: 4.3 to 6.5 µs on every sample, 7.2 µs on the acknowledgement. **[D]**

> **A note on EOI and a disagreement between sources.** The MEGA65 Open ROMs
> notes say the host signals EOI in this direction by *delaying* its CLK
> release. The ROM analysis, the 1541's receive code, sd2iec and IECDevice
> all agree instead on the **status slot** described above: CLK released at
> 60 cycles means EOI. This document follows the majority, which is also
> what the drive ROM actually tests. **[V]** **[MEASURE]** (M7 in §12).

---

## 8. LOAD block mode

LOAD is where JiffyDOS gets most of its speed. Once a file is open, the drive
streams whole blocks with **no handshake per byte at all**: each byte costs
the host as little as 84 cycles. **[V]**

### 8.1 How LOAD switches into block mode

The JiffyDOS host loads a file like this: **[V]** (ROM analysis, C64
`$F4B8` onwards and `$F179` to `$F19C`; sd2iec; IECDevice.)

1. LISTEN, OPEN with secondary address 0 and the filename, UNLISTEN.
   (Standard protocol for commands; JiffyDOS bytes for the filename.)
2. TALK, secondary address `$60` (channel 0). Read the **two load-address
   bytes** with ordinary JiffyDOS bytes (§6).
3. If JiffyDOS is active, the load address is `$0400` or above, and the
   filename does not start with `$` (a directory listing), the host sends
   **UNTALK, then TALK with secondary address `$61`**. A TALK with `$61` is
   meaningless in the standard protocol (`$61` is the secondary address for
   SAVE), so it is used as the signal "switch to block mode". **[V]**
4. Otherwise it continues with ordinary JiffyDOS bytes, which is still much
   faster than standard. **[V]**

**Rules for the device:**

- Enter block mode when JiffyDOS is active and you receive **TALK with
  secondary address `$61`**. **[V]**
- **Stream the file from offset 2**, after the load address, regardless of
  how many bytes you sent on channel 0. When the host sent UNTALK after the
  second byte, a third byte may already have been prepared or even partly
  sent. sd2iec resets its buffer position for exactly this reason. **[V]**
- VERIFY uses the same mechanism; the host compares instead of storing. The
  device does not need to know. **[S]**

### 8.2 Block-level sequence

The file goes out in blocks. A real drive sends one disk sector per block
(254 data bytes; 252 in the first, because of the two load-address bytes).
The host does not care how long a block is: it only reacts to the block
markers. **[V]** for the host behaviour, **[D]** for the conclusion that any
length from 1 to 255 bytes works.

| Step | Host | Device | Notes |
|---|---|---|---|
| 0 | listener idle after the turnaround: pulls DATA | talker idle: pulls CLK | standard turnaround **[V]** |
| 1 | prepares, then **releases DATA** (C64 `$FB06`) and waits for CLK high | waits ~360 µs, then waits for DATA high | **[V]** |
| 2 | | **Block ready:** pull DATA *first*, then release CLK | order matters: the host checks DATA right after it sees CLK high **[V]** |
| 3 | sees CLK high, then DATA low: "a block follows" | holds DATA low **≥ 80 µs** | a badline can delay the host's DATA check by ~43 µs **[V]** |
| 4 | waits for DATA high | releases DATA (both lines released): "first byte ready" | **[V]** |
| 5 | bytes, §8.3 | bytes, §8.3 | |
| 6 | | after the last byte of the block: **CLK pulled, DATA released** ("block end") | **[V]** |
| 7 | tries to start another byte (pulls DATA), sees CLK low | | **[V]** |
| 8 | checks the STOP key, then **releases DATA** (`$FB06` again) and waits for CLK high | waits for DATA low, then DATA high (§8.4) | **[V]** for host; device rule **[D]** |
| 9 | | next block: back to step 2. Or end of file: §8.5 | |

### 8.3 One byte inside a block

The bit pairs, their order and their polarity are exactly those of §6 (device
→ host, released = 1, pairs (b0,b1) (b2,b3) (b4,b5) (b6,b7)), and the host
samples them at the same 16, 26, 37 and 48 cycles. Only the framing differs:
**[V]**

1. **Ready:** both lines released by the device.
2. **GO: the host *pulls* DATA.** (In §6 GO was the host *releasing* DATA.)
3. At 4 cycles the host reads CLK. **High = a byte follows. Low = block end.**
   So the device must keep CLK released until well after ~4.1 µs: the
   recommended 7 µs for pair 1 does that.
4. At 12 cycles the host releases DATA again.
5. The device sends the four pairs at the times in §6.3.
6. **There is no status slot and no acknowledgement.** After the host's last
   sample (at most 48.72 µs), the device either releases both lines (another
   byte follows) or pulls CLK (block end). **Recommended: at 60 µs.** **[D]**
7. The host's next GO comes **84 cycles or more** after the previous GO
   (82.1 µs NTSC) and it checks CLK 4 cycles after that (86.0 µs). **[V]**

| Event (cycles after GO) | Cycles | PAL | NTSC |
|---|---:|---:|---:|
| host checks CLK | 4 | 4.06 µs | 3.91 µs |
| host releases DATA | 12 | 12.18 µs | 11.73 µs |
| host samples pairs 1–4 | 16, 26, 37, 48 | 16.24 … 48.72 µs | 15.64 … 46.93 µs |
| earliest next GO | 84 | 85.26 µs | 82.13 µs |
| earliest next CLK check | 88 | 89.32 µs | 86.04 µs |

**Throughput rule.** Once the device has released the lines between bytes,
the host may start the next byte *at any moment*. A device must therefore
have the next byte ready before it signals "ready", and **must not run out of
data inside a block**. sd2iec's source notes that if the gap between bytes
exceeds about 38 cycles, the host may read a leftover data bit on CLK as a
block-end marker. Prepare whole blocks in advance. **[V]** (sd2iec;
confirmed by this document's PIO design, §10.3.)

### 8.4 The block-end handshake and fast devices

After a block end, the host pulls DATA (step 7), spends some time on the STOP
key (about 100 µs), and releases DATA (step 8) before waiting for the next
block. A 1541 takes longer than that to read the next sector, so it never
runs into the host. **A fast device can.** If it announces the next block
(step 2) before the host has reached step 8, the host may take the device's
CLK release for "another byte" or its DATA level for "end of file". Jochen
Adler described this race and suggested the fix used here: **[S]**, confirmed
by this document's simulations **[D]**:

> **Before announcing the next block or the end of file, wait for the host
> to pull DATA (its attempt to start a byte), then wait for it to release
> DATA again.**

Jochen's IEC2IEEE firmware offers this as an option, adding 60 µs after the
release. IECDevice instead waits a fixed 175 µs. sd2iec waits for the host's
DATA release before the first block; how its low-level send routine guards
later blocks was not analysed for this edition. The edge-based rule is the
most robust because it does not depend on how fast the device is. **[S]** whether every
host (C128, SuperCPU) releases DATA at that point in the same way: Jochen
raised the question. **[MEASURE]** (M9).

### 8.5 End of file

When the host releases DATA after the last block end (step 8) and waits for
CLK high, the device signals the end of the file with **a CLK pulse while
DATA stays released**: **[V]**

1. Release CLK (DATA stays released). The host sees CLK high *with DATA
   high*: "no more blocks".
2. The host now polls for CLK to be pulled again: 100 polls of 11 cycles,
   about **1.1 ms**. **[V]**
3. Pull CLK within that time. The host sets ST = `$40` (end of file), sends
   UNTALK and closes the file. **[V]**
4. If CLK is not pulled again in time, the host reports ST = `$42`
   (end of file and read error). That is how a device reports an error
   mid-load. **[V]**

The 1541 and sd2iec do: release CLK, wait 100 µs, pull CLK, wait 100 µs,
release CLK. **Recommended: the same, after the step 8 handshake of §8.4.**
**[V]** The first 100 µs must be long enough for the host to notice CLK high
even if a badline stalls it (≥ ~60 µs).

### 8.6 What about SAVE?

The JiffyDOS SAVE sends the file with ordinary JiffyDOS host → device bytes
(§7); Jochen Adler's analysis of the C64 send routine covers "IECOUT and
SAVE" together, and the drive side receives SAVE data with the same routine.
There is no separate block mode for SAVE. **[S]** **[MEASURE]** (M8).

---

## 9. Timing reference

### 9.1 Host events

Every host action, as C64 cycles after the GO write, and in microseconds.
Generated by `tools/timing_model.py`. **[V]** for the cycle counts (ROM
analysis, re-derived independently in IECDevice and sd2iec), **[D]** for the
conversions.

| Event (host = C64) | Cycles after GO | PAL (µs) | NTSC (µs) |
|---|---:|---:|---:|
| **Device → host byte** (GO = host releases DATA) | | | |
| host samples pair 1 | 16 | 16.24 | 15.64 |
| host samples pair 2 | 26 | 26.39 | 25.42 |
| host samples pair 3 | 37 | 37.55 | 36.18 |
| host samples pair 4 | 48 | 48.72 | 46.93 |
| host samples status | 59 | 59.88 | 57.69 |
| host pulls DATA (ack) | 63 | 63.94 | 61.60 |
| **Host → device byte** (GO = host releases CLK) | | | |
| host puts pair 1 on the wires | 11 | 11.16 | 10.76 |
| host puts pair 2 on the wires | 24 | 24.36 | 23.47 |
| host puts pair 3 on the wires | 35 | 35.52 | 34.22 |
| host puts pair 4 on the wires | 48 | 48.72 | 46.93 |
| host puts status (EOI: CLK released) | 60 | 60.90 | 58.67 |
| host puts status (more: CLK pulled) | 61 | 61.91 | 59.64 |
| host re-pulls CLK (EOI case) | 75 | 76.12 | 73.33 |
| host re-pulls CLK (more case) | 76 | 77.14 | 74.31 |
| host checks device ack (EOI case) | 79 | 80.18 | 77.24 |
| host checks device ack (more case) | 80 | 81.20 | 78.22 |
| **LOAD block-mode byte** (GO = host pulls DATA) | | | |
| host checks CLK (released = byte follows) | 4 | 4.06 | 3.91 |
| host releases DATA | 12 | 12.18 | 11.73 |
| host samples pairs 1–4 | 16, 26, 37, 48 | as above | as above |
| earliest next GO | 84 | 85.26 | 82.13 |
| earliest next CLK check | 88 | 89.32 | 86.04 |

Clock rates: PAL C64 985,248.6 Hz (17.734475 MHz ÷ 18); NTSC C64
1,022,727.3 Hz (14.318182 MHz ÷ 14). **[V]**

### 9.2 Recommended device timings (all in one place)

| Constant | Value | Section |
|---|---:|---|
| Device → host: pairs 1–4, status | 7.0, 20.5, 31.0, 41.5, 52.5 µs after GO | §6.3 |
| Device → host: start looking for the ack | 58.0 µs | §6.5 |
| Device → host: hold EOI status until | 80.0 µs | §6.4 |
| Host → device: sample pairs 1–4, status | 17.0, 29.0, 40.5, 53.0, 67.0 µs after GO | §7.4 |
| Host → device: acknowledge (pull DATA) | 70.0 µs | §7.4 |
| LOAD: release lines or show block end | 60.0 µs after GO | §8.3 |
| LOAD: hold "block ready" (DATA low) at least | 80 µs | §8.2 |
| LOAD: end-of-file CLK pulse | 100 µs released, 100 µs pulled | §8.5 |
| Detection: timeout before answering | 200 µs | §5.2 |
| Detection: DATA hold when answering | 100 µs | §5.3 |
| Delay before the first byte after a TALK turnaround | 360 µs | §6.1 |

### 9.3 Error budget: what eats the margins

The recommended timings leave roughly 4 µs on each side. A device spends that
margin on: **[D]**

- **Reaction to GO.** Time from the edge on the wire to the device noticing
  it. A busy-polling microcontroller at tens of MHz: under 0.5 µs. A PIO state
  machine at 2 MHz: up to 0.5 µs. A loop that also does other work: whatever
  that work takes. Use a tight loop with interrupts off.
- **Rise time.** Released lines rise through the pull-up resistors against
  the cable and input capacitance: from a few hundred nanoseconds up to about
  1 µs on a long cable with several devices. **[MEASURE]** (M2).
- **Timer resolution.** A 1 µs timer can add up to 1 µs of error.
- **The host's own spread.** Already in the tables: the PAL and NTSC values
  are its extremes.

The C reference code passes its simulation with device reaction steps of up
to 0.9 µs combined with 1 µs rise times on both PAL and NTSC hosts. Beyond
that, margins run out. Keep the GO-to-action path short and measure it.

### 9.4 How four implementations compare

| | 1541 (JiffyDOS ROM) | sd2iec | IECDevice | IEC2IEEE (AVR) | **This spec** |
|---|---|---|---|---|---|
| Detection timeout | 218 µs | 218 µs | 200 µs | 216 µs | 200 µs |
| Detection DATA hold | ~101 µs | 101 µs | 80 µs | 410 µs | 100 µs |
| Device → host pair changes | 6–13 / 16–23 / 27–34 / 37–44 µs | AVR-cycle timed, mirrors the 1541 | 16.5 / 27.5 / 39 / 50 µs (+0.7–1.7 µs lag) | mirrors the 1541 | 7 / 20.5 / 31 / 41.5 µs |
| Status / EOI hold | 48–55 µs, EOI held ~33 µs more | EOI cleared after ~50 µs | status at 50 µs, EOI released at 61 µs | n/a | 52.5 µs, EOI held to 80 µs |
| LOAD block-ready hold | ~73 µs | 50 µs | 60 µs | 60 µs | 80 µs |
| Next-block guard | disk read time | not analysed | fixed 175 µs | DATA edge + 60 µs (option) | DATA edges (§8.4) |
| EOF pulse | 100 + 100 µs | 100 + 100 µs | 100 + 100 µs | | 100 + 100 µs |

Sources: §14. The 1541 column is Jochen Adler's cycle-by-cycle analysis.

---

## 10. Implementation guide

### 10.1 Choosing an architecture

The protocol needs a device to react to GO within well under a microsecond
and then act on a timetable with roughly ±4 µs of tolerance, about once every
70 to 90 µs. Three proven approaches:

1. **Busy-polling CPU, interrupts off.** A microcontroller in a tight loop.
   Simple, and what sd2iec, IECDevice and the IEC2IEEE do on 8 to 16 MHz AVRs.
   The portable C reference (§10.2) works this way.
2. **Hardware state machines.** The Raspberry Pi Pico's PIO (§10.3), an FPGA,
   or a CPLD. Timing is exact and immune to interrupts; the CPU only feeds
   bytes in and out.
3. **Emulating a 1541 CPU** (as the Pi1541 and 1541 Ultimate do). Then the
   real drive ROM implements JiffyDOS and this document mostly helps with
   debugging.

Whatever you choose, keep the **standard protocol and ATN handling** in the
same place as the fast routines: ATN can arrive at any moment, including in
the middle of a JiffyDOS byte, and every device must pull DATA within 1 ms of
it.

### 10.2 The portable C reference (`examples/c`)

`jiffydos_device.c` implements the device side on top of three functions you
write for your board:

```c
jd_bus_levels_t jd_hal_read_bus(void);              /* ATN, CLK, DATA levels */
void jd_hal_drive_bus(bool pull_clock, bool pull_data);
uint32_t jd_hal_now_ns(void);                      /* free-running ns counter */
```

and offers:

```c
bool jd_is_detection_for_me(uint8_t seven_bits, uint8_t my_device);
void jd_answer_detection(void);
jd_result_t jd_send_byte(uint8_t value, jd_send_status_t status);   /* §6 */
jd_result_t jd_receive_byte(uint8_t *value, bool *end_or_identify); /* §7 */
jd_result_t jd_load_begin(void);                                    /* §8 */
jd_result_t jd_load_send_block(const uint8_t *bytes, size_t count);
jd_result_t jd_load_end_of_file(void);
```

Every timed function follows the same pattern, shown here for one pair:

```c
uint32_t go_ns;                                   /* when GO was seen      */
wait_for_line(WATCH_DATA, WANT_HIGH, 0, &go_ns);  /* host releases DATA    */
wait_until(go_ns, JD_TALK_PAIR1_NS);              /* 7.0 us after GO       */
jd_hal_drive_bus(!bit0, !bit1);                   /* released = 1          */
```

Two details matter more than they look:

- `wait_for_line()` records the time **just before the read that saw the
  edge**, not after it. With a slow bus read, this alone recovers several
  hundred nanoseconds of margin. The simulation showed the difference (§11.6).
- All waits for the host are **ATN-aware**: they return `JD_ATN` the moment
  ATN goes low, so the caller can run its normal ATN handling.

**Test bench.** `examples/c/tests/sim_test.c` connects the unmodified
reference code to a simulated host that behaves according to §9.1: PAL and
NTSC, random raster delays before GO, badline delays in LOAD, slow rising
edges (0.1 and 1 µs) and slow or fast device CPUs (20 to 900 ns per bus
access). Result: **18,480 of 18,480 transfers pass**: every byte value in
both directions with all three status types, and complete multi-block LOADs
with end of file. As a check that the bench can fail, moving one pair change
and one sample point outside their windows makes **9,661** transfers fail.

```sh
cd examples/c/tests && cc -O2 -Wall -o sim_test sim_test.c ../jiffydos_device.c && ./sim_test
```

### 10.3 Raspberry Pi Pico PIO (`examples/pico`)

The Pico's PIO (programmable I/O) blocks contain small state machines that
run their own tiny programs with exact timing, independent of the CPU. They
are an excellent fit: each JiffyDOS byte is a fixed timetable started by one
edge.

#### 10.3.1 Pins and open-collector emulation

- CLK and DATA on **two adjacent GPIOs** (CLK = base, DATA = base + 1); ATN on
  any GPIO, watched by the CPU.
- The PIO never drives a line high. Each pin's output *value* is fixed at 0;
  the programs change only the pin *direction*: `pindir = 1` pulls the line
  low, `pindir = 0` releases it. `out pindirs, 2` therefore puts a whole bit
  pair on the bus in one instruction.
- For bench tests with direct wiring use a **Pico 2 (RP2350)**: its GPIOs
  tolerate 5 V while powered. The original Pico's RP2040 does not, and needs
  level shifting even for a quick test. With direct wiring, one device on a
  short cable is fine; real products need buffers (§10.3.4).

#### 10.3.2 The three programs (`jiffydos.pio`)

| Program | Starts on | What it does | Instructions |
|---|---|---|---:|
| `jiffydos_talk_byte` | host releases DATA | pairs at 7.0 / 20.5 / 31.0 / 41.5 µs, status at 52.5 µs, EOI hold to 80 µs, waits for the ack | 16 |
| `jiffydos_listen_byte` | host releases CLK | samples at 17.0 / 29.0 / 40.5 / 53.0 / 67.0 µs, acknowledges at 70.0 µs | 11 |
| `jiffydos_load_byte` | host pulls DATA | pairs as above, then releases the lines or shows block end at 60 µs | 11 |

The state machines run at **2 MHz**, so one instruction takes exactly 0.5 µs,
and the delay field (`[n]`) of each instruction places every action on the
timetable. A typical line:

```
    out pindirs, 2 [20]         ; c=41  pair 2 at 20.5 us
```

`c=41` is the cycle on which this instruction runs, counted from the cycle
the GO edge was seen; 41 × 0.5 µs = 20.5 µs. `tools/pio_timing_check.py`
recomputes every one of these annotations from the instructions and delays
and fails if any disagree. The programs assemble with Raspberry Pi's
`pioasm`.

#### 10.3.3 Integration

- **38 instructions in total, but one PIO block holds 32.** Put talk and
  listen (27) in PIO0 and LOAD (11) in PIO1 (the RP2350 has a third block to
  spare).
- **Pin ownership.** A GPIO belongs to SIO (the CPU), PIO0 or PIO1 at any
  moment. `jiffydos_pio.c` hands the two pins over before each byte, first
  setting the PIO's pin directions to match what the CPU was doing, so the
  bus sees no glitch. The CPU does everything that is not a timed byte:
  standard protocol, ATN, detection, LOAD block handshakes, end of file.
- **ATN.** The CPU watches ATN; on ATN it stops the state machine, clears its
  FIFOs, restarts it at its first instruction and takes the pins back.
- **LOAD feeding.** Inside a block, the device's "ready" state invites the
  host to start the next byte at any time (§8.3), so the transmit FIFO must
  never run dry: the glue code pushes a block's bytes in a tight loop with
  interrupts off. A DMA channel is the natural next improvement.

> **Status:** the PIO programs assemble and their timing is machine-checked.
> The glue code is written against the documented pico-sdk API but has **not
> yet been compiled for or run on a Pico**. **[MEASURE]** (M10).

#### 10.3.4 With buffers instead of direct wiring

Production hardware should buffer the bus, as the 1541 does: an
open-collector driver on each output and a buffer on each input, for example
the inverting **7406** with the inverting Schmitt-trigger **74LS14** (the
1541's choice), or the non-inverting **7407** with the **74LS244** (the
IEC2IEEE's choice). Each line then needs a separate output pin and input pin.
On the Pico:

- Drive the output pins push-pull with `out pins` / `set pins` instead of
  `pindirs`, and keep the two outputs adjacent.
- With an **inverting** driver (7406), a high output pulls the bus, which is
  exactly the "1 = pull" encoding the programs already use. With a
  **non-inverting** driver (7407), invert the two output pins in the GPIO
  block (`gpio_set_outover(pin, GPIO_OVERRIDE_INVERT)`).
- With an **inverting** input buffer (74LS14), invert the two input pins
  (`gpio_set_inover(pin, GPIO_OVERRIDE_INVERT)`) so the programs still read
  1 = high. Keep the two inputs adjacent too, because `in pins, 2` and the
  `wait pin` numbering are relative to one `IN` base.

Test the polarity of each pin with a multimeter before connecting a C64.

### 10.4 The 6502 host side (`examples/6502`)

These routines are for C64 programs that talk to a device directly: your own
operating system, loader or diagnostic tool. On a C64 with the JiffyDOS
KERNAL, the normal KERNAL calls already do everything.

| File | What it does |
|---|---|
| `jd_detect.s` | Asks "does device N speak JiffyDOS?" on **any** KERNAL: sends LISTEN N bit by bit with the detection pause before bit 7, then UNLISTEN. Leaves the device untouched. |
| `jd_kernal_probe.s` | Same question on a JiffyDOS KERNAL, by reading `$A3` bit 6 after LISTEN (§5.4). |
| `jd_host_bytes.s` | `jd_receive_byte` and `jd_send_byte`: the host side of §6 and §7, cycle-exact. |

The timed sections are written so that every `$DD00` access lands on the
cycle given in §9.1. They read the samples into zero page during the timed
part and decode them afterwards, which keeps the timed code short and easy to
check:

```
            lda jd_base
            sta CIA2_PRA            ; cycle 0   GO: release DATA
            nop ... (6 x)           ; 12
            lda CIA2_PRA            ; 16  sample pair 1 (b0 on CLK, b1 on DATA)
            sta jd_work+0           ; 19
            ...
```

Before each GO they wait for a raster position where neither the current line
nor the next two are badlines (`(RASTER - YSCROLL) & 7` in 1..5), because a
timed section lasts about 90 cycles from the raster read.

**Test bench.** `tools/sim6502_test.py` assembles the routines with ca65 and
ld65 and runs them in a 6502 simulator (py65), with a modelled `$DD00`, a
raster counter, **badlines that really stall the CPU for 40 cycles**, and
devices built from this specification. It checks:

- the exact cycle of every `$DD00` access after GO: receive reads at 16, 26,
  37, 48, 59 and acknowledges at 63; send writes at 11, 24, 35, 48, 61, 76
  and checks at 80;
- all 256 byte values in both directions with every status, from random
  start times (748 simulated badline stalls, none inside a timed section);
- detection against a JiffyDOS device, a standard device, the wrong device
  number, and an empty bus.

Result: **1,320 of 1,320 runs pass.** As a check that the bench can fail,
loosening the raster guard to accept unsafe lines makes 113 runs fail.

> **Status:** simulated, not yet run on a real C64. **[MEASURE]** (M11).

---

## 11. Pitfalls and lessons learned

### 11.1 Your own echo

When the device releases a line it was pulling, the line does not go high
instantly. If the device then immediately waits for "the host pulls this
line", it sees its own falling echo and believes the host acted. In this
document's LOAD simulation this caused the device to start the next block too
early and the host to read three phantom bytes. **Always wait for a line you
just released to read high before waiting for someone else to pull it.**
**[D]**

### 11.2 Two GO polarities

GO is the host *releasing* DATA for a device → host byte, the host *releasing*
CLK for a host → device byte, and the host *pulling* DATA for a LOAD block
byte. **[V]**

### 11.3 Two bit encodings

See §4.3. Released = 1 one way, pulled = 1 the other, and a different pair
order. Test both directions with asymmetric values such as `$01`, `$80` and
`$A5`. **[V]**

### 11.4 ATN can arrive at any time

Every wait must also watch ATN. After an abort, the device must still answer
the ATN within 1 ms in the standard way. **[V]**

### 11.5 Do not run dry inside a LOAD block

"Ready" in block mode is an invitation the host can accept at any moment.
**[V]** (§8.3.)

### 11.6 Timestamp GO before the read, not after

With a slow bus read (around 1 µs), stamping GO after the read that saw it
adds that read's duration to every later action. In the simulation this alone
made 2 of 18,480 transfers fail in the harshest case (NTSC host, 1 µs rise
time, ~1 µs per bus access). Stamping just before the read fixed it. **[D]**

### 11.7 Leave the host room for badlines and the STOP key

Anything the host must notice between bytes or blocks needs to last longer
than a badline (about 40 to 43 µs): the detection answer (≥ 60 µs), the
"block ready" DATA level (≥ 80 µs) and the end-of-file CLK pulse (≥ 60 µs,
100 µs recommended). **[V]**

### 11.8 PAL and NTSC are different machines

The same cycle count lands up to 1.8 µs apart (more as the transfer goes
on). Design every window for both. **[V]**

### 11.9 The user port pin M quirk

On the C64, `$DD00` bit 2 is user port pin M (PA2). If a user-port gadget
uses it as an input and it changes during a transfer, the JiffyDOS KERNAL can
receive wrong bits 0 and 2, because of how it folds bits 0 to 2 back in.
Jochen Adler documented this. A device cannot fix it, but it is worth knowing
when debugging rare bit errors on one machine. **[S]**

### 11.10 Never drive a bus line high

Open collector only. Two devices driving opposite levels short each other
out. **[V]**

---

## 12. Verification checklist: what to measure

This specification has not yet been checked against real hardware. The table
below lists what should be captured, in priority order. A logic analyzer
with at least 10 MHz sampling and 3 channels (ATN, CLK, DATA) is enough for
everything except M2, which needs an oscilloscope.

**Suggested set-up:** C64 with the JiffyDOS KERNAL, a 1541 with the JiffyDOS
drive ROM, analyzer ground clipped to the DIN connector's pin 2. Record both
a PAL and an NTSC machine where possible. Capture filenames should say which
machine, ROM and drive they come from.

| # | What to measure | How | Expected (this document) | Confirms |
|---|---|---|---|---|
| M1 | Host sample and write instants | Trigger on GO for each transfer type; find the host's actions (for writes: line edges; for reads, use a device that changes lines at known times) | §9.1 table within ±0.5 µs | §6, §7, §8 |
| M2 | Rise and fall times of CLK and DATA | Oscilloscope at the C64's DIN socket with 1, 2 and 3 devices connected; 10 % to 90 % and time to cross 2.0 V | rise ≤ ~1 µs; fall ≪ 1 µs | §9.3 error budget |
| M3 | A 1541's pair change times | Trigger on GO, LOAD a file with varied bytes, histogram of CLK/DATA edges after GO | uniformly spread over 6–13, 16–23, 27–34, 37–44 µs | §6.3, §9.4 |
| M4 | Detection timing | Trigger on the falling CLK after bit 6 of a TALK/LISTEN under ATN | drive pulls DATA after ~218 µs for ~101 µs; host polls for ~372 cycles | §5 |
| M5 | Delay before the first byte after TALK turnaround | Trigger on ATN release after TALK | 1541 releases CLK ~360 µs later | §6.1 |
| M6 | EOI in device → host | LOAD a short file with ordinary JiffyDOS bytes (e.g. a directory) | last byte's status: CLK released, DATA pulled, held ~33 µs past the host's ack | §6.4 |
| M7 | EOI in host → device | Write a sequential file | last byte: CLK released at ~60 cycles (status slot), no CLK delay before GO | §7.4, MEGA65 discrepancy |
| M8 | SAVE | SAVE a program | ordinary JiffyDOS bytes, no block mode | §8.6 |
| M9 | LOAD block boundaries and EOF | LOAD a multi-block file; also on a C128 in C64 mode and, if available, a SuperCPU | block ready ≥ ~73 µs; host releases DATA after its STOP-key check; EOF pulse 100 + 100 µs | §8.2, §8.4, §8.5 |
| M10 | The Pico PIO implementation | Run `examples/pico` on a Pico 2 wired directly; compare its edges with the §9.2 targets | within ±0.5 µs of target | §10.3 |
| M11 | The 6502 routines | Run `jd_detect` and the byte routines against a 1541 with JiffyDOS and an SD2IEC | detection true/false as expected; bytes intact | §10.4 |

Please contribute captures (§14). Each confirmed row will move its statements
from **[V]** or **[S]** to "measured", with a link to the capture.

---

## 13. Known gaps and future work

- **Other hosts.** This edition is derived from the **C64** JiffyDOS KERNAL.
  JiffyDOS also exists for the VIC-20, C128, SX-64 and Plus/4. A PAL VIC-20
  runs at 1.108 MHz, which would move every host instant earlier; the C128 in
  native mode has its own timing. They have not been analysed here.
- **Other host implementations.** Software such as SJLOAD speaks the protocol
  without the JiffyDOS ROM, with its own timing. A device that follows the
  recommended timings in §9.2 has the widest margins, but compatibility with
  those programs has not been checked.
- **Other drives.** JiffyDOS ROMs for the 1571, 1581 and others exist. Their
  device-side timing may differ from the 1541's.
- **Device-to-device transfers** (one device talking while another listens,
  with the host only setting it up) are not covered.
- **Error-channel and other secondary addresses** behave as in the standard
  protocol, with JiffyDOS bytes; no special cases are known, but none were
  specifically checked.
- **Measurements.** All of §12.

---

## 14. Sources, credits and how to contribute

### Primary sources

- **Jochen Adler (Near Letter Quantity)**, JiffyDOS analysis, 1999–2005:
  *General information* (`ajnjigrl.htm`), *TALK and LISTEN* (`ajnjil-t.htm`),
  *IECIN* (`ajnjiin.htm`), *IECOUT and SAVE* (`ajnjiout.htm`), *LOAD*
  (`ajnjilod.htm`), *JiffyDOS timing for paper sheets* (`ajnjitim.txt`), *C64
  JiffyDOS memory map* (`ajnjdzp.htm`), and the **IEC2IEEE** firmware source
  (GPL v2 or later). Published at nlq.de; current home
  [zahnarzt-adler.de/nlq/ajnhome.htm](http://www.zahnarzt-adler.de/nlq/ajnhome.htm);
  archived at [zimmers.net](https://zimmers.net/anonftp/pub/cbm/documents/projects/ieee-488/index.html).
  These cycle-by-cycle analyses are the foundation of this document.
- **sd2iec** by Ingo Korb and contributors: `src/iec.c` and the AVR fast
  loader code ([github.com/rkrajnc/sd2iec](https://github.com/rkrajnc/sd2iec),
  one of several mirrors). Independent device implementation; source of the
  101 µs detection hold and the LOAD offset rule.
- **IECDevice** by David Hansel
  ([github.com/dhansel/IECDevice](https://github.com/dhansel/IECDevice)).
  Independent device implementation with the host cycle counts written out
  in its comments; tested on AVR, ESP32 and the Raspberry Pi Pico.
- **MEGA65 Open ROMs**, *Protocol-JiffyDOS*
  ([github.com/MEGA65/open-roms](https://github.com/MEGA65/open-roms/blob/master/doc/Protocol-JiffyDOS.md)):
  host-side description; differs on EOI (§7.4).
- **Michael Steil**, *Commodore Peripheral Bus* series
  ([pagetable.com](https://www.pagetable.com/?p=1018)): the standard protocol.

No code from any of these sources is reproduced here. The reference code in
this repository was written for this document.

### JiffyDOS

JiffyDOS is sold by RETRO Innovations ([jiffydos.com](https://www.jiffydos.com/)).
If you build a device that speaks this protocol, your users still need a
JiffyDOS ROM in their computer to benefit.

### Contributing

Corrections, logic-analyzer captures and reports from real hardware are very
welcome as issues or pull requests in this repository. Please include the
machine (PAL/NTSC, model), the ROM versions, the drive or device, and the
capture file.

---

## Appendix A: Glossary

| Term | Meaning |
|---|---|
| **ATN** | Attention. The host pulls it to send command bytes to all devices. |
| **Badline** | A raster line on which the C64's VIC chip stops the CPU for about 40 to 43 cycles to fetch character data. It happens when the low 3 bits of the raster line equal the vertical scroll value, inside the display window. |
| **Bit pair** | Two data bits sent at once, one on CLK and one on DATA. |
| **CIA** | Complex Interface Adapter, the C64's I/O chip. CIA 2 port A (`$DD00`) drives the serial bus. |
| **Controller** | IEEE-488 and Commodore term for the computer, which owns ATN. Called *host* here. |
| **EOI** | End Or Identify: the marker that a byte is the last of a transmission. |
| **GO** | The edge with which the host starts a timed transfer (§2.1). |
| **IEC bus** | Common name for the Commodore serial bus (not an IEC standard). |
| **KERNAL** | The C64's operating-system ROM. JiffyDOS replaces it. |
| **Open collector** | An output that can only pull a line low or let go of it. |
| **PIO** | Programmable I/O: the small state machines in the Raspberry Pi RP2040 and RP2350 chips. |
| **Pull-up** | The resistor that brings a released line high. |
| **Secondary address** | The channel number sent after TALK or LISTEN (`$60` + channel, `$E0` close, `$F0` open). |
| **ST** | The C64 KERNAL's status byte (`$90`). `$40` = end of file, `$42` = end of file plus read error, `$80` = device not present. |
| **Turnaround** | The standard handshake that swaps talker and listener roles after TALK. |

---

## Appendix B: One-page quick reference

```text
DETECTION (under ATN, every command byte)
  host: bits 0-6 normal, then holds CLK low and polls DATA ~372 cycles
  device: if CLK not released for bit 7 within 200 us and the 7 bits are
          TALK/LISTEN to me -> pull DATA 100 us, release; JiffyDOS active until next ATN

DEVICE -> HOST BYTE        idle: device pulls CLK, host pulls DATA
  device ready: release CLK
  GO: host releases DATA            (t = 0)
  device pairs (CLK,DATA) released=1: (b0,b1) @7.0  (b2,b3) @20.5  (b4,b5) @31.0  (b6,b7) @41.5 us
  status @52.5 us: CLK low = more | DATA low = EOI | both high = error
  host samples @ 16 26 37 48 / status 59 cycles; acks (pulls DATA) @ 63 cycles
  EOI: hold to 80 us, then CLK low / DATA high, then wait for DATA low

HOST -> DEVICE BYTE        idle: host pulls CLK, device pulls DATA
  device ready: release DATA
  GO: host releases CLK             (t = 0)
  host pairs (CLK,DATA) pulled=1: (b4,b5) @11  (b6,b7) @24  (b3,b1) @35  (b2,b0) @48 cycles
  status @61 cycles: CLK low = more, CLK high = EOI (DATA released)
  device samples @ 17.0 29.0 40.5 53.0 / status 67.0 us; acks (pulls DATA) @ 70 us
  host checks the ack @ 80 cycles

LOAD BLOCK MODE (TALK + secondary address $61; send the file from offset 2)
  block ready: pull DATA, release CLK, hold >= 80 us, release DATA
  per byte: GO = host PULLS DATA; host checks CLK @4 cycles (high = byte, low = block end)
            pairs as device->host; @60 us release both (next byte) or pull CLK (block end)
  block end: wait DATA high (own echo), host pulls DATA, host releases DATA -> next block
  EOF: release CLK (DATA high) 100 us, pull CLK 100 us, release CLK
```
