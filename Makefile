.PHONY: test verify-layer

test:
	docker build -f Dockerfile.test -t macubuntu-test .
	docker run --rm -v "$$(pwd):/workspace:ro" macubuntu-test

verify-layer:
	bash macubuntu/ops/bin/verify_layer.sh
