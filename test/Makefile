# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = project.v host_port.v fifo8.v engine.v sram_bb.v $(notdir $(wildcard $(SRC_DIR)/usb_line.v))

# Program memory is a macro of the process, and so is the frame memory, a larger one. IHP's behavioural models
# stand in for the macros in every build that holds the chip, RTL and gate level: see test/sram_model/README.md.
# SIM leaves out the empty declarations of the macros in src/sram_bb.v, and FUNCTIONAL picks the model without
# timing checks.
SRAM_MODEL = $(PWD)/sram_model/RM_IHPSG13_1P_256x16_c2_bm_bist.v $(PWD)/sram_model/RM_IHPSG13_1P_4096x16_c3_bm_bist.v $(PWD)/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
CHIP_SOURCES = $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES)) $(SRAM_MODEL)
COMPILE_ARGS += -DFUNCTIONAL -DSIM

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(CHIP_SOURCES)
# Extra RTL files from outside src/ (e.g. a scratch stub while a module is being written)
VERILOG_SOURCES += $(EXTRA_SOURCES)

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
VERILOG_SOURCES += $(SRAM_MODEL)
# Cell models for the PDK in $(PDK) (ihp-sg13cmos5l or ihp-sg13g2), e.g. sg13cmos5l_stdcell.v
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
# Newer PDK versions ship the UDP (user-defined primitive) models in a separate file
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v

endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

