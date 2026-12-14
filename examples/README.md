# Examples

Reference code for the specification in `../docs/jiffydos-protocol.md`.
All of it was written for this project; none of it contains JiffyDOS ROM code.

| Folder | Language | Status |
|---|---|---|
| `c/` | Portable C (C99), device side | Passes the simulation test bench (`c/tests/sim_test.c`). Not yet run on hardware. |
| `pico/` | RP2040 / RP2350 PIO assembly + C (pico-sdk) | PIO programs assemble with `pioasm` and their timing is machine-checked. The C glue has not yet been compiled for a Pico. |
| `6502/` | 6502 assembly (ca65), C64 host side | Passes the simulated-C64 test bench (`../tools/sim6502_test.py`). Not yet run on a real C64. |

## Using the Pico example

Add the three files to a pico-sdk project and let CMake run pioasm:

```cmake
add_executable(my_device main.c jiffydos_pio.c ../c/jiffydos_device.c)
pico_generate_pio_header(my_device ${CMAKE_CURRENT_LIST_DIR}/jiffydos.pio)
target_link_libraries(my_device pico_stdlib hardware_pio)
```

Pins are set at the top of `jiffydos_pio.c` (CLK = GPIO2, DATA = GPIO3,
ATN = GPIO4). For a first bench test wired straight to the bus, use a Pico 2:
its GPIOs tolerate 5 V while powered. Read §10.3 of the specification first.

## Using the 6502 examples

Assemble with ca65 and link with your project. They expect a 9-byte
zero-page area (segment `ZEROPAGE`) and run with interrupts and sprites off;
see the header of each file.
