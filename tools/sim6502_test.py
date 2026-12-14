#!/usr/bin/env python3
"""
Runs the 6502 examples (examples/6502) in a simulated C64 and checks them.

What is simulated
  - A 6502 (py65) running the assembled code, cycle-counted.
  - The CIA 2 serial port $DD00 (outputs inverted, inputs not inverted).
  - The VIC raster counter ($D011/$D012, PAL: 63 cycles x 312 lines) and
    BADLINES: when the raster passes a badline, the CPU is stalled 40 cycles,
    as on a real C64. A stall inside a timed section is reported as a failure:
    that tests the raster guard as well as the cycle counts.
  - Devices on the serial bus, written from the specification:
      * a JiffyDOS talker / listener using the spec's recommended timing,
      * a standard listener that answers ATN, with or without JiffyDOS.

Requires: py65 (pip install py65) and ca65/ld65 from cc65 (set CC65_BIN).

    python3 tools/sim6502_test.py
"""
import os
import random
import shutil
import subprocess
import sys
import tempfile

from py65.devices.mpu6502 import MPU
from py65.memory import ObservableMemory

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "examples", "6502")
CC65_BIN = os.environ.get("CC65_BIN") or os.path.dirname(shutil.which("ca65") or "ca65")

PAL_US = 1e6 / 985248.6
CYCLES_PER_LINE, LINES = 63, 312
YSCROLL = 3

# Device timing from the spec (microseconds after GO)
TALK_CHANGE_US = [7.0, 20.5, 31.0, 41.5, 52.5]
LISTEN_SAMPLE_US = [17.0, 29.0, 40.5, 53.0, 67.0]
LISTEN_ACK_US = 70.0

LINKER_CFG = """
MEMORY { ZP: start=$F0, size=$10, type=rw; RAM: start=$C000, size=$1000, file=%O; }
SEGMENTS { ZEROPAGE: load=ZP, type=zp; CODE: load=RAM, type=ro; }
"""


def build():
    tmp = tempfile.mkdtemp()
    cfg = os.path.join(tmp, "link.cfg")
    open(cfg, "w").write(LINKER_CFG)
    objs = []
    for name in ("jd_host_bytes", "jd_detect"):
        obj = os.path.join(tmp, name + ".o")
        subprocess.run([os.path.join(CC65_BIN, "ca65"), "-I", SRC, "-o", obj,
                        os.path.join(SRC, name + ".s")], check=True)
        objs.append(obj)
    binary, labels = os.path.join(tmp, "out.bin"), os.path.join(tmp, "labels.txt")
    subprocess.run([os.path.join(CC65_BIN, "ld65"), "-C", cfg, "-o", binary,
                    "-Ln", labels] + objs, check=True)
    symbols = {}
    for line in open(labels):
        parts = line.split()
        if len(parts) >= 3:
            symbols[parts[2].lstrip(".")] = int(parts[1], 16)
    return open(binary, "rb").read(), symbols


class Bus:
    """Open-collector CLK and DATA plus ATN. Each driver has a history of
    (cycle, pulls) per line; a line is low if any driver pulls it."""

    def __init__(self):
        self.host = {"atn": [(0, False)], "clk": [(0, False)], "data": [(0, False)]}

    @staticmethod
    def state(history, cycle):
        value = history[0][1]
        for c, pulls in history:
            if c <= cycle:
                value = pulls
            else:
                break
        return value


