.PHONY: testbench-up testbench-down testbench-status testbench-check e2e-live

# Local chains only. The bench refuses an unsafe endpoint before a process starts.
testbench-up:
	bash tools/testbench/run.sh up

testbench-down:
	bash tools/testbench/run.sh down

testbench-status:
	bash tools/testbench/run.sh status

testbench-check:
	bash tools/testbench/run.sh check

# Full rehearsal: boot the bench, run the Python suites, then the browser wallet flows.
e2e-live:
	bash tools/testbench/e2e-live.sh
