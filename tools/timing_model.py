#!/usr/bin/env python3
"""
JiffyDOS timing model: the single source of truth for every number in the spec.

Every timing value in docs/jiffydos-protocol.md and every timing diagram in
docs/diagrams/ is produced from the constants in this file. If you change a
number, change it here, re-run this script, and the tables and diagrams update.

Usage:
    python3 tools/timing_model.py            # print all tables (Markdown)
    python3 tools/timing_model.py --svg DIR  # also write the SVG diagrams into DIR

Where the host (C64) numbers come from:
    They are C64 CPU cycle offsets, counted from the C64 JiffyDOS KERNAL by
    Jochen Adler (ajnjiin.htm, ajnjiout.htm, ajnjilod.htm, 2000-2005), and
    independently re-derived in the IECDevice library (David Hansel) and in
    sd2iec. They are offsets from the C64's own "go" write to $DD00 to each
    later read or write of $DD00 (the moment the CIA port is accessed).

No third-party code is reproduced here: only the cycle offsets, which are
facts about the protocol's timing.
"""

import sys
import os

# --------------------------------------------------------------------------
# Host clocks
# --------------------------------------------------------------------------
PAL_HZ = 17_734_475 / 18          # 985 248.6 Hz
NTSC_HZ = 14_318_181.8 / 14       # 1 022 727.3 Hz
US_PER_CYCLE = {
    "PAL": 1e6 / PAL_HZ,          # 1.014973 us
    "NTSC": 1e6 / NTSC_HZ,        # 0.977778 us
}

# --------------------------------------------------------------------------
# Host (C64) cycle offsets, counted from the host's GO write to $DD00
# --------------------------------------------------------------------------

# Device -> host byte (host is LISTENER). GO = host releases DATA.
TALK_HOST_SAMPLE_CYCLES = [16, 26, 37, 48]     # bit pairs 1..4
TALK_HOST_STATUS_CYCLE = 59                    # EOI / error status sample
TALK_HOST_ACK_CYCLE = 63                       # host pulls DATA (acknowledge)

# Host -> device byte (host is TALKER). GO = host releases CLK.
LISTEN_HOST_WRITE_CYCLES = [11, 24, 35, 48]    # bit pairs 1..4 appear
LISTEN_HOST_STATUS_CYCLE = {"more": 61, "eoi": 60}
LISTEN_HOST_CLK_REPULL_CYCLE = {"more": 76, "eoi": 75}
LISTEN_HOST_ACK_CHECK_CYCLE = {"more": 80, "eoi": 79}

# LOAD block mode byte (device -> host). GO = host PULLS DATA.
LOAD_HOST_CLK_CHECK_CYCLE = 4                  # host reads CLK: released = byte follows
LOAD_HOST_DATA_RELEASE_CYCLE = 12              # host lets go of DATA again
LOAD_HOST_SAMPLE_CYCLES = [16, 26, 37, 48]
LOAD_HOST_NEXT_GO_MIN_CYCLES = 84              # fastest next GO (raster in border)

# --------------------------------------------------------------------------
# Reference device: a stock 1541 with the JiffyDOS drive ROM (1 MHz, cycles = us)
# Its wait loop is 7 cycles, so each action lands in a 7 us wide range
# (min = it saw GO immediately, max = it just missed it).
# --------------------------------------------------------------------------
J1541_TALK_SET_US = [(6, 13), (16, 23), (27, 34), (37, 44)]   # pairs 1..4 set
J1541_TALK_STATUS_US = (48, 55)
J1541_LISTEN_SAMPLE_US = [(13, 20), (26, 33), (37, 44), (50, 57)]
J1541_LISTEN_STATUS_SAMPLE_US = (63, 70)
J1541_LISTEN_ACK_US = (69, 76)

# --------------------------------------------------------------------------
# Detection handshake (under ATN), from the four sources
# --------------------------------------------------------------------------
DETECT_DEVICE_TIMEOUT_US = {"1541 (via sd2iec)": 218, "sd2iec": 218,
                            "IEC2IEEE (AVR)": 216, "IECDevice": 200}
DETECT_DEVICE_HOLD_US = {"1541 (via sd2iec)": 101, "sd2iec": 101,
                         "IEC2IEEE (AVR)": 410, "IECDevice": 80}
