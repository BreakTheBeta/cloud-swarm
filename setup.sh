#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
test -d .venv || uv venv --python 3.12 .venv
uv pip install -r requirements.in
npm ci --ignore-scripts --no-fund --no-audit
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
lib=$(.venv/bin/python -c "import sysconfig;print(sysconfig.get_path('purelib'))")
mkdir "$temp/msgboard"
cp "$lib"/msgboard/{__init__,client}.py "$temp/msgboard/"
cp "$lib/legion/harbor/builtin/tools/message_board.py" sandbox/* "$temp/"
docker build -t cloud-swarm-agent:1 "$temp"
