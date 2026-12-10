#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

PYTHON_BIN=""
for cand in "$ROOT_DIR/.venv/Scripts/python.exe" "$ROOT_DIR/.venv/bin/python" python3 python; do
  if "$cand" -c "import sys, venv; sys.exit(0)" >/dev/null 2>&1; then
    PYTHON_BIN="$cand"
    break
  fi
done
if [[ -z "$PYTHON_BIN" ]]; then
  echo "[static_checks] Python (avec module venv) introuvable | FAIL"
  exit 1
fi

"$PYTHON_BIN" -m venv "$TMP_DIR/venv"
if [[ -x "$TMP_DIR/venv/bin/python" ]]; then
  VENV_PY="$TMP_DIR/venv/bin/python"
  RUFF_BIN="$TMP_DIR/venv/bin/ruff"
else
  VENV_PY="$TMP_DIR/venv/Scripts/python.exe"
  RUFF_BIN="$TMP_DIR/venv/Scripts/ruff.exe"
fi

"$VENV_PY" -m pip install -q ruff

echo ">>> Ruff version: $("$RUFF_BIN" --version)"

# 1. Contrôle strict (F821, F811 et erreurs de syntaxe) sur les 3 services actifs
"$RUFF_BIN" check --select F821,F811 \
  --exclude "app/modules/generator/generator_engine.py" \
  "$ROOT_DIR/backend/svc-iam" \
  "$ROOT_DIR/backend/svc-nocode-core" \
  "$ROOT_DIR/backend/svc-api-gateway"
echo "[static:active_services] F821/F811/syntax OK | PASS"

# 2. Mode rapport uniquement sur generator_engine.py
echo ">>> [report-only] generator_engine.py :"
"$RUFF_BIN" check --select F821,F811 \
  "$ROOT_DIR/backend/svc-nocode-core/app/modules/generator/generator_engine.py" || true

# 3. Auto-test F821
SELFTEST_FILE="$TMP_DIR/selftest_f821.py"
cat > "$SELFTEST_FILE" <<'EOF'
def broken_fn():
    return undefined_selftest_symbol + 1
EOF

set +e
SELFTEST_OUT="$("$RUFF_BIN" check --select F821,F811 "$SELFTEST_FILE" 2>&1)"
SELFTEST_RC=$?
set -e

if [[ "$SELFTEST_RC" -eq 0 ]] || ! printf '%s' "$SELFTEST_OUT" | grep -q "F821"; then
  echo "[static:selftest] FAIL: ruff n'a pas détecté F821 sur le fichier témoin (rc=$SELFTEST_RC)"
  echo "$SELFTEST_OUT"
  exit 1
fi
echo "[static:selftest] F821 bien détecté par ruff sur fichier témoin | PASS"

# 4. Garde-fou DOCKER_BUILDKIT=0 sur tous les scripts tests/acceptance/*.sh appelant docker compose up/build
check_buildkit_scripts() {
  local target_dir="$1"
  "$VENV_PY" - "$target_dir" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
missing = []
for sh in sorted(root.glob("*.sh")):
    txt = sh.read_text(encoding="utf-8", errors="replace")
    uses_compose_build = any(
        "docker compose" in line and not line.lstrip().startswith("#") and re.search(r"\b(up|build)\b", line)
        for line in txt.splitlines()
    )
    if uses_compose_build and "DOCKER_BUILDKIT=0" not in txt:
        missing.append(sh.name)
if missing:
    print(f"Scripts sans DOCKER_BUILDKIT=0: {missing}")
    sys.exit(1)
PY
}

check_buildkit_scripts "$ROOT_DIR/tests/acceptance"
echo "[static:buildkit_guard] Tous les scripts docker compose up/build définissent DOCKER_BUILDKIT=0 | PASS"

