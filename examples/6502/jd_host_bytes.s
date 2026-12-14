; jd_host_bytes.s - JiffyDOS byte transfers, HOST (C64) side, ca65 syntax.
;
; Companion to docs/jiffydos-protocol.md §6, §7 and §10.4. Original code: it
; reproduces the protocol's TIMING (which bus access happens on which cycle),
; not the JiffyDOS KERNAL's code. Cycle counts were checked by running this
; code in a 6502 simulator (tools/sim6502_test.py) against device models.
; NOT YET TESTED ON A REAL C64.
;
; Use these when you talk to a device yourself (your own OS, loader or
; utility) after a successful detection (jd_detect.s). On a C64 that already
; has a JiffyDOS KERNAL, the KERNAL's own CHRIN/CHROUT do all of this.
;
; Preconditions for both routines
;   - JiffyDOS was negotiated with the device in the current TALK/LISTEN.
;   - Interrupts disabled (SEI). NMIs (RESTORE key, CIA 2) must not fire.
;   - Sprites disabled ($D015 = 0): sprite DMA steals cycles on any line.
;   - The routines wait for a raster position with no badline in the next
;     three lines, so the screen may stay on.

            .include "jd_host.inc"

            .export jd_receive_byte, jd_send_byte

            .zeropage
jd_base:    .res 1      ; $DD00 bits 0-2, everything released
jd_value:   .res 1
jd_temp:    .res 1
jd_work:    .res 6      ; samples (receive) / prepared port values (send)

            .code

; ---------------------------------------------------------------------------
; wait_for_safe_raster: return at a moment when neither this raster line
; nor the next two are badlines. A badline happens when (RASTER & 7) ==
; YSCROLL (inside the display window); the VIC then stops the CPU for about
; 40 cycles, which would wreck the timing. Our timed sections take about 90
; cycles from the raster read, so they can reach two lines further.
; Accept (RASTER - YSCROLL) & 7 in 1..5.
; Clobbers A. Takes jd_temp.
; ---------------------------------------------------------------------------
wait_for_safe_raster:
            lda VIC_D011
            and #%00000111
            sta jd_temp             ; YSCROLL
@again:     lda VIC_RASTER
            sec
            sbc jd_temp
            and #%00000111
            beq @again              ; 0: this line may be a badline
            cmp #6
            bcs @again              ; 6, 7: a badline within two lines
            rts

; ---------------------------------------------------------------------------
; jd_receive_byte: device -> host (we are the listener).
; Entry: we pull DATA, the device pulls CLK (normal listener idle).
; Exit:  A = byte, Y = status: $00 more bytes, $40 last byte (EOI),
;        $42 error / no data (like ST). We pull DATA again (acknowledge).
; ---------------------------------------------------------------------------
jd_receive_byte:
            lda CIA2_PRA
            and #%00000111
            sta jd_base
            ora #DATA_OUT
            tax                     ; X = "pull DATA" value, for the ack
@ready:     bit CIA2_PRA            ; wait for the device: CLK released
            bvc @ready
            jsr wait_for_safe_raster

            lda jd_base
            sta CIA2_PRA            ; cycle 0   GO: release DATA
            nop                     ;  2
            nop                     ;  4
            nop                     ;  6
            nop                     ;  8
            nop                     ; 10
            nop                     ; 12
            lda CIA2_PRA            ; 16  sample pair 1 (b0 on CLK, b1 on DATA)
            sta jd_work+0           ; 19
            bit jd_temp             ; 22  (3-cycle filler)
            lda CIA2_PRA            ; 26  sample pair 2 (b2, b3)
            sta jd_work+1           ; 29
            nop                     ; 31
            nop                     ; 33
            lda CIA2_PRA            ; 37  sample pair 3 (b4, b5)
            sta jd_work+2           ; 40
            nop                     ; 42
            nop                     ; 44
            lda CIA2_PRA            ; 48  sample pair 4 (b6, b7)
            sta jd_work+3           ; 51
            nop                     ; 53
            nop                     ; 55
            lda CIA2_PRA            ; 59  sample status
            stx CIA2_PRA            ; 63  acknowledge: pull DATA
            sta jd_work+4

            ; Decode (no longer time-critical). In each sample bit 7 = DATA,
            ; bit 6 = CLK, and a HIGH line means 1 in this direction. Walk the
            ; samples from pair 4 down to pair 1, shifting DATA then CLK in.
            ldy #3