# Host polls DATA for 31 loops of 12 cycles after the end of bit 6
DETECT_HOST_WINDOW_CYCLES = 31 * 12            # 372 cycles

# Safety allowance subtracted when choosing device change times:
# covers output transition, slow rising edges on the open-collector bus,
# and the device's own reaction time to the GO edge.
EDGE_ALLOWANCE_US = 0.5


def us(cycles, system):
    return cycles * US_PER_CYCLE[system]


def round_half(x):
    return round(x * 2) / 2


def talk_windows():
    """Device->host. For each change k (pair 2..4, status), the change must
    land after the host's latest (PAL) sample of the previous item and before
    its earliest (NTSC) sample of the item being set."""
    samples = TALK_HOST_SAMPLE_CYCLES + [TALK_HOST_STATUS_CYCLE]
    rows = []
    # pair 1: from GO until the earliest sample of pair 1
    rows.append(("pair 1 (b0,b1)", 0.0, us(samples[0], "NTSC")))
    names = ["pair 2 (b2,b3)", "pair 3 (b4,b5)", "pair 4 (b6,b7)", "status"]
    for k in range(1, 5):
        lo = us(samples[k - 1], "PAL")
        hi = us(samples[k], "NTSC")
        rows.append((names[k - 1], lo, hi))
    return rows


def talk_recommended():
    rows = talk_windows()
    rec = [7.0]  # pair 1: set promptly, like a 1541 (6..13 us); leaves CLK alone until > 4 us for LOAD
    for name, lo, hi in rows[1:]:
        rec.append(round_half((lo + hi) / 2 - EDGE_ALLOWANCE_US))
    return rec


def listen_windows():
    """Host->device. Pair k is on the wires from the host's latest (PAL) write
    of pair k until its earliest (NTSC) write of the next item."""
    starts = LISTEN_HOST_WRITE_CYCLES + [LISTEN_HOST_STATUS_CYCLE["more"]]
    ends = LISTEN_HOST_WRITE_CYCLES[1:] + [LISTEN_HOST_STATUS_CYCLE["eoi"],
                                           LISTEN_HOST_CLK_REPULL_CYCLE["eoi"]]
    names = ["pair 1 (b4,b5)", "pair 2 (b6,b7)", "pair 3 (b3,b1)",
             "pair 4 (b2,b0)", "status (CLK)"]
    rows = []
    for name, s, e in zip(names, starts, ends):
        rows.append((name, us(s, "PAL"), us(e, "NTSC")))
    return rows


def listen_recommended():
    return [round_half((lo + hi) / 2 - EDGE_ALLOWANCE_US) for _, lo, hi in listen_windows()]


LISTEN_ACK_US = 70.0   # device pulls DATA; host checks at >= 79 cycles NTSC = 77.2 us
TALK_ACK_WAIT_FROM_US = 58.0   # earliest time device starts looking for host's DATA ack
TALK_EOI_HOLD_UNTIL_US = 80.0  # keep EOI status until here (1541 ~81-88 us)
LOAD_AFTER_BYTE_US = 60.0      # release lines (next byte) or show block end
DETECT_TIMEOUT_US = 200.0      # recommended device timeout before answering
DETECT_HOLD_US = 100.0         # recommended DATA hold when answering
BLOCK_READY_HOLD_US = 80.0     # hold DATA low after releasing CLK, before first byte
EOF_PULSE_US = 100.0           # CLK released this long, then pulled, at end of file
TALK_START_DELAY_US = 360.0    # after turnaround, before first JiffyDOS byte