# Auto-test BuildKit guard
mkdir -p "$TMP_DIR/bad_scripts"
cat > "$TMP_DIR/bad_scripts/missing_buildkit.sh" <<'EOF'
#!/usr/bin/env bash
docker compose -f infra/docker-compose.v1.yml up -d --build
EOF
if check_buildkit_scripts "$TMP_DIR/bad_scripts" >/dev/null 2>&1; then
  echo "[static:buildkit_selftest] FAIL: script sans DOCKER_BUILDKIT=0 non détecté"
  exit 1
fi
echo "[static:buildkit_selftest] Script témoin sans DOCKER_BUILDKIT=0 détecté | PASS"

# 5. Validation permanente du catalogue de templates hors conteneur (sans variable d'env hôte)
CAT_PY="$PYTHON_BIN"
if ! "$CAT_PY" -c "import pydantic, pydantic_settings, sqlalchemy, greenlet, asyncpg" >/dev/null 2>&1; then
  "$VENV_PY" -m pip install -q pydantic pydantic-settings "sqlalchemy[asyncio]" asyncpg
  CAT_PY="$VENV_PY"
fi

env -i PATH="$PATH" HOME="${HOME:-}" SYSTEMROOT="${SYSTEMROOT:-}" \
  SECRET_KEY="static-check-ephemeral-secret-key-32-chars" \
  "$CAT_PY" - "$ROOT_DIR" "$TMP_DIR" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
tmp = pathlib.Path(sys.argv[2])
sys.path.insert(0, str(root / "backend" / "svc-nocode-core"))

from app.modules.templates.catalog import load_catalog

catalog = load_catalog()
assert len(catalog) == 3, f"Attendu 3 templates, trouvé {len(catalog)}"

# Auto-test : un template invalide doit échouer en nommant le fichier fautif
bad_dir = tmp / "bad_catalog"
bad_dir.mkdir(parents=True, exist_ok=True)
bad_file = bad_dir / "broken-tpl.json"
bad_file.write_text(json.dumps({
    "id": "broken-tpl",
    "name": "Broken",
    "description": "Invalid section test",
    "schema": {"tables": [{"name": "items", "fields": [{"name": "title", "type": "text"}]}]},
    "interface": {"pages": [{"name": "Home", "path": "/", "sections": [{"type": "carousel"}]}]},
}), encoding="utf-8")
try:
    load_catalog(bad_dir)
    raise AssertionError("Un template invalide a été accepté!")
except RuntimeError as exc:
    assert "broken-tpl.json" in str(exc), f"Nom du fichier absent de l'erreur: {exc}"

print(f"[static:templates_catalog] 3/3 templates valides ({sorted(catalog.keys())}) + rejet template invalide OK | PASS")
PY

# 6. Contrôle permanent anti-monkeypatch dans backend/ + auto-test
check_no_monkeypatch() {
  local target_dir="$1"
  "$VENV_PY" - "$target_dir" <<'PY'
import ast, pathlib, sys
root = pathlib.Path(sys.argv[1])
violations = []

for py_file in sorted(root.rglob("*.py")):
    src = py_file.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(src, filename=str(py_file))
    imported = set()
    classes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.ClassDef):
            classes.add(node.name)

    def root_name(expr):
        while isinstance(expr, ast.Attribute):
            expr = expr.value
        return expr.id if isinstance(expr, ast.Name) else None

    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for tgt in targets:
                if isinstance(tgt, ast.Attribute):
                    rn = root_name(tgt.value)
                    if rn and rn in (imported | classes):
                        violations.append(f"{py_file}:{node.lineno} assignment on imported/class '{rn}.{tgt.attr}'")
        elif isinstance(node, ast.Call):
            fn_name = None
            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr
            if fn_name == "patch":
                rn = root_name(node.func)
                if "unittest" in imported or "mock" in imported or (rn and rn in ("mock", "patch")):
                    violations.append(f"{py_file}:{node.lineno} unittest.mock.patch call")
            if isinstance(node.func, ast.Name) and node.func.id == "setattr" and node.args:
                rn = root_name(node.args[0])
                second_is_const = len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)
                if (rn and rn in (imported | classes)) or second_is_const:
                    violations.append(f"{py_file}:{node.lineno} suspicious setattr monkeypatch")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            txt = ast.get_source_segment(src, node) or ""
            if "unittest.mock" in txt or "monkeypatch" in txt:
                violations.append(f"{py_file}:{node.lineno} forbidden mock/monkeypatch import")

