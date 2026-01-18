.PHONY: run gen summary policy

run: gen summary policy

gen:
	python -m src.data_gen.generate

summary:
	python -m src.summary

policy:
	python -m src.policy.assign
	python -m src.policy.evaluate
	python -m src.policy.bakeoff
