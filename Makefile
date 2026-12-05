.PHONY: run test bench

IMAGE := yubi-apm:local

run:
	@mkdir -p output
	docker build --pull=false -t $(IMAGE) .
	docker run --rm -v "$(CURDIR)/output:/app/output" $(IMAGE) run --output output

test:
	docker build --pull=false -t $(IMAGE) .
	docker run --rm --entrypoint python $(IMAGE) -m unittest discover -s tests -v

bench:
	@mkdir -p output
	docker build --pull=false -t $(IMAGE) .
	docker run --rm -v "$(CURDIR)/output:/app/output" $(IMAGE) benchmark --output output/benchmark.json
