#!/usr/bin/env bash
# Builds chat.zip for the cha-chat Lambda (Python 3.12, x86_64).
# Run from this folder on your computer:   bash build_zip.sh
# Then in the Lambda console: Code > Upload from > .zip file > chat.zip
set -euo pipefail
cd "$(dirname "$0")"
rm -rf build chat.zip
mkdir build
python3 -m pip install -r requirements.txt --target build \
  --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 \
  --only-binary=:all: --upgrade
cp lambda_function.py build/
(cd build && zip -qr ../chat.zip .)
rm -rf build
echo "Built chat.zip ($(du -h chat.zip | cut -f1)). Upload it in the Lambda console."
