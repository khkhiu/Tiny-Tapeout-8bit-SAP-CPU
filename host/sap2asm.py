# Tiny two-pass assembler for the SAP-2 Tiny Tapeout CPU.
# Plain Python with no imports, so it runs on a PC and on the RP2040 (MicroPython).
#
# Syntax (mnemonics are case-insensitive, labels are case-sensitive):
#
#   ; comment
#   PORT    EQU 3            ; constant
#           ORG 0x0000       ; set the assembly address
#   start:  MVI A, 10
#   loop:   DCR A
#           JNZ loop
#           OUT PORT
#           HLT
#   table:  DB 1, 2, 0FFh, 'x'
#   ptr:    DW table + 1     ; 16-bit, little-endian
#
# Numbers: 42, 0x2A, 2Ah, 0b101010, 'c'.  Expressions: a + b - c.

REG = {"A": 7, "B": 0, "C": 1}
ALU_REG = {"ADD": 0, "SUB": 2, "ANA": 4, "XRA": 5, "ORA": 6}
ALU_IMM = {"ADI": 0, "SUI": 2, "ANI": 4, "XRI": 5, "ORI": 6}
IMPLIED = {"NOP": 0x00, "HLT": 0x76, "CMA": 0x2F, "RAL": 0x17, "RAR": 0x1F, "RET": 0xC9}
ADDR16 = {"LDA": 0x3A, "STA": 0x32, "JMP": 0xC3, "JZ": 0xCA, "JNZ": 0xC2, "JM": 0xFA,
          "CALL": 0xCD}
PORT = {"IN": 0xDB, "OUT": 0xD3}


class AsmError(Exception):
    pass


def _atom(tok, symbols):
    t = tok.strip()
    if not t:
        raise AsmError("missing value")
    if len(t) == 3 and t[0] == "'" and t[2] == "'":
        return ord(t[1])
    u = t.upper()
    if u.startswith("0X"):
        return int(t[2:], 16)
    if u.startswith("0B"):
        return int(t[2:], 2)
    if u.endswith("H") and t[0].isdigit():
        return int(t[:-1], 16)
    if t.isdigit():
        return int(t)
    if t in symbols:
        return symbols[t]
    raise AsmError("unknown symbol '%s'" % t)


def _value(expr, symbols):
    total, sign, tok = 0, 1, ""
    for ch in expr + "+":
        if ch in "+-" and tok.strip():
            total += sign * _atom(tok, symbols)
            sign, tok = (1 if ch == "+" else -1), ""
        elif ch in "+-":
            sign = -sign if ch == "-" else sign
        else:
            tok += ch
    return total


def _reg(tok):
    r = tok.strip().upper()
    if r not in REG:
        raise AsmError("expected register A, B or C, got '%s'" % tok.strip())
    return REG[r]


def _split(line):
    """Return (label, mnemonic, [operands]) for one source line."""
    in_char = False
    # strip comment, but not inside 'c'
    for i, ch in enumerate(line):          
        if ch == "'":
            in_char = not in_char
        elif ch == ";" and not in_char:
            line = line[:i]
            break
    line = line.strip()
    label = None
    if ":" in line and not line.startswith("'"):
        label, line = line.split(":", 1)
        label, line = label.strip(), line.strip()
    if not line:
        return label, None, []
    parts = line.split(None, 1)
    mnem = parts[0].upper()
    ops = [o.strip() for o in parts[1].split(",")] if len(parts) > 1 else []
    # "NAME EQU value"
    if len(parts) > 1 and parts[1].split(None, 1)[0].upper() == "EQU":
        return parts[0], "EQU", [parts[1].split(None, 1)[1]]
    return label, mnem, ops


def _size(mnem, ops):
    if mnem in IMPLIED or mnem in ALU_REG or mnem in ("MOV", "INR", "DCR"):
        return 1
    if mnem in ALU_IMM or mnem in PORT or mnem == "MVI":
        return 2
    if mnem in ADDR16:
        return 3
    if mnem == "DB":
        return len(ops)
    if mnem == "DW":
        return 2 * len(ops)
    raise AsmError("unknown instruction '%s'" % mnem)


def _encode(mnem, ops, symbols):
    def need(n):
        if len(ops) != n:
            raise AsmError("%s takes %d operand(s)" % (mnem, n))

    def byte(expr):
        v = _value(expr, symbols)
        if not -128 <= v <= 255:
            raise AsmError("value %d does not fit in a byte" % v)
        return v & 0xFF

    def word(expr):
        return _value(expr, symbols) & 0xFFFF

    if mnem in IMPLIED:
        need(0); return [IMPLIED[mnem]]
    if mnem == "MOV":
        need(2); return [0x40 | (_reg(ops[0]) << 3) | _reg(ops[1])]
    if mnem == "MVI":
        need(2); return [0x06 | (_reg(ops[0]) << 3), byte(ops[1])]
    if mnem == "INR":
        need(1); return [0x04 | (_reg(ops[0]) << 3)]
    if mnem == "DCR":
        need(1); return [0x05 | (_reg(ops[0]) << 3)]
    if mnem in ALU_REG:
        need(1); return [0x80 | (ALU_REG[mnem] << 3) | _reg(ops[0])]
    if mnem in ALU_IMM:
        need(1); return [0xC6 | (ALU_IMM[mnem] << 3), byte(ops[0])]
    if mnem in PORT:
        need(1); return [PORT[mnem], byte(ops[0])]
    if mnem in ADDR16:
        need(1); w = word(ops[0]); return [ADDR16[mnem], w & 0xFF, w >> 8]
    if mnem == "DB":
        return [byte(o) for o in ops]
    if mnem == "DW":
        out = []
        for o in ops:
            w = word(o); out += [w & 0xFF, w >> 8]
        return out
    raise AsmError("unknown instruction '%s'" % mnem)


def assemble(source):
    """Assemble source text. Returns {address: byte}."""
    lines = source.split("\n")
    symbols = {}

    # Pass 1: addresses of labels and EQU constants.
    pc = 0
    for n, line in enumerate(lines, 1):
        try:
            label, mnem, ops = _split(line)
            if mnem == "EQU":
                symbols[label] = _value(ops[0], symbols)
                continue
            if label:
                if label in symbols:
                    raise AsmError("label '%s' defined twice" % label)
                symbols[label] = pc
            if mnem == "ORG":
                pc = _value(ops[0], symbols)
            elif mnem:
                pc += _size(mnem, ops)
        except AsmError as e:
            raise AsmError("line %d: %s" % (n, e))

    # Pass 2: bytes.
    pc, image = 0, {}
    for n, line in enumerate(lines, 1):
        try:
            label, mnem, ops = _split(line)
            if mnem in (None, "EQU"):
                continue
            if mnem == "ORG":
                pc = _value(ops[0], symbols)
                continue
            for byte in _encode(mnem, ops, symbols):
                if pc in image:
                    raise AsmError("address %04Xh written twice" % pc)
                image[pc] = byte
                pc = (pc + 1) & 0xFFFF
        except AsmError as e:
            raise AsmError("line %d: %s" % (n, e))
    return image


def to_image(program, size=0x10000):
    """{address: byte} -> bytearray memory image."""
    mem = bytearray(size)
    for addr, byte in program.items():
        mem[addr] = byte
    return mem


if __name__ == "__main__":
    import sys
    prog = assemble(open(sys.argv[1]).read())
    addrs = sorted(prog)
    for i, addr in enumerate(addrs):
        if i == 0 or addr != addrs[i - 1] + 1 or addr % 16 == 0:
            print("\n%04X:" % addr, end="")
        print(" %02X" % prog[addr], end="")
    print()