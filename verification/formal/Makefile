# Proofs of src/ with SymbiYosys. README.md says what each one shows and how
# to install the tools. Written by Claude (docs/ai-use.md).
#
#   make prove     the three full proofs, about two minutes
#   make reach     the situations the FIFO and engine proofs talk about are reachable, 20 s
#                  (CI runs prove and reach)
#   make cover     reach, and the same for the chip, about 15 minutes
#   make broken    each proof again on designs broken on purpose, about 10 minutes
#   make pdr       the FIFO and engine proofs with a second proof engine, about 15 minutes
SBY ?= sby
# sby runs on the python3 it finds first and needs the click package, which
# install-tools.sh gives to the system's Python. An active .venv would hide it.
export PATH := /usr/bin:$(PATH)

prove:
	$(SBY) -f engine.sby prove
	$(SBY) -f chip.sby prove
	$(SBY) -f fifo.sby prove

reach:
	$(SBY) -f fifo.sby cover
	$(SBY) -f engine.sby cover

cover: reach
	$(SBY) -f chip.sby cover
	$(SBY) -f chip.sby limit

broken:
	python3 mutate.py mutants_engine.py engine.sby prove
	python3 mutate.py mutants_chip.py chip.sby prove
	python3 mutate.py mutants_fifo.py fifo.sby prove

pdr:
	$(SBY) -f engine.sby pdr
	$(SBY) -f fifo.sby pdr

clean:
	rm -rf fifo_prove fifo_cover fifo_pdr engine_prove engine_cover engine_pdr \
	       chip_prove chip_cover chip_limit chip_pdr mut

.PHONY: prove reach cover broken pdr clean