# --------------------------------------------------------------------------
# Markdown tables
# --------------------------------------------------------------------------
def table_host_events():
    out = []
    out.append("| Event (host = C64) | Cycles after GO | PAL (µs) | NTSC (µs) |")
    out.append("|---|---:|---:|---:|")
    def row(label, c):
        out.append(f"| {label} | {c} | {us(c,'PAL'):.2f} | {us(c,'NTSC'):.2f} |")
    out.append("| **Device → host byte** (GO = host releases DATA) | | | |")
    for i, c in enumerate(TALK_HOST_SAMPLE_CYCLES):
        row(f"host samples pair {i+1}", c)
    row("host samples status", TALK_HOST_STATUS_CYCLE)
    row("host pulls DATA (ack)", TALK_HOST_ACK_CYCLE)
    out.append("| **Host → device byte** (GO = host releases CLK) | | | |")
    for i, c in enumerate(LISTEN_HOST_WRITE_CYCLES):
        row(f"host puts pair {i+1} on the wires", c)
    row("host puts status (EOI: CLK released)", LISTEN_HOST_STATUS_CYCLE["eoi"])
    row("host puts status (more: CLK pulled)", LISTEN_HOST_STATUS_CYCLE["more"])
    row("host re-pulls CLK (EOI case)", LISTEN_HOST_CLK_REPULL_CYCLE["eoi"])
    row("host re-pulls CLK (more case)", LISTEN_HOST_CLK_REPULL_CYCLE["more"])
    row("host checks device ack (EOI case)", LISTEN_HOST_ACK_CHECK_CYCLE["eoi"])
    row("host checks device ack (more case)", LISTEN_HOST_ACK_CHECK_CYCLE["more"])
    out.append("| **LOAD block-mode byte** (GO = host pulls DATA) | | | |")
    row("host checks CLK (released = byte follows)", LOAD_HOST_CLK_CHECK_CYCLE)
    row("host releases DATA", LOAD_HOST_DATA_RELEASE_CYCLE)
    for i, c in enumerate(LOAD_HOST_SAMPLE_CYCLES):
        row(f"host samples pair {i+1}", c)
    row("earliest next GO", LOAD_HOST_NEXT_GO_MIN_CYCLES)
    row("earliest next CLK check", LOAD_HOST_NEXT_GO_MIN_CYCLES + LOAD_HOST_CLK_CHECK_CYCLE)
    return "\n".join(out)


def table_talk():
    out = ["| Item the device puts on the wires | May change after (µs) | Must be stable by (µs) | Window width (µs) | Recommended change time (µs) | 1541 range (µs) |",
           "|---|---:|---:|---:|---:|---:|"]
    j = J1541_TALK_SET_US + [J1541_TALK_STATUS_US]
    for (name, lo, hi), r, jr in zip(talk_windows(), talk_recommended(), j):
        out.append(f"| {name} | {lo:.2f} | {hi:.2f} | {hi-lo:.2f} | **{r:.1f}** | {jr[0]}–{jr[1]} |")
    return "\n".join(out)


def table_listen():
    out = ["| Item the host puts on the wires | Valid from (µs) | Valid until (µs) | Window width (µs) | Recommended sample time (µs) | 1541 samples at (µs) |",
           "|---|---:|---:|---:|---:|---:|"]
    j = J1541_LISTEN_SAMPLE_US + [J1541_LISTEN_STATUS_SAMPLE_US]
    for (name, lo, hi), r, jr in zip(listen_windows(), listen_recommended(), j):
        out.append(f"| {name} | {lo:.2f} | {hi:.2f} | {hi-lo:.2f} | **{r:.1f}** | {jr[0]}–{jr[1]} |")
    return "\n".join(out)


def margins_report():
    """Worst-case margins of the recommended device timings."""
    lines = []
    rec = talk_recommended()
    samples = TALK_HOST_SAMPLE_CYCLES + [TALK_HOST_STATUS_CYCLE]
    for k in range(1, 5):
        after = rec[k] - us(samples[k - 1], "PAL")
        before = us(samples[k], "NTSC") - rec[k]
        lines.append(f"talk change {k+1}: {after:.2f} us after previous PAL sample, {before:.2f} us before next NTSC sample")
    rec = listen_recommended()
    for (name, lo, hi), r in zip(listen_windows(), rec):
        lines.append(f"listen sample {name}: {r-lo:.2f} us after valid, {hi-r:.2f} us before change")
    ack_deadline = us(LISTEN_HOST_ACK_CHECK_CYCLE["eoi"], "NTSC")
    lines.append(f"listen ack at {LISTEN_ACK_US} us: deadline {ack_deadline:.2f} us (margin {ack_deadline-LISTEN_ACK_US:.2f})")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# SVG diagrams (generated from the numbers above, to scale in time)
