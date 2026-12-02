<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

An 8-bit CPU in the style of SAP-2, the second "Simple As Possible" computer from Malvino and Brown's *Digital Computer Electronics*. The CPU is on the chip. All 64 KB of memory is on the demo board, where the RP2040 plays the memory and steps the clock.

Compared with SAP-1 it adds a 16-bit address space, registers B and C, logic operations, rotates, conditional jumps on sign and zero, and subroutines with `CALL`/`RET`.

### Registers

- `A` (accumulator), `B` and `C`, all 8 bits
- 16-bit program counter
- `S` (sign) and `Z` (zero) flags

### Instruction set

Opcodes are the Intel 8080/8085 ones, as in SAP-2, so the register fields come straight from the opcode bits (B = `000`, C = `001`, A = `111`). `r`, `d` and `s` are any of A, B, C. Instructions marked ✓ set S and Z. Nothing else touches the flags.

| Instruction | Bytes | Operation | Flags |
|---|---|---|---|
| `MOV d,s` | 1 | d ← s | |
| `MVI r,n` | 2 | r ← n | |
| `INR r` / `DCR r` | 1 | r ← r ± 1 | ✓ |
| `ADD r` / `SUB r` | 1 | A ← A ± r | ✓ |
| `ANA r` / `ORA r` / `XRA r` | 1 | A ← A and/or/xor r | ✓ |
| `ADI n` / `SUI n` | 2 | A ← A ± n | ✓ |
| `ANI n` / `ORI n` / `XRI n` | 2 | A ← A and/or/xor n | ✓ |
| `CMA` | 1 | A ← not A | |
| `RAL` / `RAR` | 1 | rotate A left / right (bit 7 ↔ bit 0, no carry) | |
| `LDA addr` | 3 | A ← mem[addr] | |
| `STA addr` | 3 | mem[addr] ← A | |
| `JMP addr` | 3 | PC ← addr | |
| `JZ` / `JNZ` / `JM addr` | 3 | jump if Z / not Z / S (minus) | |
| `CALL addr` | 3 | mem[FFFEh] ← return low, mem[FFFFh] ← return high, PC ← addr | |
| `RET` | 1 | PC ← mem[FFFFh]:mem[FFFEh] | |
| `IN n` | 2 | A ← `ui_in` (the port number is ignored) | |
| `OUT n` | 2 | send A to port n (an I/O write on the bus) | |
| `NOP` | 1 | – | |
| `HLT` | 1 | stop until reset | |

As in SAP-2, `CALL` saves the return address at a fixed place, not on a stack, so subroutines can't call other subroutines. Any opcode not in the table acts as a `NOP`. `host/sap2asm.py` is an assembler for all of this.

### Memory bus

Each CPU step is one bus transaction of 3 clock cycles:

| Phase | `uo[7:0]` | `uio[7:0]` |
|---|---|---|
| 0 | address bits 15–8 | not driven |
| 1 | address bits 7–0 | not driven |
| 2 | status | data |

Status byte in phase 2:

| Bit | Name | Meaning |
|---|---|---|
| 0 | `RD` | the memory must drive `uio` with `mem[address]`; the chip latches it at the end of the phase |
| 1 | `WR` | the chip drives `uio`; the memory stores it at `address` |
| 2 | `IO` | with `WR`: an `OUT` to port `address[7:0]`, not a memory write |
| 3 | `FETCH` | this read is an opcode fetch |
| 4 | `HALT` | the CPU has executed `HLT` |
| 7–5 | sync | always `101`, so the host can check it is in step |

A step with none of `RD`, `WR` and `HALT` is an internal step with no memory access. The chip only drives `uio` in phase 2 of a write, and the memory only in phase 2 of a read, so the two never drive the bus at the same time. After reset the chip is in phase 0. The host follows the phases in lockstep from there.

Steps per instruction (×3 clock cycles): 2 for one-byte and immediate instructions, 3 for `OUT`, jumps and `RET`, 4 for `LDA`/`STA`, 5 for `CALL`.

## How to test

Use the RP2040 on the demo board as the memory and the clock. Copy `host/demo.py` and `host/sap2asm.py` to the board and run `demo.py`. It assembles two programs and runs them, printing every `OUT`:

1. Fibonacci: prints 0 1 1 2 3 5 … 233 and halts. Its loop counter lives at 8000h, to show the 16-bit addressing.
2. Multiply: reads the DIP switches with `IN` and prints the value × 3, using a `CALL`ed subroutine.

The host loop, for each step:

1. Read `uo` (address high), pulse the clock. Read `uo` (address low), pulse the clock.
2. Read `uo` (status). If `RD`: drive `uio` with `mem[address]`. If `WR`: read `uio`, store it or treat it as an `OUT`.
3. Pulse the clock, then stop driving `uio`.

## External hardware

None beyond the demo board. The RP2040 provides the memory, the clock and the output. The DIP switches are the input port.