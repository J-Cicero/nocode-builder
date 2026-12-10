"""Lot 9 Partie 4 — Tests de robustesse, concurrence, normalisation et mutations.

Exécute sur une pile réelle (PostgreSQL 17, svc-iam, svc-nocode-core, svc-api-gateway, fake_ai.py) :
  - Scénario Pressing de l'Étoile (2 fois sur la même pile pour prouver la répétabilité f)
  - a: normalisation (accented_names, colliding_names, empty_name, reserved_id_field)
  - b: coupure en vol de svc-nocode-core pendant generate-app -> 502/503/504, redémarrage, état intact
  - c: 2 generate-app concurrents répétés 10x -> au plus 1 succès, l'autre 409, pas de doublon (mesure honnête)
  - d: 2 exports concurrents -> 2 archives valides distinctes, aucune corruption
  - e: descriptions extrêmes (vide -> 422, 20 000 chars -> 422/413/200 documenté, contrôles+emoji -> pas 500)
  - g: nettoyage complet
  - h: 2 mutations (désactivation échappement frontend -> échoue ; désactivation HAS_CHILDREN backend -> échoue)
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pressing_verify import (  # noqa: E402
    NODE_BIN,
    NPM_BIN,
    PG_HOST,
    PG_PASS,
    PG_PORT,
    PG_USER,
    ROOT,
    VENV_PY,
    HttpClient,
    _create_db,
    _drop_db,
    _free_port,
    _start_exported_backend,
    _start_platform,
    _stop_procs,
    _wait_health,
    run_pressing_scenario,
)


def _register_and_login(gw: HttpClient, prefix: str) -> tuple[str, str]:
    uid = secrets.token_hex(4)
    email = f"{prefix}_{uid}@example.com"
    pwd = f"Lot9Pass!{uid}"
    st, body, _ = gw.request(
        "POST",
        "/api/iam/auth/register",
        body={"email": email, "password": pwd, "name": prefix, "surname": "Lot9"},
    )
    assert st in (200, 201), f"register failed: {st} {body}"
    st, body, _ = gw.request("POST", "/api/iam/auth/login", body={"email": email, "password": pwd})
    assert st == 200 and body.get("access_token"), f"login failed: {st} {body}"
    return email, body["access_token"]


def _create_project(gw: HttpClient, token: str, nom: str) -> str:
    st, proj, _ = gw.request("POST", "/api/nocode/api/projects/", body={"name": nom, "description": "test lot9"}, token=token)
    assert st in (200, 201), f"create project failed: {st} {proj}"
    return proj["tracking_id"]


def main() -> None:
    run_id = secrets.token_hex(4)
    iam_db = f"lot9_suite_iam_{run_id}"
    nocode_db = f"lot9_suite_nc_{run_id}"
    mut_db = f"lot9_mut_exp_{run_id}"
    tmp_root = Path(tempfile.mkdtemp(prefix=f"lot9_suite_{run_id}_"))
    findings: list[str] = []
    extra_procs: list[subprocess.Popen | None] = []

    _create_db(iam_db)
    _create_db(nocode_db)
    platform = _start_platform(
        iam_db=iam_db,
        nocode_db=nocode_db,
        secret_key=secrets.token_hex(32),
        data_dir=tmp_root / "platform_data",
        ai_timeout=10,
    )

    try:
        gw = HttpClient(platform["gw_url"])
        _, tok = _register_and_login(gw, "lot9_main")

        # ------------------------------------------------------------------
        # f + Pressing scenario (run twice on the SAME stack for repeatability)
        # ------------------------------------------------------------------
        s1 = run_pressing_scenario(platform=platform, write_report=True)
        print(f"[lot9:pressing_run1] durée={s1['total_duration_s']}s zip={s1['zip_size_bytes']}B | PASS", flush=True)
        s2 = run_pressing_scenario(platform=platform, write_report=False)
        print(f"[lot9:f_repeatability] 2e exécution sur la même pile réussie (durée={s2['total_duration_s']}s) | PASS", flush=True)

        # ------------------------------------------------------------------
        # a. Normalisation des noms IA
        # ------------------------------------------------------------------
        p_acc = _create_project(gw, tok, "Test Accents")
        st, body, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{p_acc}/generate-schema",
            body={"description": "Test [[MODE:accented_names]]"},
            token=tok,
        )
        assert st in (200, 201), f"a.accented_names failed: {st} {body}"
        st, sch, _ = gw.request("GET", f"/api/nocode/api/schema/projects/{p_acc}", token=tok)
        assert st == 200
        tbl_map = {t["name"]: t for t in sch["tables"]}
        assert "vetements" in tbl_map and "clients" in tbl_map, f"Tables non normalisées: {list(tbl_map)}"
        assert tbl_map["vetements"]["display_name"] == "Vêtements", f"display_name perdu: {tbl_map['vetements']}"
        v_fields = {f["name"] for f in tbl_map["vetements"]["fields"]}
        assert {"date_de_depot", "total_ttc", "f_3eme_niveau"}.issubset(v_fields), f"Champs non normalisés: {v_fields}"
        print(f"[lot9:a_accented] tables={sorted(tbl_map)} fields={sorted(v_fields)} | PASS", flush=True)

        p_col = _create_project(gw, tok, "Test Collisions")
        st, body, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{p_col}/generate-schema",
            body={"description": "Test [[MODE:colliding_names]]"},
            token=tok,
        )
        assert st == 502 and body.get("code") == "AI_INVALID_OUTPUT", f"a.colliding_names expected 502: {st} {body}"
        detail_txt = json.dumps(body, ensure_ascii=False)
        assert "Café" in detail_txt and "Cafe" in detail_txt, f"Les deux noms en collision absents: {detail_txt}"
        print("[lot9:a_colliding] 502 AI_INVALID_OUTPUT citant Café et Cafe | PASS", flush=True)

        p_emp = _create_project(gw, tok, "Test Empty Name")
        st, body, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{p_emp}/generate-schema",
            body={"description": "Test [[MODE:empty_name]]"},
            token=tok,
        )
        assert st == 502 and body.get("code") == "AI_INVALID_OUTPUT", f"a.empty_name expected 502: {st} {body}"
        print("[lot9:a_empty_name] 502 AI_INVALID_OUTPUT sur nom '!!!' | PASS", flush=True)

        p_res = _create_project(gw, tok, "Test Reserved ID")
        st, body, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{p_res}/generate-schema",
            body={"description": "Test [[MODE:reserved_id_field]]"},
            token=tok,
        )
        assert st == 502 and body.get("code") == "AI_INVALID_OUTPUT", f"a.reserved_id_field expected 502: {st} {body}"
        print(f"[lot9:a_reserved_id] champ IA 'id'/'created_at' rejeté en 502 AI_INVALID_OUTPUT (code={body.get('code')}) | PASS", flush=True)

        # ------------------------------------------------------------------
        # b. Coupure en vol de svc-nocode-core pendant generate-app
        # ------------------------------------------------------------------
        p_mid = _create_project(gw, tok, "Test Midflight")
        # First populate valid state
        st, _, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{p_mid}/generate-app",
            body={"description": "Init [[FIXTURE:pressing]]"},
            token=tok,
            timeout=60.0,
        )
        assert st in (200, 201)
        st, sch_before, _ = gw.request("GET", f"/api/nocode/api/schema/projects/{p_mid}", token=tok)
        before_tbl_count = len(sch_before["tables"])

        # Launch slow replace=true and kill svc-nocode-core mid-flight
        mid_result: dict[str, Any] = {}

        def _call_slow() -> None:
            try:
                c = HttpClient(platform["gw_url"])
                st_m, body_m, _ = c.request(
                    "POST",
                    f"/api/nocode/api/ai/projects/{p_mid}/generate-app?replace=true",
                    body={"description": "Slow crash [[MODE:slow]]"},
                    token=tok,
                    timeout=30.0,
                )
                mid_result["status"] = st_m
                mid_result["body"] = body_m
            except Exception as exc:
                mid_result["error"] = str(exc)

        th = threading.Thread(target=_call_slow)
        th.start()
        time.sleep(1.5)
        _stop_procs([platform["nocode_proc"]])
        th.join(timeout=20.0)
        mid_st = mid_result.get("status")
        assert mid_st in (502, 503, 504), f"Coupure en vol attendait 502/503/504, obtenu: {mid_result}"

        # Restart svc-nocode-core
        new_nc = subprocess.Popen(
            [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(platform["nocode_port"])],
            cwd=str(ROOT / "backend" / "svc-nocode-core"),
            env=platform["nocode_env"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        platform["nocode_proc"] = new_nc
        _wait_health(f"{platform['nocode_url']}/health", timeout=45.0, proc=new_nc)
        st, sch_after, _ = gw.request("GET", f"/api/nocode/api/schema/projects/{p_mid}", token=tok)
        assert st == 200 and len(sch_after["tables"]) == before_tbl_count, "État altéré après coupure en vol"
        print(f"[lot9:b_midflight] coupure en vol -> HTTP {mid_st}, après redémarrage {len(sch_after['tables'])} tables intactes | PASS", flush=True)

        # ------------------------------------------------------------------
        # c. Concurrence generate-app (2 appels parallèles, répétés 10x)
        # ------------------------------------------------------------------
        conc_anomalies = 0
        conc_summary = []
        for idx in range(10):
            p_c = _create_project(gw, tok, f"Test Conc {idx}")

            def _gen_call() -> int:
                c = HttpClient(platform["gw_url"])
                st_c, _, _ = c.request(
                    "POST",
                    f"/api/nocode/api/ai/projects/{p_c}/generate-app",
                    body={"description": f"Run {idx} [[FIXTURE:pressing]]"},
                    token=tok,
                    timeout=60.0,
                )
                return st_c

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_gen_call)
                f2 = pool.submit(_gen_call)
                codes = sorted([f1.result(), f2.result()])

            st_s, sch_c, _ = gw.request("GET", f"/api/nocode/api/schema/projects/{p_c}", token=tok)
            tbl_cnt = len(sch_c.get("tables", [])) if st_s == 200 and isinstance(sch_c, dict) else -1
            conc_summary.append((idx, codes, tbl_cnt))
            if codes not in ([200, 409], [201, 409]) or tbl_cnt != 4:
                conc_anomalies += 1

        if conc_anomalies > 0:
            msg = (
                f"DÉFAUT HORS PÉRIMÈTRE (non corrigé selon règle Lot 9) — Concurrence generate-app : "
                f"{conc_anomalies}/10 itérations avec race condition (codes/tables={conc_summary[:3]}...). "
                f"Fichier suspect : backend/svc-nocode-core/app/modules/ai/service.py (_ensure_replaceable sans verrou FOR UPDATE / contrainte unique project_id)."
            )
            findings.append(msg)
            print(f"[lot9:c_concurrent_generate] ANOMALIE MESURÉE ({conc_anomalies}/10) : {msg}", flush=True)
        else:
            print("[lot9:c_concurrent_generate] 10/10 itérations propres ([200/201, 409], 4 tables sans doublon) | PASS", flush=True)

        # ------------------------------------------------------------------
        # d. Concurrence exports (2 POST /generator parallèles)
        # ------------------------------------------------------------------
        p_exp = _create_project(gw, tok, "Test Conc Export")
        st, _, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{p_exp}/generate-app",
            body={"description": "Init export [[FIXTURE:pressing]]"},
            token=tok,
            timeout=60.0,
        )
        assert st in (200, 201)

        def _exp_call() -> tuple[int, str, bytes]:
            c = HttpClient(platform["gw_url"])
            st_e, meta_e, _ = c.request("POST", f"/api/nocode/api/generator/{p_exp}", body={"nom": "ConcExport"}, token=tok, timeout=60.0)
            if st_e not in (200, 201):
                return st_e, "", b""
            gid = meta_e["tracking_id"]
            st_d, data_d, _ = c.request("GET", f"/api/nocode/api/generator/download/{gid}", token=tok, raw=True, timeout=60.0)
            return st_d, gid, data_d

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            r1 = pool.submit(_exp_call).result()
            r2 = pool.submit(_exp_call).result()
        assert r1[0] == 200 and r2[0] == 200 and r1[1] != r2[1], f"Exports concurrents échoués: {r1[:2]} {r2[:2]}"
        for idx_z, (_, gid, zbytes) in enumerate([r1, r2]):
            zp = tmp_root / f"conc_{idx_z}.zip"
            zp.write_bytes(zbytes)
            with zipfile.ZipFile(zp) as zf:
                assert zf.testzip() is None and "backend/main.py" in zf.namelist()
        print(f"[lot9:d_concurrent_exports] 2 archives valides distinctes ({r1[1]} vs {r2[1]}) | PASS", flush=True)

        # ------------------------------------------------------------------
        # e. Descriptions extrêmes
        # ------------------------------------------------------------------
        p_ext = _create_project(gw, tok, "Test Extreme")
        st_empty, body_empty, _ = gw.request(
            "POST", f"/api/nocode/api/ai/projects/{p_ext}/generate-schema", body={"description": ""}, token=tok
        )
        if st_empty != 422:
            findings.append(
                f"DÉFAUT HORS PÉRIMÈTRE (non corrigé selon règle Lot 9) — Description vide sur POST /api/nocode/api/ai/projects/{{id}}/generate-schema "
                f"renvoie HTTP {st_empty} au lieu de 422 (fichier suspect : backend/svc-nocode-core/app/modules/ai/schema.py)."
            )
            print(f"[lot9:e_empty_desc] ANOMALIE MESURÉE: description vide -> HTTP {st_empty} (attendu 422)", flush=True)
        else:
            print("[lot9:e_empty_desc] description vide -> 422 | PASS", flush=True)

        p_long = _create_project(gw, tok, "Test Long Desc")
        st_long, body_long, _ = gw.request(
            "POST", f"/api/nocode/api/ai/projects/{p_long}/generate-schema", body={"description": "A" * 20000}, token=tok
        )
        assert st_long != 500, f"Description 20000 chars a provoqué un 500: {body_long}"
        print(f"[lot9:e_long_desc] 20 000 caractères -> HTTP {st_long} (documenté, pas de 500) | PASS", flush=True)

        p_ctrl = _create_project(gw, tok, "Test Ctrl Emoji")
        st_ctrl, body_ctrl, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{p_ctrl}/generate-schema",
            body={"description": "Pressing \x00\x07\x1b 🚀🧺 [[FIXTURE:pressing]]"},
            token=tok,
        )
        assert st_ctrl != 500, f"Contrôles + emoji a provoqué un 500: {body_ctrl}"
        print(f"[lot9:e_ctrl_emoji] caractères de contrôle + emoji -> HTTP {st_ctrl} (pas de 500) | PASS", flush=True)

        # ------------------------------------------------------------------
        # h. Mutations (1) frontend échappement désactivé ; (2) backend HAS_CHILDREN désactivé
        # ------------------------------------------------------------------
        # Re-export p_exp to have a clean ZIP on disk for mutations
        st, gen_m, _ = gw.request("POST", f"/api/nocode/api/generator/{p_exp}", body={"nom": "MutPressing"}, token=tok)
        assert st in (200, 201)
        st, zbytes_m, _ = gw.request("GET", f"/api/nocode/api/generator/download/{gen_m['tracking_id']}", token=tok, raw=True)
        assert st == 200
        mut_dir = tmp_root / "mut_pressing"
        mut_dir.mkdir(parents=True, exist_ok=True)
        zmut = tmp_root / "mut.zip"
        zmut.write_bytes(zbytes_m)
        with zipfile.ZipFile(zmut) as zf:
            zf.extractall(mut_dir)

        # Mutation 1: disable escaping in frontend DataTableSection (use dangerouslySetInnerHTML) -> npm test MUST FAIL
        dt_file = mut_dir / "frontend" / "src" / "runtime" / "sections" / "DataTableSection.jsx"
        orig_dt = dt_file.read_text(encoding="utf-8")
        assert "{formatted.text}" in orig_dt, "Expression {formatted.text} introuvable dans DataTableSection.jsx"
        mut_dt = orig_dt.replace(
            "{formatted.text}",
            "<span dangerouslySetInnerHTML={{ __html: formatted.text }} />",
            1,
        )
        dt_file.write_text(mut_dt, encoding="utf-8", newline="\n")
        subprocess.run([NPM_BIN, "ci", "--no-audit", "--no-fund"], cwd=str(mut_dir / "frontend"), capture_output=True, text=True, timeout=240, check=True)
        r_mut1 = subprocess.run([NPM_BIN, "test"], cwd=str(mut_dir / "frontend"), capture_output=True, text=True, timeout=180)
        assert r_mut1.returncode != 0, "Mutation 1 (XSS dangerouslySetInnerHTML) aurait dû faire échouer les tests frontend !"
        print(f"[lot9:h_mutation1_xss] npm test échoue bien (rc={r_mut1.returncode}) quand l'échappement est désactivé | PASS", flush=True)

        # Mutation 2: disable HAS_CHILDREN in copied exported backend -> DELETE parent returns 204 instead of 409
        routes_clients = mut_dir / "backend" / "routes" / "clients.py"
        models_commandes = mut_dir / "backend" / "models" / "commandes.py"
        orig_m = models_commandes.read_text(encoding="utf-8")
        models_commandes.write_text(orig_m.replace('ondelete="RESTRICT"', 'ondelete="CASCADE"'), encoding="utf-8", newline="\n")
        _create_db(mut_db)
        mut_proc, mut_port = _start_exported_backend(mut_dir / "backend", mut_db, secrets.token_hex(32), "http://127.0.0.1:5173")
        extra_procs.append(mut_proc)
        mc = HttpClient(f"http://127.0.0.1:{mut_port}")
        mc.request("POST", "/api/auth/register", body={"email": "m@test.fr", "password": "MutPassword123"})
        _, ml, _ = mc.request("POST", "/api/auth/login", body={"email": "m@test.fr", "password": "MutPassword123"})
        mtok = ml["access_token"]
        _, c_obj, _ = mc.request("POST", "/api/clients", body={"nom": "Parent", "telephone": "0600000000"}, token=mtok)
        mc.request("POST", "/api/commandes", body={"numero": "M-1", "statut": "ok", "montant_total": 10, "client_id": c_obj["id"]}, token=mtok)
        st_del_mut, _, _ = mc.request("DELETE", f"/api/clients/{c_obj['id']}", token=mtok)
        assert st_del_mut != 409, "Mutation 2 (CASCADE) aurait dû empêcher le 409 HAS_CHILDREN !"
        print(f"[lot9:h_mutation2_has_children] DELETE parent renvoie HTTP {st_del_mut} (!= 409) quand RESTRICT est retiré -> test étape 9 échoue bien | PASS", flush=True)

        print("\n=== RÉCAPITULATIF LOT 9 ===", flush=True)
        if findings:
            print(f"Anomalies hors périmètre détectées (non corrigées selon la règle Lot 9) : {len(findings)}", flush=True)
            for f_item in findings:
                print(f"  - {f_item}", flush=True)
        else:
            print("Aucune anomalie détectée : 100% PASS !", flush=True)
    finally:
        _stop_procs(extra_procs)
        _stop_procs([
            platform.get("gw_proc"),
            platform.get("nocode_proc"),
            platform.get("iam_proc"),
            platform.get("fake_ai_proc"),
        ])
        _drop_db(iam_db)
        _drop_db(nocode_db)
        _drop_db(mut_db)
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    main()