# --------------------------------------------------------------------------
class Svg:
    def __init__(self, w, h):
        self.w, self.h, self.items = w, h, []

    def add(self, s):
        self.items.append(s)

    def text(self, x, y, s, size=12, anchor="start", weight="normal", fill="#222"):
        s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" '
                 f'font-weight="{weight}" fill="{fill}" font-family="Helvetica, Arial, sans-serif">{s}</text>')

    def line(self, x1, y1, x2, y2, stroke="#222", width=1.5, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{width}"{d}/>')

    def rect(self, x, y, w, h, fill, stroke="none", opacity=1.0):
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{fill}" '
                 f'stroke="{stroke}" fill-opacity="{opacity}"/>')

    def poly(self, pts, fill="none", stroke="#222", width=1.5):
        p = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        self.add(f'<polyline points="{p}" fill="{fill}" stroke="{stroke}" stroke-width="{width}"/>')

    def save(self, path):
        with open(path, "w") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                    f'viewBox="0 0 {self.w} {self.h}">\n<rect width="100%" height="100%" fill="white"/>\n')
            f.write("\n".join(self.items))
            f.write("\n</svg>\n")


COL_HOST = "#1f6fb2"     # blue: driven by host
COL_DEV = "#c2571a"      # orange: driven by device
COL_BOTH = "#666666"


def bus_segment(svg, x1, x2, y, h, label, color):
    """Draw a 'bus value' hexagon segment (value depends on data)."""
    s = min(4, (x2 - x1) / 4)
    pts = [(x1, y + h / 2), (x1 + s, y), (x2 - s, y), (x2, y + h / 2),
           (x2 - s, y + h), (x1 + s, y + h), (x1, y + h / 2)]
    svg.poly(pts, fill=color + "22", stroke=color)
    if label and x2 - x1 > 22:
        tw = 7 * len(label) + 6
        svg.rect((x1 + x2) / 2 - tw / 2, y + h / 2 - 8, tw, 16, "white", opacity=0.9)
        svg.text((x1 + x2) / 2, y + h / 2 + 4, label, size=11, anchor="middle", fill=color)


def level(svg, x1, x2, y_hi, y_lo, high, color):
    y = y_hi if high else y_lo
    svg.line(x1, y, x2, y, stroke=color, width=2)


