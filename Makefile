.PHONY: start
start:
	uvicorn control-plane.main:app --reload

install:
	pip install -r requirements.txt

test:
	pytest