if violations:
    for v in violations:
        print("ANTI-MONKEYPATCH VIOLATION:", v)
    sys.exit(1)
PY
}

for svc_dir in "$ROOT_DIR/backend/svc-iam" "$ROOT_DIR/backend/svc-nocode-core" "$ROOT_DIR/backend/svc-api-gateway"; do
  check_no_monkeypatch "$svc_dir"
done
echo "[static:anti_monkeypatch] 0 monkeypatch/patch dans backend/ | PASS"

# Auto-test anti-monkeypatch
mkdir -p "$TMP_DIR/bad_mp"
cat > "$TMP_DIR/bad_mp/bad_patch.py" <<'EOF'
from app.modules.generator.generator_engine import GeneratorEngine
GeneratorEngine._generate_react_page = lambda *args, **kwargs: ""
EOF
if check_no_monkeypatch "$TMP_DIR/bad_mp" >/dev/null 2>&1; then
  echo "[static:anti_monkeypatch_selftest] FAIL: monkeypatch témoin non détecté"
  exit 1
fi
echo "[static:anti_monkeypatch_selftest] Monkeypatch témoin détecté | PASS"

# 7. Zéro dangerouslySetInnerHTML dans web_runtime/src + auto-test
check_no_dangerous_html() {
  local target_dir="$1"
  "$VENV_PY" - "$target_dir" <<'PY'
import pathlib, sys
root = pathlib.Path(sys.argv[1])
hits = []
for f in sorted(root.rglob("*")):
    if f.is_file() and f.suffix in {".js", ".jsx", ".ts", ".tsx"}:
        if "dangerouslySetInnerHTML" in f.read_text(encoding="utf-8", errors="replace"):
            hits.append(str(f))
if hits:
    print(f"dangerouslySetInnerHTML détecté: {hits}")
    sys.exit(1)
PY
}

WEB_RT_DIR="$ROOT_DIR/backend/svc-nocode-core/app/modules/generator/web_runtime"
check_no_dangerous_html "$WEB_RT_DIR/src"
echo "[static:no_dangerous_html] 0 dangerouslySetInnerHTML dans web_runtime/src | PASS"

mkdir -p "$TMP_DIR/bad_jsx"
cat > "$TMP_DIR/bad_jsx/Bad.jsx" <<'EOF'
export default function Bad() { return <div dangerouslySetInnerHTML={{__html: "x"}} />; }
EOF
if check_no_dangerous_html "$TMP_DIR/bad_jsx" >/dev/null 2>&1; then
  echo "[static:no_dangerous_html_selftest] FAIL: dangerouslySetInnerHTML témoin non détecté"
  exit 1
fi
echo "[static:no_dangerous_html_selftest] dangerouslySetInnerHTML témoin détecté | PASS"

# 8. Présence de backend/svc-nocode-core/.dockerignore contenant node_modules + auto-test
check_dockerignore() {
  local target_file="$1"
  "$VENV_PY" - "$target_file" <<'PY'
import pathlib, sys
p = pathlib.Path(sys.argv[1])
if not p.is_file():
    print(f"Fichier absent: {p}")
    sys.exit(1)
lines = [l.strip() for l in p.read_text(encoding="utf-8", errors="replace").splitlines()]
if not any("node_modules" in l and not l.startswith("#") for l in lines):
    print(f"node_modules absent de {p}")
    sys.exit(1)
PY
}

