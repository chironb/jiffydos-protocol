# JiffyDOS Protocol

A written specification of the **JiffyDOS fast serial protocol** used by
Commodore computers and disk drives, for people who want to build **new
devices that speak it**: drive replacements, bus adapters, SD card and
network devices, PC interfaces, or their own C64 software.

**→ Read the specification: [docs/jiffydos-protocol.md](docs/jiffydos-protocol.md)**

## What is JiffyDOS?

The Commodore 64 talks to its disk drives over a slow serial cable. JiffyDOS
is a replacement ROM (for the computer and the drive) that makes that cable
about ten times faster when both ends have it. It is sold by RETRO Innovations
at [jiffydos.com](https://www.jiffydos.com/).

Many modern devices, such as SD2IEC, also speak the JiffyDOS protocol. This
document collects what they had to work out, in one place, with exact timing.

## Status

**Version 1.0-draft.** The specification was put together from published
analyses of the original ROMs and checked against three independent device
implementations. The example code passes simulation tests. **Nothing here has
been measured on real hardware for this document yet.** Everything that
still needs a measurement is marked and listed in §12 of the specification.

## What's inside

| Folder | Contents |
|---|---|
| `docs/` | The specification, and timing diagrams generated from its numbers |
| `examples/c/` | A portable C reference implementation of the device side, plus a test bench that runs it against a simulated C64 |
| `examples/pico/` | Raspberry Pi Pico PIO programs for the timed byte transfers, plus glue code (untested sketch) |
| `examples/6502/` | C64-side routines: JiffyDOS detection on any KERNAL, and byte transfers (ca65 syntax) |
| `tools/` | The timing model that produces every number and diagram, and the test benches |

## What it is not

- Not a copy of JiffyDOS. It contains no ROM code and does not describe the
  KERNAL or DOS features (wedge commands, function keys and so on).
- Not a replacement for buying JiffyDOS. A device that speaks this protocol
  only goes faster when the computer has a JiffyDOS ROM.

## Running the checks

You need a C compiler and Python 3. For the 6502 checks you also need
[cc65](https://cc65.github.io/) and [py65](https://github.com/mnaberez/py65)
(`pip install py65`). For the PIO assembly check you need `pioasm` from the
[pico-sdk](https://github.com/raspberrypi/pico-sdk).

```sh
./tools/run_all_checks.sh
```

## Credits

Built on the work of **Jochen Adler**, whose cycle-by-cycle analysis of the
JiffyDOS ROMs (1999–2005) and IEC2IEEE adapter firmware are the foundation of
this document, and checked against **sd2iec** (Ingo Korb and contributors)
and **IECDevice** (David Hansel). Full sources are in §14 of the
specification.

Written by Chiron Bramberger ([Chiron-Studios](https://www.chiron-studios.com/))
with Claude (Anthropic).

## Contributing

Corrections and logic-analyzer captures from real hardware are very welcome.

## Machine Tools Disclosure

<table>
<tr>
<td width="240" valign="top"><a href="https://github.com/chironb/Machine-Generated-Disclosure-Logos"><img src="https://raw.githubusercontent.com/chironb/Machine-Generated-Disclosure-Logos/main/Machine_Logos_Level4_Machine_Assembled_150DPI.png" width="220" alt="HUMAN CRAFTED logo"></a></td>
<td valign="top">

**MACHINE ASSEMBLED**

Created with skilled human oversight and machine tools in which the majority of the final work is generated.

This project is based on a lot of test programs and research I've been doing on the next version of [ChiCLI](https://github.com/chironb/ChiCLI) as well as [Disk Blaster](https://github.com/chironb/ChironsDiskBlaster) as well as the building of a prototype of an IEC to IEEE-488 adapter by Jochen Adler, and all the research and development I did with Disk Blaster using OpenCBM, as well as the AI driven project [ZoomBlaster](https://github.com/chironb/ZoomBlaster) for the purposes of future development. 

I have also have repos of documentation that will hopefully be helpful to the OpenCBM team, or anyone else doing work with Commodore drives, in any future development: This reference --> [Commodore Drive Reference](https://github.com/chironb/commodore-drive-reference) and a [JiffyDOS Protocol Reference](https://github.com/chironb/commodore-drive-reference) such that many of the hard-earned lessons I've uncovered in ChiCLI, DiskBlaster, and in this project, can benefit future projects in the Commodore community! 

Additionally there is a [CC65 Guide](https://github.com/chironb/cc65-guide) that is based on previous work and a test suite to help 6502-based vintage computing developers in their future work. The guide is intended for both a human programmer as well as an input to an AI development tool. I hope this is helpful as well!

*[What does this logo mean?](https://github.com/chironb/Machine-Generated-Disclosure-Logos)*

</td>
</tr>
</table>
Please open an issue or pull request, and say which machine (PAL or NTSC),
which ROMs and which drive or device you used.

## License

MIT. See [LICENSE](LICENSE).
