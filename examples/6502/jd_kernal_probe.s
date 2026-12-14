; jd_kernal_probe.s - "Does device N speak JiffyDOS?" on a C64 that HAS a
; JiffyDOS KERNAL. ca65 syntax. Original code.
;
; The JiffyDOS KERNAL performs the handshake itself on every TALK and LISTEN
; and records the result in zero page $A3, bit 6 (documented by Jochen Adler,
; "C64 JIFFYDOS Memorymap", 1999). $A3 is cleared at the start of every
; TALK/LISTEN, so read it straight after LISTEN and before UNLISTEN.
;
; WARNING: on a stock KERNAL, $A3 is a scratch byte of the serial routines
; and its bit 6 means nothing. Use jd_detect.s when you cannot be sure which
; KERNAL is installed.
;
; Call:   A = device number (4..30)
; Return: C = 1 device speaks JiffyDOS, C = 0 it does not
;         A = KERNAL status (ST) after LISTEN ($80 = device not present)

LISTEN  = $FFB1
UNLSN   = $FFAE
READST  = $FFB7
JD_FLAGS = $A3

            .export jd_kernal_probe
            .code

jd_kernal_probe:
            jsr LISTEN
            lda JD_FLAGS
            pha                     ; UNLISTEN will clear $A3: keep a copy
            jsr UNLSN
            pla
            and #%01000000          ; bit 6 = JiffyDOS bus routines active
            cmp #%01000000          ; C = 1 if set
            php
            jsr READST
            plp
            rts
