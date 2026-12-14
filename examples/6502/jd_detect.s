; jd_detect.s - "Does device N speak JiffyDOS?" for ANY C64 KERNAL, ca65 syntax.
;
; Companion to docs/jiffydos-protocol.md §5 and §10.4. Original code.
; Logic and cycle counts checked in a 6502 simulator (tools/sim6502_test.py)
; against a modelled device. NOT YET TESTED ON A REAL C64.
;
; What it does, all under one ATN:
;   1. LISTEN <device>, sent bit by bit with the standard serial protocol,
;      except that after bit 6 it holds CLK and watches DATA for ~400 us.
;      A JiffyDOS device pulls DATA during that pause: that is the answer.
;   2. UNLISTEN, so the device is left exactly as it was.
; Nothing is read from or written to the device's files or channels.
;
; Call:   A = device number (4..30). Interrupts may be on; the routine
;         disables them while it runs and restores the I flag afterwards.
; Return: C = 1  device answered the JiffyDOS handshake
;         C = 0  it did not (a standard device, or nobody there)
;         A = $00 device present, $80 no device answered ATN (like ST)

            .include "jd_host.inc"
            .export jd_detect
            .importzp jd_base, jd_value, jd_temp, jd_work

jd_answered = jd_work+0         ; bit 7 set when the device answered

            .code

jd_detect:
            php
            sei
            ora #$20                ; LISTEN + device number
            sta jd_value
            lda #0
            sta jd_answered
            lda CIA2_PRA
            and #%00000111
            sta jd_base

            ; ATN and CLK pulled, DATA released; every device on the bus must
            ; answer ATN by pulling DATA within 1 ms.
            ora #(ATN_OUT | CLK_OUT)
            sta CIA2_PRA
            jsr delay_1ms
            bit CIA2_PRA
            bmi @nobody             ; DATA still high: no device at all

            lda jd_value
            jsr send_command_byte   ; LISTEN, with the JiffyDOS pause
            bcs @nobody             ; not acknowledged
            lda #$3F
            jsr send_command_byte   ; UNLISTEN (the pause is harmless here)

            ; Release ATN (keep CLK pulled briefly), then release everything.
            lda jd_base
            ora #CLK_OUT
            sta CIA2_PRA
            jsr delay_20us
            lda jd_base
            sta CIA2_PRA
            plp
            lda jd_answered
            asl                     ; C = answered
            lda #$00
            rts

@nobody:    lda jd_base
            sta CIA2_PRA            ; release ATN, CLK, DATA
            plp
            clc
            lda #$80
            rts

; ---------------------------------------------------------------------------
; send_command_byte: A = byte, sent under ATN with the standard protocol,
; LSB first, plus the JiffyDOS pause before bit 7. Entry and exit: ATN and
; CLK pulled by us. Returns C = 0 when the listeners acknowledged the byte.
; ---------------------------------------------------------------------------
send_command_byte:
            sta jd_temp

            ; Ready to send: release CLK, then wait until every device has
            ; released DATA ("ready for data").
            lda jd_base
            ora #ATN_OUT
            sta CIA2_PRA
@listeners: bit CIA2_PRA
            bpl @listeners

            ldx #0                  ; X = number of bits sent so far
@next_bit:
            ; CLK pulled; put the bit on DATA (pull = 0, release = 1).
            lda jd_base
            ora #(ATN_OUT | CLK_OUT)
            lsr jd_temp             ; C = next bit
            bcs @one
            ora #DATA_OUT
@one:       sta CIA2_PRA
            jsr delay_20us          ; setup time
            and #<~CLK_OUT          ; release CLK: "bit is valid"
            sta CIA2_PRA
            jsr delay_40us          ; valid time
            lda jd_base             ; end of bit: CLK pulled, DATA released
            ora #(ATN_OUT | CLK_OUT)
            sta CIA2_PRA
            inx
            cpx #7
            bne @no_pause
            jsr jiffydos_pause      ; bits 0-6 are out: hold back bit 7
@no_pause:  cpx #8
            bne @next_bit

            ; Byte done: the listeners acknowledge by pulling DATA within 1 ms.
            ldy #91                 ; 91 x 11 cycles = ~1 ms
@ack:       bit CIA2_PRA
            bpl @acked
            dey
            bne @ack
            sec
            rts
@acked:     clc
            rts

; ---------------------------------------------------------------------------
; jiffydos_pause: CLK is pulled and DATA released. Watch DATA for ~400 us
; (36 x 11 cycles). A JiffyDOS device that recognises its own TALK/LISTEN
; pulls DATA after ~200 us and holds it ~100 us; wait for it to let go.
; ---------------------------------------------------------------------------
jiffydos_pause:
            ldy #36
@watch:     bit CIA2_PRA            ; 4
            bpl @answer             ; 2
            dey                     ; 2
            bne @watch              ; 3
            rts                     ; no answer
@answer:    lda #$80
            sta jd_answered
            ldy #0                  ; wait for the release (up to ~2.8 ms)
@release:   bit CIA2_PRA
            bmi @released
            dey
            bne @release
@released:  rts

; ---------------------------------------------------------------------------
; Delays (cycle counts include JSR and RTS). Exact values do not matter
; here; only the minimums of the standard protocol do.
; ---------------------------------------------------------------------------
delay_20us:                         ; 6 + 2 + 3*5-1 + 6 = ~28 cycles
            ldy #3
@loop:      dey
            bne @loop
            rts
delay_40us:                         ; 6 + 2 + 7*5-1 + 6 = ~48 cycles
            ldy #7
@loop:      dey
            bne @loop
            rts
delay_1ms:                          ; ~1030 cycles
            ldy #205
@loop:      dey
            bne @loop
            rts
