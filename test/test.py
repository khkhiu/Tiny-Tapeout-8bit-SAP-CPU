# SPDX-License-Identifier: Apache-2.0
# Tests for the SAP-2 CPU.
#
# The testbench plays the RP2040 exactly as host/demo.py does: it steps the
# clock by hand, follows the 3-phase bus in lockstep from reset, serves reads
# and captures writes. Only pins are touched, so the same tests run at gate
# level. Every run is also checked transaction-by-transaction against an
# independent Python model of the ISA (sap2_model.py).

import os
import random
import sys

import cocotb
from cocotb.triggers import Timer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "host"))

from sap2_model import SAP2          # noqa: E402
from sap2asm import assemble, to_image  # noqa: E402

RD, WR, IO, FETCH, HALT = 0x01, 0x02, 0x04, 0x08, 0x10
SYNC = 0b101


async def tick(dut):
    dut.clk.value = 1
    await Timer(10, unit="ns")
    dut.clk.value = 0
    await Timer(10, unit="ns")


class Host:
    """What the RP2040 does."""

    def __init__(self, dut, memory, ui=0):
        self.dut = dut
        self.mem = bytearray(memory)
        self.ui = ui
        self.trace = []
        self.outputs = []

    def uo(self):
        return int(self.dut.uo_out.value)

    def oe(self):
        return int(self.dut.uio_oe.value)

    async def reset(self):
        dut = self.dut
        dut.ena.value = 1
        dut.ui_in.value = self.ui
        dut.uio_in.value = 0
        dut.clk.value = 0
        dut.rst_n.value = 0
        for _ in range(3):
            await tick(dut)
        dut.rst_n.value = 1  # chip is now in phase 0 of its first transaction
        await Timer(5, unit="ns")

    async def transaction(self):
        dut = self.dut
        hi = self.uo()
        assert self.oe() == 0, "chip drove uio during address phase"
        await tick(dut)
        lo = self.uo()
        assert self.oe() == 0, "chip drove uio during address phase"
        await tick(dut)

        st = self.uo()
        assert st >> 5 == SYNC, f"lost sync: status byte {st:#04x}"
        addr = (hi << 8) | lo
        assert not (st & RD and st & WR), "read and write at once"
        if st & WR:
            assert self.oe() == 0xFF, "write without driving uio"
            data = int(dut.uio_out.value)
            if st & IO:
                self.outputs.append((addr & 0xFF, data))
                entry = ("O", addr & 0xFF, data)
            else:
                self.mem[addr] = data
                entry = ("W", addr, data)
        else:
            assert self.oe() == 0, "chip drove uio while not writing"
            if st & RD:
                data = self.mem[addr]
                dut.uio_in.value = data      # the RP2040 drives the bus
                await Timer(5, unit="ns")    # let it settle before the clock edge
                entry = ("F" if st & FETCH else "R", addr, data)
            elif st & HALT:
                entry = ("H", None, None)
            else:
                entry = ("I", None, None)
        await tick(dut)                      # chip latches data on this edge
        self.trace.append(entry)
        return entry

    async def run(self, n):
        for _ in range(n):
            await self.transaction()

    async def run_until_halt(self, limit=5000):
        for _ in range(limit):
            if (await self.transaction())[0] == "H":
                return
        raise AssertionError("CPU did not halt")


async def start(dut, source, ui=0):
    image = to_image(assemble(source))
    host = Host(dut, image, ui)
    await host.reset()
    return host, SAP2(image, ui)


def check_against_model(host, model):
    expected = model.run_transactions(len(host.trace))
    for i, (got, want) in enumerate(zip(host.trace, expected)):
        assert got == want, f"transaction {i}: chip {got}, model {want}"
    assert host.mem == model.mem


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

        ORG 8000h ; variables up in high memory
count:  DB 0
tmp:    DB 0
"""


@cocotb.test()
async def test_fibonacci(dut):
    """Loops with counters in high memory (16-bit addressing)."""
    host, model = await start(dut, FIBONACCI)
    await host.run_until_halt()
    fib = [0, 1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233]
    assert host.outputs == [(3, v) for v in fib]
    assert host.mem[0x8000] == 1
    check_against_model(host, model)


@cocotb.test()
async def test_call_ret_multiply(dut):
    """CALL saves the return address at FFFE/FFFF; RET comes back."""
    host, model = await start(dut, """
        MVI B, 7
        MVI C, 6
        CALL mul
