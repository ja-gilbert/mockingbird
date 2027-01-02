# Proofs of src/ with SymbiYosys. README.md says what each one shows and how
# to install the tools. Written by Claude (docs/ai-use.md).
#
#   make prove     the five full proofs, about two minutes
#   make reach     the situations the FIFO, engine, line unit and host port proofs talk about are reachable, 6 minutes
#   make rules     the host port with one timing rule relaxed: a wrong frame has to turn up, 40 s; and the
#                  line unit without engine 0's promise on SEND: the proof has to fail
#                  (CI runs prove, reach and rules)
#   make cover     reach, and the same for the chip, about an hour and a quarter
#   make broken    each proof again on designs broken on purpose; the chip's alone take an hour and a half of one core
#   make pdr       the FIFO, engine and line unit proofs with a second proof engine, about 15 minutes
SBY ?= sby
# sby runs on the python3 it finds first and needs the click package, which
# install-tools.sh gives to the system's Python. An active .venv would hide it.
export PATH := /usr/bin:$(PATH)

prove:
	$(SBY) -f engine.sby prove
	$(SBY) -f line.sby prove
	$(SBY) -f chip.sby prove
	$(SBY) -f fifo.sby prove
	$(SBY) -f host.sby prove

reach:
	$(SBY) -f fifo.sby cover
	$(SBY) -f engine.sby cover
	$(SBY) -f line.sby cover
	$(SBY) -f host.sby cover
	$(SBY) -f host.sby peek
	$(SBY) -f host.sby put wp rp pc

rules:
	$(SBY) -f host.sby low high idle hold race
	$(SBY) -f line.sby open

cover: reach
	$(SBY) -f chip.sby cover
	$(SBY) -f chip.sby limit
	$(SBY) -f chip.sby corner

broken:
	python3 mutate.py mutants_engine.py engine.sby prove
	python3 mutate.py mutants_line.py line.sby prove
	python3 mutate.py mutants_chip.py chip.sby prove
	python3 mutate.py mutants_fifo.py fifo.sby prove
	python3 mutate.py mutants_host.py host.sby prove

pdr:
	$(SBY) -f engine.sby pdr
	$(SBY) -f line.sby pdr
	$(SBY) -f fifo.sby pdr

clean:
	rm -rf fifo_prove fifo_cover fifo_pdr engine_prove engine_cover engine_pdr \
	       line_prove line_cover line_pdr line_open \
	       chip_prove chip_cover chip_limit chip_corner chip_pdr host_prove host_cover host_peek \
	       host_put host_wp host_rp host_pc host_low host_high host_idle host_hold host_race mut

.PHONY: prove reach rules cover broken pdr clean
