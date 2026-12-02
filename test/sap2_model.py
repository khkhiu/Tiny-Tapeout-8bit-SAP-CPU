# Reference model of the SAP-2 CPU, written independently of the Verilog.
# It records every bus transaction the chip should make, step by step, so the
# tests can compare the chip against it transaction for transaction.
#
# Trace entries: (kind, address, data)
#   F  opcode fetch       R  memory read      W  memory write
#   O  OUT to a port      I  idle step        H  halted
# Idle and halted steps carry no address or data.

REG_A, REG_B, REG_C = 7, 0, 1
VALID_REGS = (REG_A, REG_B, REG_C)
ALU_OPS = (0, 2, 4, 5, 6) # ADD SUB ANA XRA ORA


class SAP2:
    def __init__(self, memory, ui=0):
        self.mem = bytearray(memory)
        assert len(self.mem) == 0x10000
        self.ui = ui
        self.a = self.b = self.c = 0
        self.pc = 0
        self.s = self.z = False
        self.halted = False
        self.trace = []
        self.outputs = []  # (port, value)

    # bus helpers 
    def _read(self, addr, kind="R"):
        v = self.mem[addr]
        self.trace.append((kind, addr, v))
        return v

    def _write(self, addr, v):
        self.mem[addr] = v
        self.trace.append(("W", addr, v))

    def _out(self, port, v):
        self.outputs.append((port, v))
        self.trace.append(("O", port, v))

    def _idle(self):
        self.trace.append(("I", None, None))

    def _next_pc_byte(self):
        v = self._read(self.pc)
        self.pc = (self.pc + 1) & 0xFFFF
        return v

    # registers 
    def get(self, r):
        return {REG_A: self.a, REG_B: self.b, REG_C: self.c}[r]

    def put(self, r, v):
        v &= 0xFF
        if r == REG_A:
            self.a = v
        elif r == REG_B:
            self.b = v
        else:
            self.c = v

    def _alu(self, fn, x, y):
        r = {0: x + y, 2: x - y, 4: x & y, 5: x ^ y, 6: x | y}[fn] & 0xFF
        self.s, self.z = bool(r & 0x80), r == 0
        return r

    # one instruction 
    def step(self):
        if self.halted:
            self.trace.append(("H", None, None))
            return
        op = self._read(self.pc, "F")
        self.pc = (self.pc + 1) & 0xFFFF
        grp, d, s = op >> 6, (op >> 3) & 7, op & 7

        # MOV
        if grp == 1 and d in VALID_REGS and s in VALID_REGS:
            self._idle(); self.put(d, self.get(s))
        # MVI
        elif grp == 0 and s == 6 and d in VALID_REGS:                
            self.put(d, self._next_pc_byte())
        # INR
        elif grp == 0 and s == 4 and d in VALID_REGS:                
            self._idle(); self.put(d, self._alu(0, self.get(d), 1))
        # DCR
        elif grp == 0 and s == 5 and d in VALID_REGS:                
            self._idle(); self.put(d, self._alu(2, self.get(d), 1))
        # ALU reg
        elif grp == 2 and d in ALU_OPS and s in VALID_REGS:          
            self._idle(); self.a = self._alu(d, self.a, self.get(s))
        # ALU imm
        elif grp == 3 and s == 6 and d in ALU_OPS:                   
            self.a = self._alu(d, self.a, self._next_pc_byte())
        # HLT
        elif op == 0x76:                                             
            self._idle(); self.halted = True
        # CMA
        elif op == 0x2F:                                             
            self._idle(); self.a ^= 0xFF
        # RAL
        elif op == 0x17:                                             
            self._idle(); self.a = ((self.a << 1) | (self.a >> 7)) & 0xFF
        # RAR
        elif op == 0x1F:                                             
            self._idle(); self.a = ((self.a >> 1) | (self.a << 7)) & 0xFF
        # IN
        elif op == 0xDB:                                             
            self._next_pc_byte(); self.a = self.ui
        # OUT
        elif op == 0xD3:                                             
            port = self._next_pc_byte(); self._out(port, self.a)
        # RET
        elif op == 0xC9:                                             
            lo = self._read(0xFFFE); hi = self._read(0xFFFF)
            self.pc = (hi << 8) | lo
        # 3-byte
        elif op in (0x3A, 0x32, 0xC3, 0xCA, 0xC2, 0xFA, 0xCD):       
            lo = self._next_pc_byte()
            hi = self._read(self.pc)
            target = (hi << 8) | lo
            taken = (op == 0xC3 or (op == 0xCA and self.z) or
                     (op == 0xC2 and not self.z) or (op == 0xFA and self.s))
            self.pc = target if taken else (self.pc + 1) & 0xFFFF
            if op == 0x3A:
                self.a = self._read(target)
            elif op == 0x32:
                self._write(target, self.a)
            elif op == 0xCD:
                self._write(0xFFFE, self.pc & 0xFF)
                self._write(0xFFFF, self.pc >> 8)
                self.pc = target
        # NOP / unused
        else:                                                        
            self._idle()

    def run_transactions(self, n):
        while len(self.trace) < n:
            self.step()
        return self.trace[:n]