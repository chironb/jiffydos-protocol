#!/bin/sh
# Runs every automatic check in this repository.
# Set CC65_BIN to the folder holding ca65 and ld65, and PIOASM to the pioasm
# binary, if they are not on your PATH.
set -e
cd "$(dirname "$0")/.."

echo "== Timing model (tables and diagrams)"
python3 tools/timing_model.py --svg docs/diagrams > /dev/null
echo "ok: docs/diagrams regenerated"

echo "== PIO cycle annotations"
python3 tools/pio_timing_check.py examples/pico/jiffydos.pio

PIOASM="${PIOASM:-pioasm}"
if command -v "$PIOASM" > /dev/null 2>&1; then
    echo "== PIO assembly"
    "$PIOASM" -o c-sdk examples/pico/jiffydos.pio /tmp/jiffydos.pio.h
    echo "ok: jiffydos.pio assembles"
else
    echo "-- skipped PIO assembly (pioasm not found)"
fi

echo "== C reference implementation against the simulated host"
cc -O2 -Wall -Wextra -o /tmp/jd_sim_test examples/c/tests/sim_test.c examples/c/jiffydos_device.c
/tmp/jd_sim_test | tail -1

echo "== 6502 routines in the simulated C64"
if command -v ca65 > /dev/null 2>&1 || [ -n "$CC65_BIN" ]; then
    CC65_BIN="${CC65_BIN:-$(dirname "$(command -v ca65)")}" python3 tools/sim6502_test.py | tail -6
else
    echo "-- skipped (cc65 not found)"
fi
