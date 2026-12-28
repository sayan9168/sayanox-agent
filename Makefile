.PHONY: install install-full test chat serve ui docker backup

install:
	./scripts/install.sh

install-full:
	./scripts/install.sh --full

test:
	pytest -v

chat:
	python main.py chat

serve:
	python main.py serve --host 0.0.0.0 --port 8000

ui:
	python web/app.py

docker:
	docker compose up -d --build

backup:
	python main.py backup export sayanox_backup.json