check_dockerignore "$ROOT_DIR/backend/svc-nocode-core/.dockerignore"
echo "[static:dockerignore] backend/svc-nocode-core/.dockerignore contient node_modules | PASS"

printf 'dist\n' > "$TMP_DIR/bad.dockerignore"
if check_dockerignore "$TMP_DIR/bad.dockerignore" >/dev/null 2>&1; then
  echo "[static:dockerignore_selftest] FAIL: .dockerignore sans node_modules non détecté"
  exit 1
fi
echo "[static:dockerignore_selftest] .dockerignore témoin sans node_modules détecté | PASS"

# 9. Aucun ^ ni ~ dans web_runtime/package.json (dependencies / devDependencies) + auto-test
check_exact_npm_versions() {
  local pkg_file="$1"
  "$VENV_PY" - "$pkg_file" <<'PY'
import json, pathlib, sys
data = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
bad = []
for sec in ("dependencies", "devDependencies"):
    for name, ver in (data.get(sec) or {}).items():
        if "^" in str(ver) or "~" in str(ver):
            bad.append(f"{sec}.{name}={ver}")
if bad:
    print(f"Plages non exactes détectées: {bad}")
    sys.exit(1)
PY
}

check_exact_npm_versions "$WEB_RT_DIR/package.json"
echo "[static:exact_npm_versions] Versions exactes (sans ^ ni ~) dans web_runtime/package.json | PASS"

cat > "$TMP_DIR/bad_package.json" <<'EOF'
{"dependencies":{"react":"^19.3.1"},"devDependencies":{"vite":"~8.3.8"}}
EOF
if check_exact_npm_versions "$TMP_DIR/bad_package.json" >/dev/null 2>&1; then
  echo "[static:exact_npm_versions_selftest] FAIL: versions ^/~ témoins non détectées"
  exit 1
fi
echo "[static:exact_npm_versions_selftest] Versions ^/~ témoins détectées | PASS"

# 10. Aucun "test-token" ni allow_origins=["*"] dans generator_engine.py + auto-tests
check_generator_security() {
  local target_file="$1"
  "$VENV_PY" - "$target_file" <<'PY'
import pathlib, re, sys
txt = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
errors = []
if "test-token" in txt:
    errors.append("test-token détecté")
if re.search(r'allow_origins\s*=\s*\[\s*["\']\*["\']\s*\]', txt):
    errors.append("CORS allow_origins=['*'] détecté")
if errors:
    print("; ".join(errors))
    sys.exit(1)
PY
}

GEN_ENGINE="$ROOT_DIR/backend/svc-nocode-core/app/modules/generator/generator_engine.py"
check_generator_security "$GEN_ENGINE"
echo "[static:generator_security] 0 test-token et 0 allow_origins=['*'] dans generator_engine.py | PASS"

printf 'x = "test-token"\n' > "$TMP_DIR/bad_gen_token.py"
if check_generator_security "$TMP_DIR/bad_gen_token.py" >/dev/null 2>&1; then
  echo "[static:generator_security_selftest_token] FAIL: test-token témoin non détecté"
  exit 1
fi
printf 'allow_origins=["*"]\n' > "$TMP_DIR/bad_gen_cors.py"
if check_generator_security "$TMP_DIR/bad_gen_cors.py" >/dev/null 2>&1; then
  echo "[static:generator_security_selftest_cors] FAIL: CORS * témoin non détecté"
  exit 1
fi
echo "[static:generator_security_selftest] test-token et CORS * témoins détectés | PASS"

