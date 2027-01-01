# Proofs of src/ with SymbiYosys. README.md says what each one shows and how
# to install the tools. Written by Claude (docs/ai-use.md).
#
#   make prove     the four full proofs, about two minutes
#   make reach     the situations the FIFO, engine and host port proofs talk about are reachable, 5 minutes
#   make rules     the host port with one timing rule relaxed: a wrong frame has to turn up, 40 s
#                  (CI runs prove, reach and rules)
#   make cover     reach, and the same for the chip, about an hour
#   make broken    each proof again on designs broken on purpose; the chip's alone take 7 minutes on three cores
#   make pdr       the FIFO and engine proofs with a second proof engine, about 12 minutes
SBY ?= sby
# sby runs on the python3 it finds first and needs the click package, which
# install-tools.sh gives to the system's Python. An active .venv would hide it.
export PATH := /usr/bin:$(PATH)

prove:
	$(SBY) -f engine.sby prove
	$(SBY) -f chip.sby prove
	$(SBY) -f fifo.sby prove
	$(SBY) -f host.sby prove

reach:
	$(SBY) -f fifo.sby cover
	$(SBY) -f engine.sby cover
	$(SBY) -f host.sby cover
	$(SBY) -f host.sby peek
	$(SBY) -f host.sby put wp rp pc

rules:
	$(SBY) -f host.sby low high idle hold race

cover: reach
	$(SBY) -f chip.sby cover
	$(SBY) -f chip.sby limit
	$(SBY) -f chip.sby corner

broken:
	python3 mutate.py mutants_engine.py engine.sby prove
	python3 mutate.py mutants_chip.py chip.sby prove
	python3 mutate.py mutants_fifo.py fifo.sby prove
	python3 mutate.py mutants_host.py host.sby prove

pdr:
	$(SBY) -f engine.sby pdr
	$(SBY) -f fifo.sby pdr

clean:
	rm -rf fifo_prove fifo_cover fifo_pdr engine_prove engine_cover engine_pdr \
	       chip_prove chip_cover chip_limit chip_corner chip_pdr host_prove host_cover host_peek \
	       host_put host_wp host_rp host_pc host_low host_high host_idle host_hold host_race mut

.PHONY: prove reach rules cover broken pdr clean
