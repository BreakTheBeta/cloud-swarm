#!/bin/bash
set -eu
cd "$(dirname "$0")"
mkdir -p models
file=models/SmolSwarm-9B-Mixed-Q8_K_XL.gguf
hash=25b9b695cd90646e921a2787b8ed2f118e8e0f67a28e289691667d42231206ea
if [ ! -f "$file" ]; then
  curl -fL --retry 5 -C - -o "$file.part" https://huggingface.co/HuggingFaceSwarms/SmolSwarm-9B-GGUF/resolve/610fb7db8056e97f54ee9ade9e97d038504cda4b/SmolSwarm-9B-Mixed-Q8_K_XL.gguf
  echo "$hash  $file.part" | sha256sum -c -
  mv "$file.part" "$file"
else
  echo "$hash  $file" | sha256sum -c -
fi