def diagram_talk(path):
    """Device -> host byte, to scale, with PAL and NTSC host sample instants."""
    t0, t1 = -12.0, 92.0
    X0, X1 = 150, 1090
    def X(t): return X0 + (t - t0) / (t1 - t0) * (X1 - X0)
    svg = Svg(1120, 430)
    svg.text(20, 28, "JiffyDOS byte, device → host (host is listening).  Time in µs from GO (host releases DATA).  To scale.", 15, weight="bold")
    yC, yD, h = 90, 170, 34
    svg.text(20, yC + 22, "CLK", 14, weight="bold")
    svg.text(20, yD + 22, "DATA", 14, weight="bold")
    rec = talk_recommended()
    # CLK: before -8 device pulls (low); -8..0 released (ready); then pairs
    level(svg, X(t0), X(-8), yC, yC + h, False, COL_DEV)
    svg.line(X(-8), yC + h, X(-8), yC, stroke=COL_DEV, width=2)
    level(svg, X(-8), X(rec[0]), yC, yC + h, True, COL_DEV)
    svg.text(X(-8) + 2, yC - 8, "device releases CLK = ready", 10, fill=COL_DEV)
    # DATA: host pulls until 0
    level(svg, X(t0), X(0), yD, yD + h, False, COL_HOST)
    svg.line(X(0), yD + h, X(0), yD, stroke=COL_HOST, width=2)
    level(svg, X(0), X(rec[0]), yD, yD + h, True, COL_DEV)
    svg.text(X(0) + 3, yD - 8, "GO: host releases DATA", 10, fill=COL_HOST)
    yS = 250
    samples = TALK_HOST_SAMPLE_CYCLES + [TALK_HOST_STATUS_CYCLE]
    for c in samples:
        for system, col, dy in (("NTSC", "#0a7d3b", 0), ("PAL", "#7a1fa2", 14)):
            x = X(us(c, system))
            svg.line(x, yC - 4, x, yS + dy, stroke=col, width=1, dash="3,3")
            svg.text(x, yS + dy + 12, f"{us(c, system):.1f}", 9, anchor="middle", fill=col)
    labels_c = ["b0", "b2", "b4", "b6"]
    labels_d = ["b1", "b3", "b5", "b7"]
    edges = rec + [TALK_EOI_HOLD_UNTIL_US]
    for k in range(4):
        bus_segment(svg, X(edges[k]), X(edges[k + 1]), yC, h, labels_c[k], COL_DEV)
        bus_segment(svg, X(edges[k]), X(edges[k + 1]), yD, h, labels_d[k], COL_DEV)
    bus_segment(svg, X(edges[4]), X(t1), yC, h, "status", COL_DEV)
    bus_segment(svg, X(edges[4]), X(us(TALK_HOST_ACK_CYCLE, "NTSC")), yD, h, "status", COL_DEV)
    svg.text(X(t1) - 2, yD + h + 46, "after status: host pulls DATA (ack) at 63 cycles", 10, anchor="end", fill=COL_HOST)
    svg.text(20, yS + 12, "host samples", 11, fill="#222")
    svg.text(20, yS + 26, "NTSC / PAL", 11, fill="#222")
    # recommended change marks
    yR = 300
    for k, r in enumerate(rec):
        svg.line(X(r), yR - 6, X(r), yR + 6, stroke=COL_DEV, width=2)
        svg.text(X(r), yR + 20, f"{r:.1f}", 10, anchor="middle", fill=COL_DEV)
    svg.text(20, yR + 4, "device changes", 11)
    svg.text(20, yR + 18, "(recommended)", 11)
    # 1541 ranges
    yJ = 345
    for lo, hi in J1541_TALK_SET_US + [J1541_TALK_STATUS_US]:
        svg.rect(X(lo), yJ - 7, X(hi) - X(lo), 14, "#999999", opacity=0.35)
    svg.text(20, yJ + 4, "real 1541 changes", 11)
    svg.text(20, yJ + 18, "(somewhere in grey)", 11)
    # axis
    yA = 395
    svg.line(X(t0), yA, X(t1), yA)
    for t in range(-10, 91, 10):
        svg.line(X(t), yA - 4, X(t), yA + 4)
        svg.text(X(t), yA + 18, f"{t}", 10, anchor="middle")
    svg.text(X(t1), yA + 30, "µs", 10, anchor="end")
    svg.text(20, 420, "Line colour = who drives it: blue host, orange device.  Hexagon = level depends on the data bit.  Released (high) = 1 in this direction.", 10, fill="#555")
    svg.save(path)


