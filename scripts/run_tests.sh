#!/usr/bin/env bash
# run_tests.sh — gate unificado de tests para Saladillo Vivo (paso previo al release).
#
# Uso:
#   scripts/run_tests.sh              # gate de release: suite Python + frontend (rápido)
#   scripts/run_tests.sh --python     # solo suite Python (pytest)
#   scripts/run_tests.sh --frontend   # solo typecheck + tests frontend
#   scripts/run_tests.sh --build      # gate completo: Python + frontend + next build
#   scripts/run_tests.sh --lint       # agrega eslint como INFO (no bloquea: hay lint preexistente)
#   scripts/run_tests.sh --all        # Python + frontend + build
#
# Exit code: 0 = verde (gate habilita el push). 1 = alguna etapa clave falló. 2 = flag inválido.
#
# Lección de campo (2026-12-09): el intérprete correcto es .venv/bin/python SIEMPRE con
# PYTHONPATH limpio. Un PYTHONPATH heredado rompe imports (ej: PIL -> ImportError _imaging)
# y da falsos rojos. Por eso cada corrida usa `env -u PYTHONPATH`.
set -uo pipefail

# Raíz del repo desde la ubicación del script (funciona desde cualquier cwd).
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT" || { echo "No se pudo entrar al repo: $REPO_ROOT" >&2; exit 2; }

# Python del repo: .venv si existe, si no python3. Nunca el `python` del sistema a secas.
if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
  PY="$REPO_ROOT/.venv/bin/python"
else
  PY="python3"
  echo "AVISO: no existe .venv/bin/python → uso $PY (podría faltar dependencias)." >&2
fi

run_python=1; run_frontend=1; run_build=0; run_lint=0
case "${1:-}" in
  "")         : ;;                       # default: python + frontend
  --python)   run_python=1; run_frontend=0 ;;
  --frontend) run_python=0; run_frontend=1 ;;
  --build)    run_python=1; run_frontend=1; run_build=1 ;;
  --lint)     run_python=1; run_frontend=1; run_lint=1 ;;
  --all)      run_python=1; run_frontend=1; run_build=1 ;;
  *) echo "Flag desconocida: $1" >&2; exit 2 ;;
esac

failed=()

echo "Saladillo Vivo · gate de tests  ($(date '+%Y-%m-%d %H:%M'))"
echo "repo:   $REPO_ROOT"
echo "python: $PY"
echo "----------------------------------------------------------------------"

if [ "$run_python" = 1 ]; then
  echo
  echo "=== [1/3] Suite Python (pytest tests/) ==="
  if env -u PYTHONPATH "$PY" -m pytest tests/ -q --tb=short; then
    echo "[1] Python OK"
  else
    echo "[1] Python FALLO"
    failed+=("python")
  fi
fi

if [ "$run_frontend" = 1 ]; then
  echo
  echo "=== [2/3] Frontend (typecheck tsc + node --test) ==="
  if npm run test:frontend; then
    echo "[2] Frontend OK"
  else
    echo "[2] Frontend FALLO"
    failed+=("frontend")
  fi
fi

if [ "$run_build" = 1 ]; then
  echo
  echo "=== [3/3] Build (next build) ==="
  if npm run build; then
    echo "[3] Build OK"
  else
    echo "[3] Build FALLO"
    failed+=("build")
  fi
fi

if [ "$run_lint" = 1 ]; then
  echo
  echo "=== [info] Lint (eslint) — informativo, NO bloquea el gate ==="
  if npm run lint; then
    echo "[info] Lint OK"
  else
    echo "[info] Lint con errores preexistentes (no bloquea)"
  fi
fi

echo
echo "----------------------------------------------------------------------"
if [ "${#failed[@]}" -gt 0 ]; then
  echo "RESULTADO: FALLO — etapas rojas: ${failed[*]}"
  exit 1
fi
echo "RESULTADO: OK — gate verde"
exit 0