# 11. safe_identifier est le seul chemin d'écriture des noms dans la génération backend + auto-test
check_safe_identifier_only() {
  local target_file="$1"
  "$VENV_PY" - "$target_file" <<'PY'
import ast, pathlib, sys
src = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
tree = ast.parse(src)
target_methods = {"_generate_models", "_generate_schemas", "_generate_routes", "_generate_main"}
found_methods = set()
violations = []

for node in ast.walk(tree):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in target_methods:
        found_methods.add(node.name)
        uses_safe_id = False
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "safe_identifier":
                uses_safe_id = True
            if isinstance(sub, ast.JoinedStr):
                for val in sub.values:
                    if isinstance(val, ast.FormattedValue):
                        seg = ast.get_source_segment(src, val.value) or ""
                        if "table.name" in seg or "field.name" in seg:
                            violations.append(f"{node.name}:{val.lineno} interpolation directe '{seg}' sans safe_identifier")
        if not uses_safe_id:
            violations.append(f"{node.name} n'appelle pas safe_identifier")

missing = target_methods - found_methods
if missing:
    violations.append(f"méthodes manquantes: {sorted(missing)}")
if violations:
    for v in violations:
        print("SAFE_IDENTIFIER VIOLATION:", v)
    sys.exit(1)
PY
}

check_safe_identifier_only "$GEN_ENGINE"
echo "[static:safe_identifier_only] safe_identifier est le seul chemin d'écriture des noms backend | PASS"

cat > "$TMP_DIR/bad_gen_names.py" <<'EOF'
class G:
    def _generate_models(self, table): return f"class {table.name}: pass"
    def _generate_schemas(self, table): return safe_identifier(table.name, "table")
    def _generate_routes(self, table): return safe_identifier(table.name, "table")
    def _generate_main(self, table): return safe_identifier(table.name, "table")
EOF
if check_safe_identifier_only "$TMP_DIR/bad_gen_names.py" >/dev/null 2>&1; then
  echo "[static:safe_identifier_selftest] FAIL: interpolation directe table.name non détectée"
  exit 1
fi
echo "[static:safe_identifier_selftest] Interpolation directe table.name témoin détectée | PASS"

# 12. Aucun appel fetch hors api.js dans web_runtime/src (hors fichiers *.test.*) + auto-test
check_no_fetch_outside_api() {
  local target_dir="$1"
  "$VENV_PY" - "$target_dir" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
hits = []
for f in sorted(root.rglob("*")):
    if not f.is_file() or f.suffix not in {".js", ".jsx", ".ts", ".tsx"}:
        continue
    if f.name == "api.js" or ".test." in f.name:
        continue
    txt = f.read_text(encoding="utf-8", errors="replace")
    if re.search(r"\bfetch\s*\(", txt):
        hits.append(str(f))
if hits:
    print(f"Appel fetch() hors api.js détecté: {hits}")
    sys.exit(1)
PY
}

check_no_fetch_outside_api "$WEB_RT_DIR/src"
echo "[static:no_fetch_outside_api] 0 appel fetch() hors api.js dans web_runtime/src | PASS"

mkdir -p "$TMP_DIR/bad_fetch"
cat > "$TMP_DIR/bad_fetch/Comp.jsx" <<'EOF'
export function Comp() { return fetch('/api/items'); }
EOF
if check_no_fetch_outside_api "$TMP_DIR/bad_fetch" >/dev/null 2>&1; then
  echo "[static:no_fetch_outside_api_selftest] FAIL: fetch() témoin hors api.js non détecté"
  exit 1
fi
echo "[static:no_fetch_outside_api_selftest] fetch() témoin hors api.js détecté | PASS"

# 13. Aucun console.log/warn/error de jeton ou mot de passe, ni localStorage dans web_runtime/src + auto-test
check_no_secret_logs_or_localstorage() {
  local target_dir="$1"
  "$VENV_PY" - "$target_dir" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
hits = []
for f in sorted(root.rglob("*")):
    if not f.is_file() or f.suffix not in {".js", ".jsx", ".ts", ".tsx"}:
        continue
    if ".test." in f.name:
        continue
    txt = f.read_text(encoding="utf-8", errors="replace")
    if "localStorage" in txt:
        hits.append(f"{f}: localStorage interdit")
    for idx, line in enumerate(txt.splitlines(), start=1):
        if re.search(r"console\.(log|info|debug|warn|error)\s*\([^)]*(token|password|passwd|secret)", line, re.IGNORECASE):
            hits.append(f"{f}:{idx}: console log sensible")
if hits:
    print("; ".join(hits))
    sys.exit(1)
PY
}

