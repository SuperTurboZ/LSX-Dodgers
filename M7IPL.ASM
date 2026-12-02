; IPL loader for LSX-Dodgers MZ-700/1500.
; The IPL sector is 256 bytes and loads the FAT12 MZT from LBA 10.
S27BUF          EQU 0
                INCLUDE "M7DEF.ASM"

LOAD_TOP        EQU OFFSET
EXEC_TOP        EQU RUN
FILE_TOP        EQU 1*256+2       ; cylinder 0, side 1, sector 2 (LBA 10)
SECS_PER_TRK    EQU 9

FDC_CMD         EQU 0D8H
FDC_STS         EQU 0D8H
FDC_TRK         EQU 0D9H
FDC_SEC         EQU 0DAH
FDC_DAT         EQU 0DBH
FDD_DSEL        EQU 0DCH
FDD_SIDE        EQU 0DDH

MZ_MODEL        EQU 3             ; MZ-700/1500

                ORG 01200H
IPLPRO:
                DB MZ_MODEL
                DB "IPLPRO"
                DB "LD-MZ7    "
                DB 00DH
                DW 01200H
                DW 00100H
                DW IPLPRO
                DW ENTRY
                DW 00000H
                DW 00000H
                DW 00000H

ENTRY:
                LD HL,OFFSET
                LD DE,FILE_TOP
                LD A,0x2800/0x200   ; 20 logical sectors (10 KiB)
                CALL FDD_READ_SECTORS
                JP NC,EXEC_TOP

LOAD_ERROR:
                LD DE,MSG_LOADERR
                RST 18H
                JR $

MSG_LOADERR:
                DB " ERROR!",13

; D=start physical track, E=sector, HL=destination, A=sector count.
FDD_READ_SECTORS:
                EX AF,AF'
                LD A,084H
                OUT (FDD_DSEL),A
                CALL FDD_WAIT_READY
                RET C
FDD_NEXT_TRACK:
                LD A,D
                OUT (FDD_SIDE),A
                SRL A
                CPL
                OUT (FDC_DAT),A
                CALL FDD_SEEK
                RET C
FDD_NEXT_SECTOR:
                LD A,E
                CPL
                OUT (FDC_SEC),A
                LD A,080H
                CALL FDC_READ_SUB
                IN A,(FDC_STS)
                CPL
                AND 09EH
                SCF
                RET NZ
                EX AF,AF'
                OR A
                DEC A
                RET Z
                EX AF,AF'
                INC E
                LD A,E
                CP SECS_PER_TRK+1
                JR C,FDD_NEXT_SECTOR
                LD E,1
                INC D
                JR FDD_NEXT_TRACK

FDC_CMD_OUT:
                CPL
                OUT (FDC_CMD),A
                LD B,0
FDC_CMD_BSY_W:
                IN A,(FDC_STS)
                CPL
                RRCA
                RET C
                DJNZ FDC_CMD_BSY_W
                RET

FDD_SEEK:
                LD A,01FH
                CALL FDC_CMD_OUT

FDD_WAIT_READY:
                PUSH HL
                LD B,3
                LD HL,0
FDD_WAIT_READY_L:
                IN A,(FDC_STS)
                CPL
                AND 081H
                JR Z,FDD_WAIT_RET
                DEC HL
                LD A,H
                OR L
                JR NZ,FDD_WAIT_READY_L
                DJNZ FDD_WAIT_READY_L
                SCF
FDD_WAIT_RET:
                POP HL
                RET

FDC_READ_SUB:
                CALL FDC_CMD_OUT
FDC_NDRQ:
                IN A,(FDC_STS)
                CPL
                RRCA
                RET C
                RRCA
                JR C,FDC_NDRQ
                IN A,(FDC_DAT)
                CPL
                LD (HL),A
                INC HL
                JP FDC_NDRQ

                ; AILZ80ASM emits the ORG-relative binary.  Pad to one
                ; complete 256-byte IPL record (01200h..012ffh).
                DS 1300H-$
