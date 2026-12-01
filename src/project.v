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

  wire [3:0] opcode = ir[7:4];
  wire [3:0] operand = ir[3:0];
  wire [7:0] mem_rd = uio_in;

  wire [8:0] sum = {1'b0, a} + {1'b0, mem_rd};
  wire [8:0] diff = {1'b0, a} + {1'b0, ~mem_rd} + 9'd1;

  wire is_store = (opcode == OP_STA);
  wire is_out = (opcode == OP_OUT);
  wire in_access = (state == S_EXEC) | (state == S_WRITE);


  always @(posedge clk) begin
    if (!rst_n) begin
      pc     <= 4'd0;
      ir     <= 8'd0;
      a      <= 8'd0;
      c_flag <= 1'b0;
      z_flag <= 1'b0;
      halted <= 1'b0;
      state  <= S_FETCH;
    end else if (!halted) begin
      case (state)
        S_FETCH: begin
          ir    <= mem_rd;
          pc    <= pc + 4'd1;
          state <= S_EXEC;
        end

        S_EXEC: begin
          state <= (is_store | is_out) ? S_WRITE : S_FETCH;
          case (opcode)
            OP_LDA: a <= mem_rd;
            OP_ADD: begin a <= sum[7:0];  c_flag <= sum[8];  z_flag <= (sum[7:0]  == 8'd0); end
            OP_SUB: begin a <= diff[7:0]; c_flag <= diff[8]; z_flag <= (diff[7:0] == 8'd0); end
            OP_LDI: a <= {4'd0, operand};
            OP_JMP: pc <= operand;
            OP_JC:  if (c_flag) pc <= operand;
            OP_JZ:  if (z_flag) pc <= operand;
            OP_IN:  a <= ui_in;
            OP_HLT: halted <= 1'b1;
            default: ;  // NOP, STA/OUT (finish in S_WRITE), unused opcodes
          endcase
        end

        default: begin  // S_WRITE: chip drives A onto the bus
          state <= S_FETCH;
        end
      endcase
    end
  end
  wire [3:0] addr = (state == S_FETCH) ? pc : operand;

  assign uo_out  = {halted,
                    (state == S_FETCH) & ~halted,
                    in_access & is_out,
                    in_access & is_store,
                    addr};
  assign uio_out = a;
  assign uio_oe  = (state == S_WRITE) ? 8'hFF : 8'h00;

  wire _unused = &{ena, 1'b0};

endmodule
