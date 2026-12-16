#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if ! python3 -c "import flask, PIL" >/dev/null 2>&1; then
  echo "Сначала установлю нужные библиотеки..."
  if ! python3 -m pip install --user -r requirements.txt; then
    echo
    echo "Автоматически установить не получилось."
    echo "Попроси взрослого выполнить в этой папке:"
    echo "  python3 -m pip install -r requirements.txt"
    echo "или установить библиотеки через менеджер пакетов."
    exit 1
  fi
fi

exec python3 app.py