check_no_secret_logs_or_localstorage "$WEB_RT_DIR/src"
echo "[static:no_secret_logs_localstorage] 0 console.log(token/password) et 0 localStorage dans web_runtime/src | PASS"

mkdir -p "$TMP_DIR/bad_secret_log"
cat > "$TMP_DIR/bad_secret_log/Leak.js" <<'EOF'
export function leak(token) { console.log("jwt", token); }
EOF
if check_no_secret_logs_or_localstorage "$TMP_DIR/bad_secret_log" >/dev/null 2>&1; then
  echo "[static:no_secret_logs_selftest] FAIL: console.log(token) témoin non détecté"
  exit 1
fi
echo "[static:no_secret_logs_selftest] console.log(token) témoin détecté | PASS"

# 14. Aucun stockage /tmp pour archives ou previews + aucune valeur par défaut de secret dans le compose généré (+ auto-tests)
check_storage_and_compose() {
  local gen_file="$1"
  local prev_file="$2"
  local stor_file="$3"
  "$VENV_PY" - "$gen_file" "$prev_file" "$stor_file" <<'PY'
import pathlib, re, sys
gen_txt = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
prev_txt = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8", errors="replace")
stor_txt = pathlib.Path(sys.argv[3]).read_text(encoding="utf-8", errors="replace")
errors = []
for name, txt in (("generator_engine.py", gen_txt), ("preview_renderer.py", prev_txt), ("storage.py", stor_txt)):
    if "gettempdir" in txt or "mkdtemp" in txt or '"/tmp' in txt or "'/tmp" in txt:
        errors.append(f"{name}: chemin /tmp ou tempfile interdit")
if re.search(r"SECRET_KEY:-\S+", gen_txt) or re.search(r"POSTGRES_PASSWORD:-\S+", gen_txt):
    errors.append("generator_engine.py: valeur par défaut interdite pour SECRET_KEY ou POSTGRES_PASSWORD")
if errors:
    print("; ".join(errors))
    sys.exit(1)
PY
}

PREV_FILE="$ROOT_DIR/backend/svc-nocode-core/app/modules/generator/preview_renderer.py"
STOR_FILE="$ROOT_DIR/backend/svc-nocode-core/app/core/storage.py"
check_storage_and_compose "$GEN_ENGINE" "$PREV_FILE" "$STOR_FILE"
echo "[static:storage_and_compose] 0 /tmp pour archives/previews et 0 secret par défaut dans compose | PASS"

printf 'x = tempfile.gettempdir()\n' > "$TMP_DIR/bad_tmp.py"
printf 'SECRET_KEY: ${SECRET_KEY:-default}\n' > "$TMP_DIR/bad_sec.py"
if check_storage_and_compose "$TMP_DIR/bad_sec.py" "$PREV_FILE" "$STOR_FILE" >/dev/null 2>&1; then
  echo "[static:storage_and_compose_selftest_sec] FAIL: SECRET_KEY:-default témoin non détecté"
  exit 1
fi
if check_storage_and_compose "$GEN_ENGINE" "$TMP_DIR/bad_tmp.py" "$STOR_FILE" >/dev/null 2>&1; then
  echo "[static:storage_and_compose_selftest_tmp] FAIL: gettempdir témoin non détecté"
  exit 1
fi
echo "[static:storage_and_compose_selftest] /tmp et SECRET_KEY:-default témoins détectés | PASS"