ifeq ($(UNIT),eeprom)
# I2C against Microchip's Verilog model of the 24LC256: `make UNIT=eeprom` runs test_i2c_eeprom on the RTL
# with tb_eeprom.v as the top. The EEPROM model is not in the repository (see test_i2c_eeprom.py). When the
# file is there it joins the sources. When it is not, the bench is built without it and every test is
# skipped. Each case has its own build directory: make does not rebuild when the file comes or goes.
EEPROM_MODEL       ?= $(PWD)/vendor/24LC256.v
SIM_BUILD           = sim_build/eeprom_absent
VERILOG_SOURCES     = $(CHIP_SOURCES) $(PWD)/tb_eeprom.v
ifneq ($(wildcard $(EEPROM_MODEL)),)
SIM_BUILD           = sim_build/eeprom
VERILOG_SOURCES    += $(EEPROM_MODEL)
COMPILE_ARGS       += -DHAVE_24LC256
endif
TOPLEVEL            = tb_eeprom
COCOTB_TEST_MODULES = test_i2c_eeprom
else ifeq ($(UNIT),engine)
# Engine unit test: `make UNIT=engine` drives src/engine.v directly.
SIM_BUILD           = sim_build/engine
VERILOG_SOURCES     = $(SRC_DIR)/engine.v
TOPLEVEL            = engine
COCOTB_TEST_MODULES = test_engine,test_engine_random
else ifeq ($(UNIT),fifo)
# FIFO unit test: `make UNIT=fifo` drives src/fifo8.v directly.
SIM_BUILD           = sim_build/fifo
VERILOG_SOURCES     = $(SRC_DIR)/fifo8.v
TOPLEVEL            = fifo8
COCOTB_TEST_MODULES = test_fifo
else ifeq ($(UNIT),swd)
# SWD against OpenDAP's debug port: `make UNIT=swd` runs test_swd_opendap on the RTL with tb_swd.v as the top
# and the four Verilog files of test/opendap/ beside the chip. They are not ours: see test/opendap/README.md.
SIM_BUILD           = sim_build/swd
VERILOG_SOURCES     = $(CHIP_SOURCES) $(PWD)/tb_swd.v
VERILOG_SOURCES    += $(addprefix $(PWD)/opendap/,opendap_sw_dp.v opendap_sw_dp_serial_comms.v opendap_swd_dormant_monitor.v opendap_swdio_registers.v)
TOPLEVEL            = tb_swd
COCOTB_TEST_MODULES = test_swd_opendap
else ifeq ($(UNIT),jtag)
# JTAG against Hazard3's debug transport module: `make UNIT=jtag` runs test_jtag_hazard3 on the RTL with tb_jtag.v as
# the top and the five Verilog files of test/hazard3/ beside the chip. They are not ours: see test/hazard3/README.md.
SIM_BUILD           = sim_build/jtag
VERILOG_SOURCES     = $(CHIP_SOURCES) $(PWD)/tb_jtag.v
VERILOG_SOURCES    += $(addprefix $(PWD)/hazard3/,hazard3_jtag_dtm.v hazard3_jtag_dtm_core.v hazard3_apb_async_bridge.v hazard3_sync_1bit.v hazard3_reset_sync.v)
TOPLEVEL            = tb_jtag
COCOTB_TEST_MODULES = test_jtag_hazard3
else ifeq ($(UNIT),onewire)
# 1-Wire against the slave model of sockit_owm: `make UNIT=onewire` runs test_onewire_sockit on the RTL with
# tb_onewire.v as the top and the Verilog file of test/sockit_owm/ beside the chip. It is not ours: see
# test/sockit_owm/README.md.
SIM_BUILD           = sim_build/onewire
VERILOG_SOURCES     = $(CHIP_SOURCES) $(PWD)/tb_onewire.v
VERILOG_SOURCES    += $(PWD)/sockit_owm/onewire_slave_model.v
TOPLEVEL            = tb_onewire
COCOTB_TEST_MODULES = test_onewire_sockit
else ifeq ($(UNIT),arty)
# The Arty A7 wrapper with the chip inside it: `make UNIT=arty` runs test_arty on the RTL with tb_arty.v as the top
# and every Verilog file of fpga/ beside the chip. The wrapper is written from docs/arty-brief.md. While
# fpga/arty_top.v is missing or holds no module, the bench is built without the wrapper and every test is skipped.
# Each case has its own build directory: make does not rebuild when the file comes or goes. This bench never joins
# the list of chip test modules below, so it never runs at gate level.
ARTY_DIR           ?= $(PWD)/../fpga
SIM_BUILD           = sim_build/arty_absent
VERILOG_SOURCES     = $(CHIP_SOURCES) $(PWD)/tb_arty.v
ifneq ($(shell grep -s -l -E '^[[:space:]]*module[[:space:]]' $(ARTY_DIR)/arty_top.v),)
SIM_BUILD           = sim_build/arty
VERILOG_SOURCES    += $(wildcard $(ARTY_DIR)/*.v)
COMPILE_ARGS       += -DHAVE_ARTY_TOP
endif
TOPLEVEL            = tb_arty
COCOTB_TEST_MODULES = test_arty
else ifeq ($(UNIT),deadmem)
# The chip with memory macros that do not work: `make UNIT=deadmem` runs test_dead_macro on the RTL with
# test/dead_macro/dead_macro.v in the place of IHP's model. Engine 0 has to run from its flip-flop copy.
SIM_BUILD           = sim_build/deadmem
VERILOG_SOURCES     = $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES)) $(PWD)/dead_macro/dead_macro.v $(PWD)/tb.v
TOPLEVEL            = tb
COCOTB_TEST_MODULES = test_dead_macro
else
# Include the testbench sources:
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test,test_spi_cocotbext,test_spi_master_cocotbext,test_uart_cocotbext,test_sigrok,test_i2c_target_chip,test_i2c_target_outside,test_mdio_chip,test_random,test_swd_chip,test_jtag_chip,test_ps2_chip,test_reach_chip,test_promises_chip,test_host_timing_chip,test_onewire_chip,test_uart_fast_chip,test_parity_chip,test_play_chip,test_coding_chip,test_can_chip,test_usb_chip,test_uart_tx_frames_chip,test_i2s_chip,test_ir_nec_chip,test_sensors_chip,test_motion_chip,test_wiegand_dali_chip,test_ir_nec_rx_chip,test_readers_chip,test_ports_chip,test_meters_chip,test_lin_chip,test_dali_rc5_chip,test_bmc_chip,test_eth_tx_chip,test_eth_rx_chip,test_recordings_chip,test_spi_phase_chip,test_identify_chip,test_ps2_inhibit_chip,test_ps2_timeout_chip
endif

# The tests of the program memory join the chip's list here, away from the long line above, so that a pull
# request which adds a module there does not collide with this one. test/run_all.py reads this form too.
ifeq ($(UNIT),)
COCOTB_TEST_MODULES := $(COCOTB_TEST_MODULES),test_sram_chip
COCOTB_TEST_MODULES := $(COCOTB_TEST_MODULES),test_readback_chip
COCOTB_TEST_MODULES := $(COCOTB_TEST_MODULES),test_wait_limit_chip
COCOTB_TEST_MODULES := $(COCOTB_TEST_MODULES),test_frame_memory_chip
COCOTB_TEST_MODULES := $(COCOTB_TEST_MODULES),test_usb_line_chip
endif

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim
