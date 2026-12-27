#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo ">>> Execution du lot 1..."
bash "$DIR/lot1.sh"

echo ">>> Execution du lot 2..."
bash "$DIR/lot2.sh"

echo ">>> Execution du lot 3..."
bash "$DIR/lot3.sh"

echo ">>> Execution du lot 4..."
bash "$DIR/lot4.sh"

echo ">>> Execution du lot 4b..."
bash "$DIR/lot4b.sh"

echo ">>> Execution du lot 5..."
bash "$DIR/lot5.sh"

echo ">>> Execution du lot 6..."
bash "$DIR/lot6.sh"

echo ">>> Execution du lot 7..."
bash "$DIR/lot7.sh"

echo ">>> Execution du lot 8..."
bash "$DIR/lot8.sh"

echo ">>> Execution du lot 9..."
bash "$DIR/lot9.sh"

echo ">>> Execution du lot 10..."
bash "$DIR/lot10.sh"

echo ">>> Execution du lot 11..."
bash "$DIR/lot11.sh"

echo ">>> Execution du lot 12..."
bash "$DIR/lot12.sh"

echo ">>> Execution du lot 3 live (optionnel)..."
bash "$DIR/lot3_live.sh"

echo "=== TOUS LES LOTS D'ACCEPTANCE ONT REUSSI ==="
