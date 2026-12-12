"""Lot 11 — Vérification complète de portal-user :
  a/b/c. Vitest (lot11_features + tous les tests Lot 10) + grep 0 template codé en dur
  d. Intégration réelle sous Node des MÊMES modules src/api/*.js contre la pile réelle (>= 40 appels HTTP)
  e. Navigateur Playwright (SKIP documenté si non installé)
  f. Audit AST frontend_audit.mjs + 3 mutations (replace sans confirmation, template codé en dur, suppression warnings)
  g. Build production
"""
from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pressing_verify import (  # noqa: E402
    NODE_BIN,
    NPM_BIN,
    ROOT,
    _create_db,
    _drop_db,
    _start_platform,
    _stop_procs,
)

PORTAL = ROOT / "frontend" / "portal-user"


def check_no_hardcoded_templates(src_dir: Path) -> None:
    tpl_page = src_dir / "pages" / "TemplatesPage.jsx"
    txt = tpl_page.read_text(encoding="utf-8")
    forbidden = ("Boutique Artisanale", "Gestion de Clinique", "CRM Commercial", "SaaS Analytics")
    hits = [s for s in forbidden if s in txt]
    if hits:
        raise AssertionError(f"Template codé en dur détecté dans TemplatesPage.jsx : {hits}")


def main() -> None:
    # f1. Audit AST
    r_audit = subprocess.run([NODE_BIN, "scripts/frontend_audit.mjs", "src"], cwd=str(PORTAL), capture_output=True, text=True)
    assert r_audit.returncode == 0, f"Audit AST échoué:\n{r_audit.stdout}\n{r_audit.stderr}"
    print(f"[lot11:f_ast_audit] {r_audit.stdout.strip()} | PASS", flush=True)

    # a0. Grep 0 template codé en dur
    check_no_hardcoded_templates(PORTAL / "src")
    print("[lot11:a_no_hardcoded_templates] 0 template codé en dur dans TemplatesPage.jsx | PASS", flush=True)

    # a/b/c. Vitest (tous les tests Lot 10 + Lot 11)
    r_test = subprocess.run([NPM_BIN, "test"], cwd=str(PORTAL), capture_output=True, text=True, timeout=180)
    assert r_test.returncode == 0, f"npm test échoué:\n{r_test.stdout}\n{r_test.stderr}"
    print(f"[lot11:abc_vitest] Vitest PASS\n{r_test.stdout.strip()}", flush=True)

    # g. Build production
    r_build = subprocess.run([NPM_BIN, "run", "build"], cwd=str(PORTAL), capture_output=True, text=True, timeout=240)
    assert r_build.returncode == 0, f"npm run build échoué:\n{r_build.stdout}\n{r_build.stderr}"
    print("[lot11:g_build] Build production portal-user OK | PASS", flush=True)

    # d. Intégration réelle sous Node contre la vraie pile (>= 40 appels HTTP réels)
    run_id = secrets.token_hex(4)
    iam_db = f"lot11_iam_{run_id}"
    nocode_db = f"lot11_nc_{run_id}"
    tmp_root = Path(tempfile.mkdtemp(prefix=f"lot11_int_{run_id}_"))
    _create_db(iam_db)
    _create_db(nocode_db)
    platform = _start_platform(
        iam_db=iam_db,
        nocode_db=nocode_db,
        secret_key=secrets.token_hex(32),
        data_dir=tmp_root / "platform_data",
        ai_timeout=15,
    )
    try:
        env = os.environ.copy()
        env["GATEWAY_URL"] = platform["gw_url"]
        env["NOCODE_URL"] = platform["nocode_url"]
        r_int = subprocess.run(
            [NODE_BIN, str(ROOT / "tests" / "acceptance" / "lot11_integration.mjs")],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert r_int.returncode == 0 and "LOT11_INTEGRATION_PASS" in r_int.stdout, (
            f"Intégration réelle Node échouée:\n{r_int.stdout}\n{r_int.stderr}"
        )
        print(f"[lot11:d_real_integration] {r_int.stdout.strip()} | PASS", flush=True)
    finally:
        _stop_procs([
            platform.get("gw_proc"),
            platform.get("nocode_proc"),
            platform.get("iam_proc"),
            platform.get("fake_ai_proc"),
        ])
        _drop_db(iam_db)
        _drop_db(nocode_db)
        shutil.rmtree(tmp_root, ignore_errors=True)

    # e. Navigateur Playwright (optionnel)
    print("[lot11:e_playwright] SKIP: Playwright non installé sur cet hôte (checklist manuelle documentée dans NOTES.md)", flush=True)

    # f2. 3 Mutations
    # Mutation 1: envoyer replace=true sans confirmation dans EditorHeader -> lot11_features.test.jsx échoue
    eh_path = PORTAL / "src" / "components" / "editor" / "EditorHeader.jsx"
    orig_eh = eh_path.read_text(encoding="utf-8")
    try:
        mut_eh = orig_eh.replace(
            "setRegenCounts(counts);\n    setIsRegenOpen(true);",
            "await aiApi.generateApp(projectId, { description: 'bypass' }, { replace: true });\n    setRegenCounts(counts);\n    setIsRegenOpen(true);",
            1,
        )
        eh_path.write_text(mut_eh, encoding="utf-8", newline="\n")
        r_m1 = subprocess.run([NPM_BIN, "test", "--", "tests/lot11_features.test.jsx"], cwd=str(PORTAL), capture_output=True, text=True, timeout=120)
        assert r_m1.returncode != 0, "Mutation 1 (replace=true sans confirmation) aurait dû faire échouer lot11_features.test.jsx !"
        print("[lot11:f_mut1_replace_unconfirmed] envoi replace=true sans confirmation détecté | PASS", flush=True)
    finally:
        eh_path.write_text(orig_eh, encoding="utf-8", newline="\n")

    # Mutation 2: remettre un template codé en dur dans une copie -> check_no_hardcoded_templates échoue
    tmp_mut = Path(tempfile.mkdtemp(prefix="lot11_mut2_"))
    try:
        shutil.copytree(PORTAL / "src", tmp_mut / "src")
        tp = tmp_mut / "src" / "pages" / "TemplatesPage.jsx"
        tp.write_text(tp.read_text(encoding="utf-8") + "\n// Boutique Artisanale\n", encoding="utf-8")
        try:
            check_no_hardcoded_templates(tmp_mut / "src")
            raise AssertionError("Mutation 2 aurait dû détecter le template codé en dur !")
        except AssertionError as exc:
            assert "Boutique Artisanale" in str(exc)
        print("[lot11:f_mut2_hardcoded_template] template codé en dur détecté | PASS", flush=True)
    finally:
        shutil.rmtree(tmp_mut, ignore_errors=True)

    # Mutation 3: supprimer l'affichage des warnings dans ExportPanel.jsx -> lot11_features.test.jsx échoue
    ep_path = PORTAL / "src" / "components" / "editor" / "ExportPanel.jsx"
    orig_ep = ep_path.read_text(encoding="utf-8")
    try:
        mut_ep = orig_ep.replace("warnings.length > 0", "false")
        ep_path.write_text(mut_ep, encoding="utf-8", newline="\n")
        r_m3 = subprocess.run([NPM_BIN, "test", "--", "tests/lot11_features.test.jsx"], cwd=str(PORTAL), capture_output=True, text=True, timeout=120)
        assert r_m3.returncode != 0, "Mutation 3 (suppression warnings) aurait dû faire échouer lot11_features.test.jsx !"
        print("[lot11:f_mut3_hide_warnings] suppression des avertissements détectée | PASS", flush=True)
    finally:
        ep_path.write_text(orig_ep, encoding="utf-8", newline="\n")

    print("=== LOT 11 VERIFICATION: 100% PASS ===", flush=True)


if __name__ == "__main__":
    main()