def diagram_listen(path):
    t0, t1 = -12.0, 92.0
    X0, X1 = 150, 1090
    def X(t): return X0 + (t - t0) / (t1 - t0) * (X1 - X0)
    svg = Svg(1120, 400)
    svg.text(20, 28, "JiffyDOS byte, host → device (host is talking).  Time in µs from GO (host releases CLK).  To scale.", 15, weight="bold")
    yC, yD, h = 90, 170, 34
    svg.text(20, yC + 22, "CLK", 14, weight="bold")
    svg.text(20, yD + 22, "DATA", 14, weight="bold")
    # DATA: device pulls until -8, releases = ready
    level(svg, X(t0), X(-8), yD, yD + h, False, COL_DEV)
    svg.line(X(-8), yD + h, X(-8), yD, stroke=COL_DEV, width=2)
    level(svg, X(-8), X(us(11, "PAL")), yD, yD + h, True, COL_DEV)
    svg.text(X(-8) + 2, yD - 8, "device releases DATA = ready", 10, fill=COL_DEV)
    # CLK: host pulls until 0
    level(svg, X(t0), X(0), yC, yC + h, False, COL_HOST)
    svg.line(X(0), yC + h, X(0), yC, stroke=COL_HOST, width=2)
    level(svg, X(0), X(us(11, "PAL")), yC, yC + h, True, COL_HOST)
    svg.text(X(0) + 3, yC - 8, "GO: host releases CLK", 10, fill=COL_HOST)
    writes = [us(c, "PAL") for c in LISTEN_HOST_WRITE_CYCLES] + [us(LISTEN_HOST_STATUS_CYCLE["more"], "PAL"),
                                                                  us(LISTEN_HOST_CLK_REPULL_CYCLE["more"], "PAL")]
    yS = 250
    for c in LISTEN_HOST_WRITE_CYCLES + [61, 76, 80]:
        for system, col, dy in (("NTSC", "#0a7d3b", 0), ("PAL", "#7a1fa2", 14)):
            x = X(us(c, system))
            svg.line(x, yC - 4, x, yS + dy, stroke=col, width=1, dash="3,3")
            svg.text(x, yS + dy + 12, f"{us(c, system):.1f}", 9, anchor="middle", fill=col)
    lc = ["b4", "b6", "b3", "b2"]
    ld = ["b5", "b7", "b1", "b0"]
    for k in range(4):
        bus_segment(svg, X(writes[k]), X(writes[k + 1]), yC, h, lc[k], COL_HOST)
        bus_segment(svg, X(writes[k]), X(writes[k + 1]), yD, h, ld[k], COL_HOST)
    bus_segment(svg, X(writes[4]), X(writes[5]), yC, h, "EOI?", COL_HOST)
    level(svg, X(writes[5]), X(t1), yC, yC + h, False, COL_HOST)
    level(svg, X(writes[4]), X(LISTEN_ACK_US), yD, yD + h, True, COL_HOST)
    svg.line(X(LISTEN_ACK_US), yD, X(LISTEN_ACK_US), yD + h, stroke=COL_DEV, width=2)
    level(svg, X(LISTEN_ACK_US), X(t1), yD, yD + h, False, COL_DEV)
    svg.text(X(LISTEN_ACK_US) + 3, yD + h + 14, "device ack", 10, fill=COL_DEV)
    svg.text(20, yS + 12, "host writes", 11)
    svg.text(20, yS + 26, "NTSC / PAL", 11)
    svg.text(X(us(80, "PAL")) + 4, yS - 6, "host checks ack", 9, fill="#222")
    yR = 305
    for r in listen_recommended() + [LISTEN_ACK_US]:
        svg.line(X(r), yR - 6, X(r), yR + 6, stroke=COL_DEV, width=2)
        svg.text(X(r), yR + 20, f"{r:.1f}", 10, anchor="middle", fill=COL_DEV)
    svg.text(20, yR + 4, "device samples", 11)
    svg.text(20, yR + 18, "(recommended)", 11)
    yA = 365
    svg.line(X(t0), yA, X(t1), yA)
    for t in range(-10, 91, 10):
        svg.line(X(t), yA - 4, X(t), yA + 4)
        svg.text(X(t), yA + 18, f"{t}", 10, anchor="middle")
    svg.text(20, 392, "Status slot: CLK pulled = more bytes follow, CLK released = EOI (last byte).  DATA is released by the host in the status slot.  Pulled (low) = 1 in this direction.", 10, fill="#555")
    svg.save(path)