after:  OUT 3
        STA 1234h
        HLT
mul:    XRA A           ; A = 0
mloop:  ADD B
        DCR C
        JNZ mloop
        RET
""")
    await host.run_until_halt()
    assert host.outputs == [(3, 42)]
    assert host.mem[0x1234] == 42
    ret = assemble("MVI B,7\nMVI C,6\nCALL 0")  # 7 bytes, so 'after' = 7
    assert len(ret) == 7
    assert host.mem[0xFFFE] == 7 and host.mem[0xFFFF] == 0
    check_against_model(host, model)


@cocotb.test()
async def test_flags_and_jumps(dut):
    """S and Z flags drive JM, JZ and JNZ; MOV and MVI leave flags alone."""
    host, model = await start(dut, """
        MVI A, 7Fh
        INR A     ; 80h: S = 1, Z = 0
        JM neg
        OUT 0EEh  ; must be skipped
neg:    OUT 1
        MVI B, 1
        SUB B     ; 7Fh: S = 0
        JM bad
        OUT 2
        ANI 0     ; 0: Z = 1
        MVI A, 5  ; MVI does not touch flags
        JNZ bad
        JZ zero
bad:    OUT 0EEh
        HLT
zero:   OUT 3
        ORI 0     ; 5: Z = 0
        JZ bad
        MVI C, 1
        DCR C     ; Z = 1 via DCR on C
        JNZ bad
        OUT 4
        HLT
""")
    await host.run_until_halt()
    assert host.outputs == [(1, 0x80), (2, 0x7F), (3, 5), (4, 5)]
    check_against_model(host, model)


@cocotb.test()
async def test_alu_and_moves(dut):
    """Every ALU operation and register move, results printed."""
    host, model = await start(dut, """
        MVI A, 0C5h
        MVI B, 3Ch
        MVI C, 0Fh
        ANA B
        OUT 1     ; C5 & 3C = 04
        ORA C
        OUT 2     ; 04 | 0F = 0F
        XRA B
        OUT 3     ; 0F ^ 3C = 33
        ADD C
        OUT 4     ; 33 + 0F = 42
        SUB B
        OUT 5     ; 42 - 3C = 06
        ADI 0FFh
        OUT 6     ; 06 + FF = 05
        SUI 6
        OUT 7     ; 05 - 06 = FF
        XRI 0F0h
        OUT 8     ; 0F
        ORI 80h
        OUT 9     ; 8F
        MOV B, A
        MOV A, C
        OUT 10    ; 0F
        MOV C, B
        MOV A, C
        OUT 11    ; 8F
        MVI A, 81h
        RAL
        OUT 12    ; 03
        RAR
        RAR
        OUT 13    ; C0
        CMA
        OUT 14    ; 3F
        INR B
        MOV A, B
        OUT 15    ; 90
        HLT
""")
    await host.run_until_halt()
    expected = [0x04, 0x0F, 0x33, 0x42, 0x06, 0x05, 0xFF, 0x0F, 0x8F,
                0x0F, 0x8F, 0x03, 0xC0, 0x3F, 0x90]
    assert host.outputs == [(i + 1, v) for i, v in enumerate(expected)]
    check_against_model(host, model)


@cocotb.test()
async def test_in_port(dut):
    """IN reads the switches on ui_in."""
    host, model = await start(dut, "IN 1\nOUT 4\nINR A\nOUT 4\nHLT", ui=0x5A)
    await host.run_until_halt()
    assert host.outputs == [(4, 0x5A), (4, 0x5B)]
    check_against_model(host, model)


@cocotb.test()
async def test_steps_per_instruction(dut):
    """Bus transactions per instruction, as documented."""
    host, model = await start(dut, """
        NOP
        MOV A, B
        MVI A, 1
        LDA 9000h
        STA 9000h
        JMP next
next:   JZ next2
next2:  CALL sub
        OUT 2
        HLT
