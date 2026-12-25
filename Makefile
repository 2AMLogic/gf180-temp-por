# gf180-temp-por -- top-level entry points for independent verification.
#
# Written for the Chipalooza design-review bar (2AMLogic/2am#542): "It must
# be possible for me to independently run simulations to verify the
# performance of the circuit [...] in the form of a shell script or a
# Makefile target such that full characterization can be done from a single
# command-line command." See README.md's "Independent verification
# (Chipalooza)" section for prerequisites, expected wall-clock, and how
# these targets map onto the evidence sim/ produces.
#
# All four targets are thin wrappers over the existing sim/ harness
# (sim/README.md, sim/harness/README.md are the authoritative conventions;
# nothing here reinvents them) and exit non-zero on any failure -- standard
# `make` behavior: a recipe line's non-zero exit aborts the target.
#
#   make test          all unit-test suites: sim, layout, signoff, scripts (headless, seconds)
#   make check         evidence-rot gate + unit tests + environment/PDK check (headless, seconds; needs klt on PATH)
#   make smoke         fast end-to-end proof the toolchain works (seconds)
#   make characterize  full PVT/Monte-Carlo campaign, writes sim/ evidence
#
# Run from the repository root.

.DEFAULT_GOAL := help
.PHONY: help test check smoke characterize native-drc

help:
	@echo "gf180-temp-por -- make targets:"
	@echo ""
	@echo "  make test          all unit-test suites: sim, layout, signoff, scripts (headless, seconds)"
	@echo "  make check         evidence-rot gate + unit tests + environment/PDK check (headless, seconds; needs klt on PATH)"
	@echo "  make smoke         fast end-to-end proof the toolchain works (seconds)"
	@echo "  make characterize  full PVT/Monte-Carlo campaign -> sim/*/records/ (dozens of minutes, host-dependent)"
	@echo "  make native-drc    PDK-native DRC on temp_por_top (needs klayout, uvx and the PDK)"
	@echo ""
	@echo "See README.md's 'Independent verification (Chipalooza)' section for"
	@echo "prerequisites and what each target actually runs."

# Single source of truth for the unit-test suites (also used by `make check`
# and `npm test`). CI runs the same suites as separate steps; keep them in
# sync with this list. Add any new */tests directory here.
test:
	@echo "== sim/tests (harness unit tests, no PDK required) =="
	python3 -m unittest discover -s sim/tests -t sim/tests
	@echo
	@echo "== layout/tests (layout-tooling unit tests, no PDK/klt required) =="
	python3 -m unittest discover -s layout/tests -t layout/tests
	@echo
	@echo "== signoff/tests (ERC freshness gate unit tests, no PDK/klt required) =="
	python3 -m unittest discover -s signoff/tests -t signoff/tests
	@echo
	@echo "== scripts/tests (artifact-manifest check unit tests, no broker/klt required) =="
	python3 -m unittest discover -s scripts/tests -t scripts/tests

# Staleness checks + the evidence-rot gate + unit tests (via `make test`) + an
# explicit environment/PDK report. signoff/check.py is CI's exact invocation
# (bare, not --klt-pin, so no uvx download): a green `make check` means CI's
# evidence-rot step passes. It needs `klt` on PATH (it exits 1 with an install
# hint otherwise); a grader newer than the pin only warns. Nothing here needs
# ngspice or the PDK except the last step, which reports (and fails loudly on)
# their absence rather than letting `make smoke` or `make characterize` fail
# later with a less specific error.
check:
	@echo "== sim/check_append_only.py (no edited/deleted sim/ evidence or artifact manifests vs origin/main) =="
	python3 sim/check_append_only.py --base origin/main
	@echo
	@echo "== sim/build_tb.py --check (testbench fragments match design/netlist/ exports) =="
	python3 sim/build_tb.py --check
	@echo
	@echo "== signoff/check.py (re-grade the T1 manifest; fail on evidence rot, as CI does) =="
	python3 signoff/check.py
	@echo
	@$(MAKE) --no-print-directory test
	@echo
	@echo "== environment / PDK check =="
	python3 sim/run_corners.py --check-env

# The harness's own acceptance test: harness unit tests, an environment
# report, and a full-PVT-grid run of sim/smoke-bias (three small, real
# gf180mcu device families -- an ideal divider, a poly resistor + nfet, and
# the same vertical-PNP diode the sensing core's CTAT leg is built from).
# Not "one corner": the harness's own checks (sim/harness/README.md,
# "harness-integrity check") are grid-scoped by construction, so a literal
# single-PVT-point run of any real testbench here trips a false failure
# (not enough measurement spread to prove the corner/temperature axes
# actually took effect) rather than proving anything. sim/smoke-bias's full
# 81-point grid runs in about a second, which is "fast" by any reading of
# the acceptance bar without that false-failure trap.
smoke:
	bash sim/selftest.sh

# The full campaign behind docs/chipalooza/challenge-3-proposal.md's spec
# table: every schematic-level PVT-grid and Monte Carlo experiment
# discovered under sim/*/testbench/, each run with its manifest's own
# defaults (full 81-point grid, or full N>=500 Monte Carlo sweep). See
# sim/characterize.py's module docstring for exactly what does and does not
# run (schematic-level only; testbench-postlayout/ re-runs are a separate,
# already-recorded effort triggered by a layout change, not by this target).
characterize:
	python3 sim/characterize.py

# The PDK's own gf180mcu.drc on the top cell (#845). Rewrites
# layout/reports/temp_por_top/drc-native*.json and layout/native-drc-coverage.md;
# findings are classified by hand in layout/native-drc-triage.md. Exit 0 means
# the run completed with the expected rule set, not that the layout is clean.
native-drc:
	python3 layout/native_drc.py