@decode:    lda jd_work,y
            asl                     ; C = DATA = odd bit
            rol jd_value
            asl                     ; C = CLK = even bit
            rol jd_value
            dey
            bpl @decode

            ldy #$00
            bit jd_work+4           ; V = CLK, N = DATA (status sample)
            bvc @done               ; CLK low: more bytes follow
            bmi @error              ; CLK high, DATA high: error / no data
            ldy #$40                ; CLK high, DATA low: EOI (last byte)
            bne @done
@error:     ldy #$42
@done:      lda jd_value
            rts

; ---------------------------------------------------------------------------
; jd_send_byte: host -> device (we are the talker).
; Entry: A = byte, C = 1 if this is the last byte (EOI).
;        We pull CLK, the device pulls DATA (normal talker idle).
; Exit:  C = 0 if the device acknowledged, C = 1 if not (time out).
;        We pull CLK again.
; ---------------------------------------------------------------------------
jd_send_byte:
            sta jd_value
            lda #0
            rol                     ; A = 1 if EOI
            sta jd_temp
            lda CIA2_PRA
            and #%00000111
            sta jd_base

            ; Prepare the five port values. Host -> device: PULLED means 1.
            ; Pairs (CLK, DATA): (b4,b5) (b6,b7) (b3,b1) (b2,b0).
            ldx #0
            ldy #0
@pairs:     lda jd_base
            sta jd_work,x
            lda jd_value
            and clock_bit_mask,y
            beq @clock_zero
            lda jd_work,x
            ora #CLK_OUT
            sta jd_work,x
@clock_zero:
            lda jd_value
            and data_bit_mask,y
            beq @data_zero
            lda jd_work,x
            ora #DATA_OUT
            sta jd_work,x
@data_zero: inx
            iny
            cpy #4
            bne @pairs
            lda jd_base             ; status: DATA released;
            ldx jd_temp             ; CLK pulled = more, released = EOI
            bne @eoi
            ora #CLK_OUT
@eoi:       sta jd_work+4
            lda jd_base
            ora #CLK_OUT
            sta jd_work+5           ; afterwards: pull CLK again

@ready:     bit CIA2_PRA            ; wait for the device: DATA released
            bpl @ready
            jsr wait_for_safe_raster

            lda jd_base
            sta CIA2_PRA            ; cycle 0   GO: release CLK
            lda jd_work+0           ;  3
            nop                     ;  5
            nop                     ;  7
            sta CIA2_PRA            ; 11  pair 1
            lda jd_work+1           ; 14
            nop                     ; 16
            nop                     ; 18
            nop                     ; 20
            sta CIA2_PRA            ; 24  pair 2
            lda jd_work+2           ; 27
            nop                     ; 29
            nop                     ; 31
            sta CIA2_PRA            ; 35  pair 3
            lda jd_work+3           ; 38
            nop                     ; 40
            nop                     ; 42
            nop                     ; 44
            sta CIA2_PRA            ; 48  pair 4
            lda jd_work+4           ; 51
            nop                     ; 53
            nop                     ; 55
            nop                     ; 57
            sta CIA2_PRA            ; 61  status
            lda jd_work+5           ; 64
            nop                     ; 66
            nop                     ; 68
            nop                     ; 70
            nop                     ; 72
            sta CIA2_PRA            ; 76  pull CLK again
            lda CIA2_PRA            ; 80  device must be pulling DATA by now
            asl                     ; C = DATA: 0 = acknowledged
            rts

clock_bit_mask: .byte $10, $40, $08, $04    ; b4, b6, b3, b2
data_bit_mask:  .byte $20, $80, $02, $01    ; b5, b7, b1, b0
