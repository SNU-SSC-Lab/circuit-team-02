RTL   := rtl/t2_hamming_core.v rtl/t2_top.v
TB    := tb/tb_t2_top.v
BUILD := build

.PHONY: all sim quick wave lint synth clean

all: lint sim synth

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/tb.vvp: $(RTL) $(TB) | $(BUILD)
	iverilog -g2012 -Wall -o $@ $(TB) $(RTL)

sim: $(BUILD)/tb.vvp            ## 전체 회귀 (65,536쌍 포함)
	vvp -n $< | tee $(BUILD)/sim.log

quick: $(BUILD)/tb.vvp          ## 65,536쌍 제외 빠른 회귀
	vvp -n $< +quick | tee $(BUILD)/sim_quick.log

wave: $(BUILD)/tb.vvp           ## 파형 생성 후 GTKWave
	vvp -n $< +quick +vcd
	gtkwave $(BUILD)/t2.vcd tb/t2_wave.gtkw &

lint:                           ## Verilator lint (폭·미사용 신호 등)
	verilator --lint-only -Wall --top-module t2_top $(RTL)

synth: | $(BUILD)               ## Yosys 합성. 보고서: 일반 게이트 synth_generic.log / 실제 셀(LIB=) synth_lib.log
ifdef LIB
	yosys -q -p "read_verilog $(RTL); synth -top t2_top; dfflibmap -liberty $(LIB); abc -liberty $(LIB); opt_clean; tee -o $(BUILD)/synth_lib.log stat -liberty $(LIB); write_verilog -noattr $(BUILD)/t2_top_netlist.v"
	@cat $(BUILD)/synth_lib.log
else
	yosys -q -p "read_verilog $(RTL); synth -top t2_top; abc -g AND,NAND,OR,NOR,XOR,XNOR,MUX; opt_clean; tee -o $(BUILD)/synth_generic.log stat; write_verilog -noattr $(BUILD)/t2_top_generic.v"
	@cat $(BUILD)/synth_generic.log
endif

clean:
	rm -rf $(BUILD)
