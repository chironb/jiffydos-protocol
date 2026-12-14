; jd_host.inc - shared definitions for the 6502 (C64 host side) examples.
; ca65 syntax. Original code written for docs/jiffydos-protocol.md.

CIA2_PRA    = $DD00     ; serial bus port
                        ;   write: bit 3 ATN out, bit 4 CLK out, bit 5 DATA out
                        ;          (1 = PULL the line low; outputs are inverted)
                        ;   read:  bit 6 CLK in, bit 7 DATA in
                        ;          (1 = line is HIGH; inputs are not inverted)
                        ;   bits 0-2: VIC bank and user port PA2 - always preserve
VIC_D011    = $D011     ; bits 0-2: vertical fine scroll (YSCROLL)
VIC_RASTER  = $D012     ; low 8 bits of the current raster line
VIC_SPRITES = $D015     ; sprite enable

ATN_OUT     = %00001000
CLK_OUT     = %00010000
DATA_OUT    = %00100000

; Zero-page work area (8 bytes). Zero page matters: the timed code below
; counts on 3-cycle zero-page loads and stores.
.globalzp jd_base, jd_value, jd_temp, jd_work