# 15. Tests unitaires de normalize_identifier (>= 12 cas : accents, majuscules, espaces, tirets, emoji, chiffre initial, mot réservé, vide, collision, 63 et 64 caractères, déjà valide)
env -i PATH="$PATH" HOME="${HOME:-}" SYSTEMROOT="${SYSTEMROOT:-}" \
  SECRET_KEY="static-check-ephemeral-secret-key-32-chars" \
  "$CAT_PY" - "$ROOT_DIR" <<'PY'
import sys
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root / "backend" / "svc-nocode-core"))

from app.modules.ai.validation import ValidatedSchemaOutput, normalize_identifier

# 1. Accents
assert normalize_identifier("Vêtements", "table") == "vetements"
# 2. Majuscules
assert normalize_identifier("CLIENTS", "table") == "clients"
# 3. Espaces
assert normalize_identifier("date de dépôt", "field") == "date_de_depot"
# 4. Tirets et underscores multiples
assert normalize_identifier("sous--catégorie___principale", "field") == "sous_categorie_principale"
# 5. Emoji & ponctuation supprimés
assert normalize_identifier("Prix 💰 TTC!", "field") == "prix_ttc"
# 6. Chiffre en tête (table -> t_, field -> f_)
assert normalize_identifier("2026 commandes", "table") == "t_2026_commandes"
assert normalize_identifier("3ème niveau", "field") == "f_3eme_niveau"
# 7. Déjà valide inchangé
assert normalize_identifier("montant_total", "field") == "montant_total"
# 8. Exactement 63 caractères -> accepté
ok_63 = "a" * 63
assert normalize_identifier(ok_63, "field") == ok_63
# 9. 64 caractères -> rejeté
try:
    normalize_identifier("a" * 64, "field")
    raise AssertionError("64 chars aurait dû échouer")
except ValueError:
    pass
# 10. Mot réservé (table et champ) -> rejeté
for bad, kind in (("users", "table"), ("auth", "table"), ("id", "field"), ("created_at", "field"), ("select", "field")):
    try:
        normalize_identifier(bad, kind)
        raise AssertionError(f"{bad} ({kind}) aurait dû échouer")
    except ValueError:
        pass
# 11. Vide après normalisation -> rejeté
for empty in ("", "   ", "!!!", "🚀✨"):
    try:
        normalize_identifier(empty, "field")
        raise AssertionError(f"{empty!r} aurait dû échouer")
    except ValueError:
        pass
# 12. Collision après normalisation -> rejetée avec les deux noms d'origine cités
try:
    ValidatedSchemaOutput.model_validate(
        {
            "tables": [
                {
                    "name": "Articles",
                    "fields": [
                        {"name": "Café", "type": "text", "required": True},
                        {"name": "Cafe", "type": "text", "required": False},
                    ],
                }
            ]
        }
    )
    raise AssertionError("Collision Café/Cafe aurait dû échouer")
except Exception as exc:
    msg = str(exc)
    assert "Café" in msg and "Cafe" in msg, f"Message collision incomplet: {msg}"

# 13. Relation_key accepte 'id' et normalise les clés accentuées
assert normalize_identifier("id", "relation_key") == "id"
assert normalize_identifier("Client ID", "relation_key") == "client_id"

# 14. Conservation du libellé d'origine dans display_name / label
out = ValidatedSchemaOutput.model_validate(
    {
        "tables": [
            {
                "name": "Vêtements",
                "fields": [{"name": "date de dépôt", "type": "date", "required": True}],
            }
        ]
    }
)
assert out.tables[0].name == "vetements"
assert out.tables[0].display_name == "Vêtements"
assert out.tables[0].fields[0].name == "date_de_depot"
assert out.tables[0].fields[0].label == "date de dépôt"
PY
echo "[static:normalize_identifier_unit] 14 cas unitaires normalize_identifier + collisions | PASS"

echo "=== RESULTAT STATIC_CHECKS: 100% PASS ==="