sub:    RET
""")
    await host.run_until_halt()
    kinds = "".join(k for k, _, _ in host.trace)
    # Each instruction starts with F; split the trace into instructions.
    groups = ["F" + g for g in kinds.split("F")[1:]]
    assert groups == ["FI", "FI", "FR", "FRRR", "FRRW", "FRR", "FRR",
                      "FRRWW", "FRR", "FRO", "FIH"], groups
    check_against_model(host, model)


@cocotb.test()
async def test_halt_holds(dut):
    """After HLT nothing moves; the status shows halted; sync stays."""
    host, model = await start(dut, "MVI A, 9\nHLT\nOUT 1")
    await host.run_until_halt()
    await host.run(30)
    assert all(k == "H" for k, _, _ in host.trace[-30:])
    assert host.outputs == []
    check_against_model(host, model)


@cocotb.test()
async def test_reset_restarts(dut):
    """Reset in the middle of a program starts again from address 0."""
    src = "loop: INR A\nOUT 1\nJMP loop"
    host, _ = await start(dut, src)
    await host.run(40)
    await host.reset()
    host.outputs.clear()
    await host.run(24)                 # 8 transactions per loop
    assert host.outputs[:3] == [(1, 1), (1, 2), (1, 3)]


def random_program(rng):
    """64 KB of random but valid instructions, with rare HLTs."""
    regs, alu = "ABC", ["ADD", "SUB", "ANA", "XRA", "ORA"]
    imm = ["ADI", "SUI", "ANI", "XRI", "ORI"]
    addr16 = ["LDA", "STA", "JMP", "JZ", "JNZ", "JM", "CALL"]
    implied = ["NOP", "CMA", "RAL", "RAR", "RET"]
    lines, size = [], 0
    while size < 0x10000 - 3:
        k = rng.random()
        if k < 0.20:
            lines.append(f"MOV {rng.choice(regs)}, {rng.choice(regs)}"); size += 1
        elif k < 0.30:
            lines.append(f"MVI {rng.choice(regs)}, {rng.randrange(256)}"); size += 2
        elif k < 0.40:
            lines.append(f"{rng.choice(['INR', 'DCR'])} {rng.choice(regs)}"); size += 1
        elif k < 0.55:
            lines.append(f"{rng.choice(alu)} {rng.choice(regs)}"); size += 1
        elif k < 0.65:
            lines.append(f"{rng.choice(imm)} {rng.randrange(256)}"); size += 2
        elif k < 0.80:
            # keep most jumps local so the program wanders less
            target = rng.randrange(0x10000) if rng.random() < 0.3 else \
                max(0, min(0xFFFF, size + rng.randrange(-64, 64)))
            lines.append(f"{rng.choice(addr16)} {target}"); size += 3
        elif k < 0.87:
            lines.append(f"{rng.choice(['IN', 'OUT'])} {rng.randrange(256)}"); size += 2
        elif k < 0.9995:
            lines.append(rng.choice(implied)); size += 1
        else:
            lines.append("HLT"); size += 1
    image = to_image(assemble("\n".join(lines)))
    for addr in range(size, 0x10000):
        image[addr] = rng.randrange(256)   # tail: raw random bytes, incl. unused opcodes
    return image


@cocotb.test()
async def test_random_programs_match_model(dut):
    """Random valid programs: the chip and the model agree on every transaction."""
    for seed in range(10):
        rng = random.Random(seed)
        image = random_program(rng)
        ui = rng.randrange(256)
        host = Host(dut, image, ui)
        await host.reset()
        await host.run(3000)
        check_against_model(host, SAP2(image, ui))
        dut._log.info(f"seed {seed}: {len(host.trace)} transactions match")


@cocotb.test()
async def test_unused_opcodes_are_nops(dut):
    """Opcodes outside the instruction set take two steps and change nothing."""
    unused = [op for op in range(256)
              if op not in assemble_all_opcodes()]
    image = bytearray(0x10000)
    image[:len(unused)] = bytes(unused)
    image[len(unused)] = 0x76  # HLT
    host = Host(dut, image)
    await host.reset()
    await host.run_until_halt(limit=3 * len(unused) + 10)
    assert host.outputs == []
    check_against_model(host, SAP2(image))


def assemble_all_opcodes():
    """Every opcode the assembler can produce (the real instruction set)."""
    regs = "ABC"
    src = ["NOP", "HLT", "CMA", "RAL", "RAR", "RET", "IN 0", "OUT 0"]
    src += [f"MOV {d},{s}" for d in regs for s in regs]
    src += [f"{m} {r}" for m in ("INR", "DCR", "ADD", "SUB", "ANA", "XRA", "ORA") for r in regs]
    src += [f"MVI {r},0" for r in regs]
    src += [f"{m} 0" for m in ("ADI", "SUI", "ANI", "XRI", "ORI",
                               "LDA", "STA", "JMP", "JZ", "JNZ", "JM", "CALL")]
    ops = set()
    for line in src:
        ops.add(assemble(line)[0])
    return ops