class C64:
    def __init__(self, binary, symbols, device=None, start_cycle=0, host_pulls=()):
        self.mem = ObservableMemory()
        self.mpu = MPU(memory=self.mem)
        for i, b in enumerate(binary):
            self.mem[0xC000 + i] = b
        self.sym = symbols
        self.device = device
        self.bus = Bus()
        self.latch = 0x03            # $DD00 output latch, VIC bank bits
        for name, bit in (("clk", 0x10), ("data", 0x20)):
            if name in host_pulls:
                self.latch |= bit
                self.bus.host[name] = [(0, True)]
        self.mpu.processorCycles = start_cycle
        self.checked_until = start_cycle
        self.access_offset = 3
        self.stalls = []             # cycles at which a badline stalled the CPU
        self.timed_windows = []      # (start, end) of timed sections, from GO writes
        self.mem.subscribe_to_read([0xDD00], self.read_port)
        self.mem.subscribe_to_write([0xDD00], self.write_port)
        self.mem.subscribe_to_read([0xD012], lambda a: (self.raster() & 0xFF))
        self.mem.subscribe_to_read([0xD011], lambda a: 0x18 | YSCROLL | ((self.raster() >> 1) & 0x80))
        self.go_cycles = []
        self.port_reads = []         # (cycle, value)
        self.port_writes = []        # (cycle, value)

    def now(self):
        # py65 counts cycles after an instruction completes. The access we see
        # in a callback happens on the LAST cycle of the instruction for the
        # absolute loads/stores used on $DD00/$D012 (4-cycle instructions).
        return self.mpu.processorCycles + self.access_offset

    def raster(self):
        return (self.now() // CYCLES_PER_LINE) % LINES

    def line_low(self, name, cycle):
        return Bus.state(self.bus.host[name], cycle) or self.device.pulls(name, cycle)

    def read_port(self, addr):
        c = self.now()
        self.device.advance_to(c, self)
        value = self.latch & 0x3F
        if not self.line_low("clk", c):
            value |= 0x40
        if not self.line_low("data", c):
            value |= 0x80
        self.port_reads.append((c, value))
        return value

    def write_port(self, addr, value):
        c = self.now()
        self.device.advance_to(c, self)
        old = self.latch
        self.latch = value
        self.port_writes.append((c, value))
        for bit, name in ((0x08, "atn"), (0x10, "clk"), (0x20, "data")):
            if (old ^ value) & bit:
                self.bus.host[name].append((c, bool(value & bit)))
        self.device.on_host_write(c, self)

    def call(self, routine, a=0, carry=False, max_cycles=3_000_000):
        sp = self.mpu.sp
        self.mem[0x0100 + sp] = 0xFF   # return to $FFFF+1 = $0000 -> BRK sentinel
        self.mem[0x0100 + sp - 1] = 0xFE
        self.mpu.sp = (sp - 2) & 0xFF
        self.mem[0xFFFF] = 0x00
        self.mpu.pc = self.sym[routine]
        self.mpu.a = a
        self.mpu.p = (self.mpu.p & ~0x01) | (0x01 if carry else 0)
        start = self.mpu.processorCycles
        while self.mpu.pc != 0xFFFF:
            if self.mpu.processorCycles - start > max_cycles:
                raise RuntimeError(f"{routine}: did not return")
            self.mpu.step()
            self.apply_badlines()
        return self.mpu.a, bool(self.mpu.p & 0x01), self.mpu.y

    def apply_badlines(self):
        """Stall the CPU 40 cycles whenever it runs past cycle 14 of a badline
        (approximation of the VIC's DMA; good enough to catch any badline
        that lands inside a timed section)."""
        c = self.mpu.processorCycles
        start = self.checked_until
        line_start = (start // CYCLES_PER_LINE) * CYCLES_PER_LINE
        while line_start <= c:
            dma = line_start + 14
            line = (line_start // CYCLES_PER_LINE) % LINES
            if start < dma <= c and 0x30 <= line <= 0xF7 and (line & 7) == YSCROLL:
                self.mpu.processorCycles += 40
                self.stalls.append(dma)
                c += 40
            line_start += CYCLES_PER_LINE
        self.checked_until = c


# ------------------------------------------------------------------ devices
class TalkingDevice:
    """Device -> host byte with the spec's timing. GO = host releases DATA."""

    def __init__(self, value, status, latency_us, start=0):
        self.value, self.status, self.latency = value, status, latency_us / PAL_US
        self.ready_at = start + random.randint(50, 400)  # device releases CLK (ready)
        self.go = None

    def advance_to(self, cycle, c64):
        pass

    def on_host_write(self, cycle, c64):
        if self.go is None and not (c64.latch & 0x20) and cycle >= self.ready_at:
            self.go = cycle + self.latency

    def item_at(self, cycle):
        if self.go is None or cycle < self.go + TALK_CHANGE_US[0] / PAL_US:
            return None
        k = max(i for i, t in enumerate(TALK_CHANGE_US) if cycle >= self.go + t / PAL_US)
        return k

    def pulls(self, name, cycle):
        if cycle < self.ready_at:
            return name == "clk"          # talker idle: CLK pulled
        k = self.item_at(cycle)
        if k is None:
            return False                  # ready: both released
        if k < 4:
            bit = (self.value >> (2 * k + (0 if name == "clk" else 1))) & 1
            return bit == 0               # released = 1 in this direction
        status_pulls = {"more": ("clk",), "eoi": ("data",), "error": ()}[self.status]
        return name in status_pulls


class ListeningDevice:
    """Host -> device byte with the spec's timing. GO = host releases CLK."""

    def __init__(self, latency_us, start=0):
        self.latency = latency_us / PAL_US
        self.ready_at = start + random.randint(50, 400)  # device releases DATA (ready)
        self.go = None
        self.samples = []

    def advance_to(self, cycle, c64):
        if self.go is None:
            return
        while len(self.samples) < 5:
            t = self.go + LISTEN_SAMPLE_US[len(self.samples)] / PAL_US
            if t > cycle:
                break
            self.samples.append((not c64.line_low("clk", t), not c64.line_low("data", t)))

    def on_host_write(self, cycle, c64):
        if self.go is None and cycle >= self.ready_at and not (c64.latch & 0x10):
            self.go = cycle + self.latency

    def pulls(self, name, cycle):
        if name != "data":
            return False
        if cycle < self.ready_at:
            return True                   # listener busy: DATA pulled
        if self.go is not None and cycle >= self.go + LISTEN_ACK_US / PAL_US:
            return True                   # acknowledge
        return False

    def decoded(self):
        clock_bits, data_bits = (4, 6, 3, 2), (5, 7, 1, 0)
        value = 0
        for k in range(4):
            clk_high, data_high = self.samples[k]
            if not clk_high:
                value |= 1 << clock_bits[k]
            if not data_high:
                value |= 1 << data_bits[k]
        return value, self.samples[4][0]   # EOI = CLK high in status


class StandardDevice:
    """Standard serial listener under ATN, optionally answering JiffyDOS.
    Steps once per microsecond (cycle) of host time."""

    def __init__(self, number, jiffydos, present=True, start=0):
        self.number, self.jiffydos, self.present = number, jiffydos, present
        self.t = start
        self.state = "idle"
        self.pull_data = False
        self.events = [(0, False)]
        self.bits = 0
        self.nbits = 0
        self.clk_low_since = 0
        self.answered = False
        self.release_at = None

    def set_data(self, t, pulls):
        if pulls != self.pull_data:
            self.pull_data = pulls
            self.events.append((t, pulls))

    def pulls(self, name, cycle):
        if name != "data" or not self.present:
            return False
        return Bus.state(self.events, cycle)

    def on_host_write(self, cycle, c64):
        pass

    def advance_to(self, cycle, c64):
        if not self.present:
            return
        while self.t < cycle:
            self.t += 1
            t = self.t
            atn_low = Bus.state(c64.bus.host["atn"], t)
            clk_low = c64.line_low("clk", t)
            data_line_high = not c64.line_low("data", t)
            if self.release_at is not None:
                if t >= self.release_at:
                    self.set_data(t, False)
                    self.release_at = None
                continue
            if not atn_low:
                if self.state != "idle":
                    self.set_data(t, False)
                    self.state = "idle"
                continue
            if self.state == "idle":
                self.set_data(t + 20, True)          # answer ATN by pulling DATA
                self.state = "wait_talker"
            elif self.state == "wait_talker":
                if not clk_low:                      # talker ready to send
                    self.set_data(t + 5, False)      # ready for data
                    self.state = "wait_first_clk_low"
                    self.bits, self.nbits = 0, 0
            elif self.state == "wait_first_clk_low":
                if clk_low:                          # talker starts bit 0
                    self.state = "wait_bit"
                    self.clk_low_since = t
            elif self.state == "wait_bit":
                if not clk_low:
                    self.bits |= (1 if data_line_high else 0) << self.nbits
                    self.state = "wait_bit_end"
                elif (self.nbits == 7 and self.jiffydos and not self.answered
                      and t - self.clk_low_since > 218 / PAL_US):
                    seven = self.bits & 0x7F
                    if (seven & 0x60) in (0x20, 0x40) and (seven & 0x1F) == self.number:
                        self.answered = True
                        self.set_data(t, True)
                        self.release_at = t + 101 / PAL_US
            elif self.state == "wait_bit_end":
                if clk_low:
                    self.nbits += 1
                    self.clk_low_since = t
                    if self.nbits == 8:
                        self.set_data(t + 10, True)  # acknowledge the byte
                        self.state = "wait_talker"
                    else:
                        self.state = "wait_bit"


# -------------------------------------------------------------------- tests
def timed_section_ok(c64, go_cycle, length):
    return not any(go_cycle <= s <= go_cycle + length for s in c64.stalls)


def main():
    random.seed(7)
    binary, symbols = build()
    failures = 0
    runs = 0

    def run(routine, make_device, host_pulls, a=0, carry=False, random_start=True):
        start = random.randint(0, CYCLES_PER_LINE * LINES) if random_start else 1000
        dev = make_device(start)
        c64 = C64(binary, symbols, dev, start, host_pulls)
        result = c64.call(routine, a=a, carry=carry)
        return c64, dev, result

    # Cycle check: $DD00 accesses after GO, against the spec's tables
    c64, dev, _ = run("jd_receive_byte", lambda s: TalkingDevice(0xA5, "more", 0.2, s), ("data",), random_start=False)
    go = next(c for c, v in c64.port_writes if not (v & 0x20))
    reads = [c - go for c, v in c64.port_reads if c > go][:5]
    writes = [c - go for c, v in c64.port_writes if c > go][:1]
    print("receive: reads at", reads, "ack write at", writes, "(spec: 16 26 37 48 59, ack 63)")
    if reads != [16, 26, 37, 48, 59] or writes != [63]:
        print("FAIL receive cycle offsets"); failures += 1

    c64, dev, _ = run("jd_send_byte", lambda s: ListeningDevice(0.2, s), ("clk",), a=0x5A, random_start=False)
    go = next(c for c, v in c64.port_writes if not (v & 0x10))
    writes = [c - go for c, v in c64.port_writes if c > go][:6]
    reads = [c - go for c, v in c64.port_reads if c > go][:1]
    print("send: writes at", writes, "ack read at", reads, "(spec: 11 24 35 48 61 76, ack 80)")
    if writes != [11, 24, 35, 48, 61, 76] or reads != [80]:
        print("FAIL send cycle offsets"); failures += 1

    # Every byte value, both directions, random start times (so the raster
    # guard meets real badline stalls)
    stalls_seen = 0
    for value in range(256):
        for status in ("more", "eoi", "error"):
            c64, dev, (a, carry, y) = run("jd_receive_byte",
                                          lambda s: TalkingDevice(value, status, random.uniform(0, 1.0), s), ("data",))
            stalls_seen += len(c64.stalls)
            go = next(c for c, v in c64.port_writes if not (v & 0x20))
            want_y = {"more": 0, "eoi": 0x40, "error": 0x42}[status]
            ok = a == value and y == want_y and timed_section_ok(c64, go, 63)
            runs += 1
            if not ok:
                failures += 1
                if failures < 10:
                    print(f"FAIL receive value={value} status={status} got a={a} y={y:#x} stalls={c64.stalls} go={go}")
        for eoi in (False, True):
            c64, dev, (a, carry, y) = run("jd_send_byte", lambda s: ListeningDevice(random.uniform(0, 1.0), s),
                                          ("clk",), a=value, carry=eoi)
            stalls_seen += len(c64.stalls)
            got, got_eoi = dev.decoded()
            go = next(c for c, v in c64.port_writes if not (v & 0x10))
            ok = got == value and got_eoi == eoi and carry is False and timed_section_ok(c64, go, 80)
            runs += 1
            if not ok:
                failures += 1
                if failures < 10:
                    print(f"FAIL send value={value} eoi={eoi} got={got} eoi={got_eoi} carry={carry}")
    print(f"byte runs done; badline stalls that happened outside timed sections: {stalls_seen}")

    # Detection
    cases = [
        ("JiffyDOS device 8, probe 8", (8, True, True), 8, (True, 0x00)),
        ("standard device 8, probe 8", (8, False, True), 8, (False, 0x00)),
        ("JiffyDOS device 8, probe 9", (8, True, True), 9, (False, 0x00)),
        ("no device, probe 8", (8, True, False), 8, (False, 0x80)),
    ]
    for name, (number, jiffy, present), probe, (want_carry, want_a) in cases:
        bad = 0
        for repeat in range(10):
            c64, dev, (a, carry, y) = run("jd_detect", lambda s: StandardDevice(number, jiffy, present, s), (), a=probe)
            runs += 1
            if (carry, a) != (want_carry, want_a):
                bad += 1
        failures += bad
        print(f"detect: {name}: {'OK' if not bad else f'FAIL ({bad} of 10)'}")

    print(f"{runs - failures} of {runs} simulated 6502 runs passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
