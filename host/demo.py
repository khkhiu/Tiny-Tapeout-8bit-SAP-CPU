# MicroPython for the Tiny Tapeout demo board's RP2040: act as the SAP-2's
# 64 KB of memory, step its clock, and print whatever it OUTs.
# Copy this file and sap2asm.py to the board, then run demo.py.
#
# NOTE: the four functions under "board adapter" use the TT MicroPython SDK
# (ttboard). Check the names against the SDK version on your board when the
# chips arrive -- the bus protocol below is what the chip actually needs, and
# it is the same protocol test/test.py checks in simulation.

from ttboard.demoboard import DemoBoard
from sap2asm import assemble

tt = DemoBoard.get()
tt.shuttle.tt_um_khkhiu_sap_cpu.enable()
tt.clock_project_stop() # step the clock by hand


# board adapter
def read_uo():           return int(tt.uo_out.value)
def read_bus():          return int(tt.uio_out.value)
def drive_bus(value):    tt.uio_oe_pico.value = 0xFF; tt.uio_in.value = value
def release_bus():       tt.uio_oe_pico.value = 0x00


# bus protocol 
# Every CPU step is 3 clocks:
# phase 0: uo = address high byte
# phase 1: uo = address low byte
# phase 2: uo = status; read -> we drive uio, 
#                       write -> the chip drives uio
RD, WR, IO, FETCH, HALT = 0x01, 0x02, 0x04, 0x08, 0x10
# top 3 bits of every status byte
SYNC = 0b101                     


def reset():
    release_bus()
    tt.reset_project(True)
    for _ in range(3):
        tt.clock_project_once()
    tt.reset_project(False) # chip is now in phase 0


def run(mem, max_steps=200000, on_out=None):
    """Run until HLT (or max_steps bus transactions). mem is a 64 KB bytearray."""
    if on_out is None:
        on_out = lambda port, value: print("OUT", port, ":", value)
    reset()
    for _ in range(max_steps):
        hi = read_uo(); tt.clock_project_once()
        lo = read_uo(); tt.clock_project_once()
        st = read_uo()
        if st >> 5 != SYNC:
            raise RuntimeError("lost bus sync (status %02X); reset and retry" % st)
        if st & HALT:
            return True
        addr = (hi << 8) | lo
        if st & RD:
            drive_bus(mem[addr])
        elif st & WR:
            data = read_bus()
            if st & IO:
                on_out(addr & 0xFF, data)
            else:
                mem[addr] = data
        tt.clock_project_once() # chip latches the data on this edge
        release_bus()
    return False


def load(source):
    mem = bytearray(0x10000) # all 64 KB fits in the RP2040's RAM
    for addr, byte in assemble(source).items():
        mem[addr] = byte
    return mem


# programs 
FIBONACCI = """
        MVI A, 14
        STA count
        MVI A, 0
        MVI B, 1
loop:   OUT 3    ; print a
        ADD B    ; a + b
        MOV C, A
        MOV A, B ; a <- b
        MOV B, C ; b <- a + b
        STA tmp
        LDA count
        DCR A
        JZ done
        STA count
        LDA tmp
        JMP loop
done:   HLT
        ORG 8000h
count:  DB 0
tmp:    DB 0
"""

MULTIPLY = """
        IN 1     ; first factor from the DIP switches
        MOV B, A
        MVI C, 3 ; times 3
        CALL mul
        OUT 3
        HLT
mul:    XRA A    ; A = 0
        ORA C    ; sets Z if C = 0
        JZ mdone
        XRA A
mloop:  ADD B
        DCR C
        JNZ mloop
mdone:  RET
"""

print("Fibonacci:")
run(load(FIBONACCI))
print("DIP switches x 3:")
run(load(MULTIPLY))