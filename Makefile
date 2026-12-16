.PHONY: kiss-cycle governance-test
kiss-cycle:
	python3 scripts/roadmap_gate.py --kiss-cycle

governance-test:
	python3 -m unittest discover -s tests -v
