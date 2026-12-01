/*
 * SAP-2 style 8-bit computer for Tiny Tapeout: 8-bit registers and data bus,
 * 16-bit program counter and addresses (64 KB).
 * Started at the Tiny Tapeout workshop at the ArtScience Museum Singapore,
 * 26 November 2026.
 * See docs for explanation on how this works
 */

`default_nettype none

module tt_um_khkhiu_sap_cpu (
  input  wire [7:0] ui_in,
  output wire [7:0] uo_out,
  input  wire [7:0] uio_in,
  output wire [7:0] uio_out,
  output wire [7:0] uio_oe,
  input  wire       ena,
  input  wire       clk,
  input  wire       rst_n
);
  
  localparam [1:0] PH_ADDR_HI = 2'd0, PH_ADDR_LO = 2'd1, PH_DATA = 2'd2;
 
  localparam [2:0] R_B = 3'b000, R_C = 3'b001, R_A = 3'b111;
  localparam [2:0] ALU_ADD = 3'b000, ALU_SUB = 3'b010, ALU_ANA = 3'b100,
                   ALU_XRA = 3'b101, ALU_ORA = 3'b110;

  // state
  reg [15:0] pc;
  reg [15:0] opr;// operand bytes of 2- and 3-byte instructions
  reg [7:0]  ir;
  reg [7:0]  a, b, c;
  reg        s_flag, z_flag, halted;
  reg [1:0]  phase;
  reg [2:0]  step;// 0 = opcode fetch, 1 to 4 = the rest of the instruction
  wire [7:0] din = uio_in;

  // decode
  wire [1:0] grp = ir[7:6];
  wire [2:0] ddd = ir[5:3];
  wire [2:0] sss = ir[2:0];
 
  wire ddd_ok = (ddd == R_A) | (ddd == R_B) | (ddd == R_C);
  wire sss_ok = (sss == R_A) | (sss == R_B) | (sss == R_C);
  wire alu_ok = (ddd == ALU_ADD) | (ddd == ALU_SUB) | (ddd == ALU_ANA) |
                (ddd == ALU_XRA) | (ddd == ALU_ORA);
 
  wire op_mov  = (grp == 2'b01) & ddd_ok & sss_ok; 
  wire op_mvi  = (grp == 2'b00) & (sss == 3'b110) & ddd_ok;
  wire op_inr  = (grp == 2'b00) & (sss == 3'b100) & ddd_ok;
  wire op_dcr  = (grp == 2'b00) & (sss == 3'b101) & ddd_ok;
  wire op_alur = (grp == 2'b10) & alu_ok & sss_ok;
  wire op_alui = (grp == 2'b11) & (sss == 3'b110) & alu_ok;
 
  wire op_hlt  = (ir == 8'h76);
  wire op_cma  = (ir == 8'h2F);
  wire op_ral  = (ir == 8'h17);
  wire op_rar  = (ir == 8'h1F);
  wire op_lda  = (ir == 8'h3A);
  wire op_sta  = (ir == 8'h32);
  wire op_jmp  = (ir == 8'hC3);
  wire op_jz   = (ir == 8'hCA);
  wire op_jnz  = (ir == 8'hC2);
  wire op_jm   = (ir == 8'hFA);
  wire op_call = (ir == 8'hCD);
  wire op_ret  = (ir == 8'hC9);
  wire op_in   = (ir == 8'hDB);
  wire op_out  = (ir == 8'hD3);
 
  wire op_2byte = op_mvi | op_alui | op_in | op_out;
  wire op_3byte = op_lda | op_sta | op_jmp | op_jz | op_jnz | op_jm | op_call;
  wire jump_taken = op_jmp | (op_jz & z_flag) | (op_jnz & ~z_flag) | (op_jm & s_flag);
 
  // Register file read ports: d = ir[5:3] (destination), s = ir[2:0] (source).
  wire [7:0] reg_d = (ddd == R_A) ? a : (ddd[0] ? c : b);
  wire [7:0] reg_s = (sss == R_A) ? a : (sss[0] ? c : b);

  // One shared ALU. INR/DCR reuse ADD/SUB with an operand of 1.
  wire       incdec = op_inr | op_dcr;
  wire [7:0] alu_x  = incdec ? reg_d : a;
  wire [7:0] alu_y  = op_alui ? din : (op_alur ? reg_s : 8'd1);
  wire [2:0] alu_fn = op_inr ? ALU_ADD : (op_dcr ? ALU_SUB : ddd);
  reg  [7:0] alu_r;
 
  always @(*) begin
    case (alu_fn)
      ALU_SUB: alu_r = alu_x - alu_y;
      ALU_ANA: alu_r = alu_x & alu_y;
      ALU_XRA: alu_r = alu_x ^ alu_y;
      ALU_ORA: alu_r = alu_x | alu_y;
      default: alu_r = alu_x + alu_y;
    endcase
  end
 
  // Register write port, used at the end of step 1.
  reg        wr_en, flags_en;
  reg [2:0]  wr_reg;
  reg [7:0]  wr_val;
 
  always @(*) begin
    wr_en    = 1'b1;
    flags_en = 1'b0;
    wr_reg   = R_A;
    wr_val   = alu_r;
    if (op_mov) begin
      wr_reg = ddd; wr_val = reg_s;
    end else if (op_mvi) begin
      wr_reg = ddd; wr_val = din;
    end else if (incdec) begin
      wr_reg = ddd; flags_en = 1'b1;
    end else if (op_alur | op_alui) begin
      flags_en = 1'b1;
    end else if (op_cma) begin
      wr_val = ~a;
    end else if (op_ral) begin
      wr_val = {a[6:0], a[7]};
    end else if (op_rar) begin
      wr_val = {a[0], a[7:1]};
    end else if (op_in) begin
      wr_val = ui_in;
    end else begin
      wr_en = 1'b0;
    end
  end

  // bus request
  reg        bus_rd, bus_wr, bus_io;
  reg [15:0] addr;
  reg [7:0]  wdata;
 
  always @(*) begin
    bus_rd = 1'b0;
    bus_wr = 1'b0;
    bus_io = 1'b0;
    addr   = pc;
    wdata  = a;
    if (!halted) begin
      case (step)
        3'd0: bus_rd = 1'b1; // opcode at PC
        3'd1: begin
          if (op_2byte | op_3byte) bus_rd = 1'b1; // operand at PC
          else if (op_ret) begin bus_rd = 1'b1; addr = 16'hFFFE; end
        end
        3'd2: begin
          if (op_out) begin
            bus_wr = 1'b1; bus_io = 1'b1; addr = {8'h00, opr[7:0]};
          end else if (op_ret) begin
            bus_rd = 1'b1; addr = 16'hFFFF;
          end else begin
            bus_rd = 1'b1; // address high byte
          end
        end
        3'd3: begin
          if (op_lda) begin bus_rd = 1'b1; addr = opr; end
          else if (op_sta) begin bus_wr = 1'b1; addr = opr; end
          else begin bus_wr = 1'b1; addr = 16'hFFFE; wdata = pc[7:0]; end   // CALL
        end
        default: begin bus_wr = 1'b1; addr = 16'hFFFF; wdata = pc[15:8]; end // CALL
      endcase
    end
  end
 
  wire fetch = ~halted & (step == 3'd0);

  // sequencer
  always @(posedge clk) begin
    if (!rst_n) begin
      pc     <= 16'd0;
      opr    <= 16'd0;
      ir     <= 8'd0;
      a      <= 8'd0;
      b      <= 8'd0;
      c      <= 8'd0;
      s_flag <= 1'b0;
      z_flag <= 1'b0;
      halted <= 1'b0;
      phase  <= PH_ADDR_HI;
      step   <= 3'd0;
    end else begin
      phase <= (phase == PH_DATA) ? PH_ADDR_HI : phase + 2'd1;
 
      if (phase == PH_DATA && !halted) begin
        case (step)
          3'd0: begin
            ir   <= din;
            pc   <= pc + 16'd1;
            step <= 3'd1;
          end
 
          3'd1: begin
            step <= 3'd0;
            if (op_2byte | op_3byte) pc <= pc + 16'd1;
            if (op_3byte | op_out | op_ret) begin
              opr[7:0] <= din;
              step     <= 3'd2;
            end
            if (wr_en) begin
              case (wr_reg)
                R_A:     a <= wr_val;
                R_B:     b <= wr_val;
                default: c <= wr_val;
              endcase
            end
            if (flags_en) begin
              s_flag <= alu_r[7];
              z_flag <= (alu_r == 8'd0);
            end
            if (op_hlt) halted <= 1'b1;
          end
 
          3'd2: begin
            step <= 3'd0;
            if (op_ret) begin
              pc <= {din, opr[7:0]};
            end else if (!op_out) begin
              opr[15:8] <= din;
              pc <= jump_taken ? {din, opr[7:0]} : pc + 16'd1;
              if (op_lda | op_sta | op_call) step <= 3'd3;
            end
          end
 
          3'd3: begin
            if (op_lda) a <= din;
            step <= op_call ? 3'd4 : 3'd0;
          end
 
          default: begin   // step 4, CALL: return address saved, jump
            pc   <= opr;
            step <= 3'd0;
          end
        endcase
      end
    end
  end
 
  // outputs
  wire [7:0] status = {3'b101, halted, fetch, bus_io, bus_wr, bus_rd};
 
  assign uo_out  = (phase == PH_ADDR_HI) ? addr[15:8] :
                   (phase == PH_ADDR_LO) ? addr[7:0]  : status;
  assign uio_out = wdata;
  assign uio_oe  = (phase == PH_DATA && bus_wr) ? 8'hFF : 8'h00;
 
  wire _unused = &{ena, 1'b0};
 
endmodule