def diagram_detect(path):
    """Detection handshake. Durations are the documented ones; drawn to scale."""
    t0, t1 = -150.0, 700.0
    X0, X1 = 150, 1090
    def X(t): return X0 + (t - t0) / (t1 - t0) * (X1 - X0)
    svg = Svg(1120, 360)
    svg.text(20, 28, "Detection under ATN: the host holds back bit 7 of a TALK/LISTEN byte.  Times from the end of bit 6 to scale; bits 5 and 6 drawn schematically.", 15, weight="bold")
    yA, yC, yD, h = 70, 130, 210, 30
    for y, n in ((yA, "ATN"), (yC, "CLK"), (yD, "DATA")):
        svg.text(20, y + 20, n, 14, weight="bold")
    level(svg, X(t0), X(t1), yA, yA + h, False, COL_HOST)
    svg.text(X(t0) + 4, yA - 6, "ATN pulled by host for the whole command", 10, fill=COL_HOST)
    # CLK: bits 5/6 before 0 (stylised one pulse each), then held low through hold, released for bit 7 later
    for a, b in ((-140, -110), (-70, -40)):
        level(svg, X(a), X(b), yC, yC + h, True, COL_HOST)
        svg.line(X(a), yC, X(a), yC + h, stroke=COL_HOST)
        svg.line(X(b), yC, X(b), yC + h, stroke=COL_HOST)
    for a, b in ((t0, -140), (-110, -70), (-40, 0)):
        level(svg, X(a), X(b), yC, yC + h, False, COL_HOST)
    svg.text(X(-125), yC - 6, "bit 5", 10, anchor="middle", fill=COL_HOST)
    svg.text(X(-55), yC - 6, "bit 6", 10, anchor="middle", fill=COL_HOST)
    hold_start = DETECT_TIMEOUT_US
    hold_end = DETECT_TIMEOUT_US + DETECT_HOLD_US
    bit7 = hold_end + 100   # host code path from seeing DATA released to releasing CLK for bit 7: ~90-110 cycles
    level(svg, X(0), X(bit7), yC, yC + h, False, COL_HOST)
    svg.text(X(0) + 4, yC + h + 14, "end of bit 6: host keeps CLK pulled (holds back bit 7)", 10, fill=COL_HOST)
    svg.line(X(bit7), yC + h, X(bit7), yC, stroke=COL_HOST)
    level(svg, X(bit7), X(bit7 + 30), yC, yC + h, True, COL_HOST)
    svg.line(X(bit7 + 30), yC, X(bit7 + 30), yC + h, stroke=COL_HOST)
    level(svg, X(bit7 + 30), X(t1), yC, yC + h, False, COL_HOST)
    svg.text(X(bit7 + 15), yC - 6, "bit 7 (~90–110 µs after release)", 10, anchor="middle", fill=COL_HOST)
    # DATA: released by host at 0; device pulls from timeout for hold
    bus_segment(svg, X(-150), X(0), yD, h, "bits 5, 6 (host)", COL_HOST)
    level(svg, X(0), X(hold_start), yD, yD + h, True, COL_BOTH)
    svg.line(X(hold_start), yD, X(hold_start), yD + h, stroke=COL_DEV, width=2)
    level(svg, X(hold_start), X(hold_end), yD, yD + h, False, COL_DEV)
    svg.line(X(hold_end), yD + h, X(hold_end), yD, stroke=COL_DEV, width=2)
    level(svg, X(hold_end), X(bit7), yD, yD + h, True, COL_BOTH)
    bus_segment(svg, X(bit7), X(bit7 + 30), yD, h, "b7", COL_HOST)
    svg.text((X(hold_start) + X(hold_end)) / 2, yD + h + 14, "device pulls DATA = \"I speak JiffyDOS\"", 10, anchor="middle", fill=COL_DEV)
    # host window
    win_end_pal = us(DETECT_HOST_WINDOW_CYCLES, "PAL")
    win_end_ntsc = us(DETECT_HOST_WINDOW_CYCLES, "NTSC")
    yW = 285
    svg.rect(X(0), yW - 8, X(win_end_ntsc) - X(0), 16, COL_HOST, opacity=0.25)
    svg.text(X(0) + 4, yW + 4, f"host polls DATA for 372 cycles ({win_end_ntsc:.0f}–{win_end_pal:.0f} µs, longer if a badline intervenes)", 10, fill=COL_HOST)
    svg.rect(X(0), yW + 14, X(hold_start) - X(0), 16, COL_DEV, opacity=0.25)
    svg.text(X(0) + 4, yW + 26, f"device waits {DETECT_TIMEOUT_US:.0f} µs with no CLK release (recommended; real drives 200–218)", 10, fill=COL_DEV)
    yA2 = 340
    svg.line(X(t0), yA2, X(t1), yA2)
    for t in range(-100, 701, 100):
        svg.line(X(t), yA2 - 4, X(t), yA2 + 4)
        svg.text(X(t), yA2 + 16, f"{t}", 10, anchor="middle")
    svg.save(path)


def main():
    print("## Host event table\n")
    print(table_host_events())
    print("\n## Device -> host change windows\n")
    print(table_talk())
    print("\n## Host -> device sample windows\n")
    print(table_listen())
    print("\n## Margins of the recommended device timings\n")
    print(margins_report())
    if "--svg" in sys.argv:
        d = sys.argv[sys.argv.index("--svg") + 1]
        os.makedirs(d, exist_ok=True)
        diagram_talk(os.path.join(d, "byte-device-to-host.svg"))
        diagram_listen(os.path.join(d, "byte-host-to-device.svg"))
        diagram_detect(os.path.join(d, "detection.svg"))
        print(f"\nSVG diagrams written to {d}")


if __name__ == "__main__":
    main()
