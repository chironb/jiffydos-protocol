# Changelog

All notable changes to the specification and its examples.
Versions follow the specification's version number.

## 1.0-draft (2026-12-14)

First edition.

- Specification covering detection, both byte directions, LOAD block mode,
  timing reference, implementation guide, pitfalls and a measurement checklist.
- Timing model (`tools/timing_model.py`) that generates every table and
  diagram from the host cycle counts.
- Portable C reference implementation of the device side, with a simulation
  test bench: 18,480 of 18,480 simulated transfers pass.
- Raspberry Pi Pico PIO programs (assembled with pioasm; cycle annotations
  machine-checked) and glue code (not yet compiled for a Pico).
- 6502 host-side routines (detection on any KERNAL, `$A3` probe, byte
  transfers), simulated with py65 including badline stalls: 1,320 of 1,320 runs
  pass.
- Not yet verified on real hardware; see §12 of the specification.
