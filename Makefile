.PHONY: run test bench

IMAGE := yubi-apm:local
TEST_IMAGE := yubi-apm:test

run:
	@mkdir -p output
	docker build --pull=false --target runtime -t $(IMAGE) .
	docker run --rm -v "$(CURDIR)/output:/app/output" $(IMAGE) run --output output

test:
	docker build --pull=false --target test -t $(TEST_IMAGE) .
	docker run --rm --entrypoint python $(TEST_IMAGE) -m unittest discover -s tests -v

bench:
	@mkdir -p output
	docker build --pull=false --target runtime -t $(IMAGE) .
	docker run --rm -v "$(CURDIR)/output:/app/output" $(IMAGE) benchmark --output output/benchmark.json
