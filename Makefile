.DEFAULT_GOAL := install

.PHONY: install lock test policy check-env

uv.lock:
	uv lock

install: uv.lock
	uv sync --locked --extra llm

lock:
	uv lock

test: uv.lock
	uv run --locked --extra llm python -m unittest discover -s tests -v

policy: uv.lock
	uv run --locked --extra llm python -m vericlaim.policy_loader --source-root .

check-env: uv.lock
	uv run --locked --extra llm python -c 'from llama_cpp import Llama; print("GGUF runtime ready")'