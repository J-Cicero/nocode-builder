# Notes techniques — LOT 1 (`v1/lot-1`)

## Contournement local Docker (`build.network: host`)

Dans [infra/docker-compose.v1.yml](infra/docker-compose.v1.yml), les trois services construits (`svc-iam`, `svc-nocode-core`, `svc-api-gateway`) utilisent `build.network: host`.
Il s'agit d'un **contournement local** nécessaire lorsque le réseau bridge de BuildKit/Docker ne dispose pas de résolution DNS fonctionnelle pendant `pip install`. Ce paramètre est destiné au build local et pourra être retiré dans un environnement CI/Docker standard.

## Hors périmètre

Les points suivants ont été constatés lors de l'audit et consignés ici **sans modification** car ils sont hors périmètre du LOT 1 :

1. **`.gitignore` (`lib/` non ancré)** : la règle `lib/` ignore les dossiers `src/lib/` (`authClient.js`, `authedFetch.js`) importés par les portails frontend gelés (`host-shell`, `portal-admin`, `portal-super-admin`, `portal-customer-service`, `portal-service-desk`).
2. **`backend/svc-api-gateway/app/main.py`** :
   - `PUBLIC_PATHS` ne contient pas `/api/legal/consent` ni `/api/payments/webhook` (routes de services gelés).
   - `allow_origins=["*"]` combiné à `allow_credentials=True` dans le middleware CORS.
   - Absence de gestion explicite des erreurs réseau upstream (`502`/`504`) dans `proxy()`.
3. **`backend/svc-nocode-core/app/modules/ai/service.py`** :
   - `SectionType` est utilisé aux lignes 459–476 sans être importé (erreur `F821`).
   - Ligne 34 importe encore `from app.modules.auth.models import User`.
4. **`backend/svc-nocode-core/app/core/database.py`** : `echo=settings.ENVIRONMENT == "development"` active l'écho SQL brut dans les logs lorsque `ENVIRONMENT=development` (valeur par défaut).
5. **`backend/svc-nocode-core/app/modules/generator/generator_engine.py`** : génère encore l'ancien squelette frontend (`ApiContext`, `Bearer test-token`, `{{BASE_URL}}`).
6. **`backend/svc-tenant/app/main.py` (service gelé)** : `tenants_router` est inclus avant `@app.get("/health")`, ce qui permet à `/{tenant_id}` de masquer `/health`.
7. **Environnement de la machine locale (Windows 10 Pro)** : Docker Desktop et WSL ne sont pas installés et la virtualisation matérielle (`VirtualizationFirmwareEnabled=False`) est désactivée dans le firmware, empêchant l'exécution de `docker compose` sur ce poste.

---

# Notes techniques — LOT 2 (`v1/lot-2`)

## Points réglés dans le LOT 2

- Suppression complète de `app/modules/auth` et de l'ancienne API `/api/v1` (`app/api`, `app/models`, `app/schemas`, `app/services`, `app/repositories`) et de leurs tables associées.
- Authentification JWT globale via liste blanche unique (`app/core/identity.py`) et middleware HTTP dans `svc-nocode-core`.
- Vérification centralisée d'appartenance projet (`app/core/ownership.py`) renvoyant `404` sur tous les modules métier (`projects`, `schema`, `interface_builder`, `data_engine`, `workflow_engine`, `generator`, `ai`).
- Interdiction de démarrage avec `SECRET_KEY` absent ou `< 32` caractères sur les 3 services (`svc-iam`, `svc-nocode-core`, `svc-api-gateway`).
- Réponses JSON `502`/`503` sur `svc-api-gateway` lors d'une indisponibilité/timeout upstream.
- Boucle de retry `>= 30s` sur l'initialisation base de données au démarrage de `svc-iam` et `svc-nocode-core` + `restart: unless-stopped` dans `infra/docker-compose.v1.yml`.

## Hors périmètre LOT 2 (conservés pour les lots suivants)

1. **`backend/svc-nocode-core/app/modules/ai/catalog_router.py`** : contient encore `require_admin` (`identity.role`) sur les endpoints `/api/ai/admin/*` ; non modifié dans le LOT 2 conformément à la contrainte de périmètre.
2. **`backend/svc-nocode-core/app/modules/ai/service.py`** : `SectionType` reste non importé aux lignes 459–476 (seul l'import mort `app.modules.auth.models.User` ligne 34 a été remplacé par `Identity as User`).
3. **`backend/svc-nocode-core/app/modules/generator/generator_engine.py`** : intouché dans le LOT 2 (`Bearer test-token`, erreur `TypeError: unhashable type: 'dict'` sur `card-grid`/`stats-row`/`form`, etc. — prévu pour le lot générateur).
4. **`backend/svc-nocode-core/app/modules/data_engine/service.py` (ligne 34)** : `create()` passe `schema.id` (Integer) au lieu de `schema.tracking_id` (UUID) à `table_repo.get_by_name_and_schema()`, provoquant une 500 PostgreSQL lors du `POST /api/data/projects/{project_id}/{table_name}`. Hors périmètre LOT 2 (découvert lors de la validation E2E).
5. **`backend/svc-nocode-core/app/modules/workflow_engine/service.py` (ligne 52)** : `create_workflow()` appelle `WorkflowResponse.model_validate(workflow)` sans `selectinload(Workflow.etapes)` après `workflow_repo.create()`, provoquant un `MissingGreenlet` sous SQLAlchemy async. Hors périmètre LOT 2 (découvert lors de la validation E2E).
6. **`tests/acceptance/lot1.sh`, `lot2.sh`, `run_all.sh`** : validés syntaxiquement par `bash -n` ; sous Windows 10 Pro sans Docker, la validation d'exécution complète a été exécutée contre PostgreSQL 17 réel et les 3 serveurs `uvicorn` réels (`svc-iam`, `svc-nocode-core`, `svc-api-gateway`).

---

# Notes techniques — LOT 3 (`v1/lot-3`)

## Points réglés dans le LOT 3

- **Partie 0 (compléments de sécurité du lot 2)** :
  - Export de `OWNED_PATH_PARAMS` et `NON_OWNERSHIP_PATH_PARAMS` depuis `backend/svc-nocode-core/app/core/ownership.py` et audit automatique des paramètres de chemin OpenAPI dans `tests/acceptance/lot2.sh` (`a2`).
  - Vérification d'appartenance de `data.source_table_id` et `data.target_table_id` dans `create_relation` (`backend/svc-nocode-core/app/modules/schema/router.py`).
  - Test de non-création par l'utilisateur B sous les parents de l'utilisateur A (avec et sans préfixe `/api`) avec vérification des comptes avant/après dans `tests/acceptance/lot2.sh` (`e2`).
- **Partie 1** : import de `SectionType` corrigé dans `backend/svc-nocode-core/app/modules/ai/service.py` et création de `tests/acceptance/static_checks.sh` avec auto-test `F821`.
  - Note outillage (`ruff 0.17.6`) : la règle `E999` a été supprimée des versions récentes de `ruff` (les erreurs de syntaxe restent toujours détectées nativement quel que soit `--select`). `static_checks.sh` utilise `--select F821,F811`.
- **Partie 2–4** : configuration IA par variables d'environnement (`AI_TIMEOUT_SECONDS=60`), validation Pydantic v2 stricte (`backend/svc-nocode-core/app/modules/ai/validation.py`) sans repli silencieux vers `text-section`, retry unique avec erreurs précises, transactions atomiques et protection `409 PROJECT_NOT_EMPTY` avec `?replace=true`, erreurs JSON françaises normalisées (`AI_NOT_CONFIGURED`, `AI_PROVIDER_AUTH`, `AI_RATE_LIMITED`, `AI_TIMEOUT`, `AI_PROVIDER_ERROR`, `AI_INVALID_OUTPUT`, `PROJECT_NOT_EMPTY`).
- **Tests d'acceptance LOT 3** : `tests/acceptance/fake_ai.py`, `tests/acceptance/fixtures/*.json`, `infra/docker-compose.test.yml`, `tests/acceptance/lot3.sh`, `tests/acceptance/lot3_live.sh` et `tests/acceptance/run_all.sh`.

## Écarts d'environnement / hors périmètre LOT 3

- Branche `v1/lot-3` créée depuis le tag local `lot-2` (équivalent sur ce dépôt du tag `lot-2b` mentionné dans le prompt).
- Le catalogue IA admin (`catalog_router.py`, `catalog_service.py`), `generator_engine.py`, les frontends et les services gelés n'ont pas été modifiés.
- `GET /api/interface/{project_id}` (`interface_builder/service.py`) crée automatiquement une interface et une page d'accueil `/` lors d'une lecture sur un projet vierge (comportement pré-existant conservé hors périmètre LOT 3).
- Sous Windows 10 Pro sans Docker, la validation bout en bout de `lot2.sh` + `lot3.sh` a été exécutée contre PostgreSQL 17 réel, les 3 serveurs `uvicorn` réels et `tests/acceptance/fake_ai.py` réel (et `lot3_live.sh` est SKIP sans `MISTRAL_API_KEY`).

---

# Notes techniques — LOT 4 (`v1/lot-4`)

## Points réglés dans le LOT 4

- Factorisation du moteur d'écriture transactionnelle (`schema` + `interface` + `workflows`) dans `backend/svc-nocode-core/app/core/app_builder.py` (`apply_blueprint`) réutilisé par `AIService` et `TemplateService`.
- Hook d'échec atomique dans `app_builder.py` activé **exclusivement** par la variable d'environnement `TEST_FAIL_TEMPLATE_INSTANTIATION=1` (jamais définie dans `docker-compose.v1.yml`, `.env.example` ou les scripts de démarrage).
- Catalogue serveur de 3 templates (`backend/svc-nocode-core/app/modules/templates/catalog/*.json`) validés au démarrage par les schémas Pydantic d'IA (`AISchemaOutput`, `AIInterfaceOutput`) et exposés via `GET /api/templates` et `POST /api/templates/{template_id}/instantiate`.
- Unicité garantie du `slug` dans `ProjectRepository._unique_slug()` en cas de création multiple avec le même nom.
- Garde-fous ajoutés dans `tests/acceptance/static_checks.sh` : validation du catalogue hors conteneur (avec `SECRET_KEY` éphémère isolé en sous-shell `env -i`) et vérification `DOCKER_BUILDKIT=0` sur tous les scripts appelant `docker compose up/build`.

## Constats hors périmètre LOT 4 (conservés sans correction dans LOT 4)

- `backend/svc-nocode-core/app/modules/generator/generator_engine.py` contient 3 dictionnaires imbriqués dans des `set` (`{{...}}` aux lignes 870–872, 890–892, 912 pour `stats-row`, `card-grid`, `form`), causant `TypeError: unhashable type: 'dict'` lors de la génération des templates (corrigé explicitement au LOT 4b).
- `backend/svc-nocode-core/app/core/database.py` a `echo=settings.ENVIRONMENT == "development"`.
- `organization_id`, `company_id`, `product_id` dans les schémas des 3 templates sont de type `number` alors que les identifiants `tracking_id` en base sont des UUID (alignement prévu ultérieurement).

---

# Notes techniques — LOT 4b (`v1/lot-4b`)

## Points réglés dans le LOT 4b

- Correction minimale autorisée dans `backend/svc-nocode-core/app/modules/generator/generator_engine.py` : remplacement des 3 valeurs par défaut `{{...}}` (`set` de `dict`) par `{...}` (`dict` dans `list`) pour `stats-row` (lignes 870–872), `card-grid` (lignes 890–892) et `form` (ligne 912). Le double échappement `\\n` (lignes 759, 784) reste intact et hors périmètre.
- Zéro monkeypatch dans `generator/service.py` ni ailleurs dans `backend/`.
- Ajout du contrôle statique AST permanent anti-monkeypatch (avec auto-test) dans `tests/acceptance/static_checks.sh`.
- Ajout de `tests/acceptance/lot4b.sh` (ZIP contenant `backend/main.py`, `frontend/src/App.jsx` et les pages `.jsx` pour les 3 templates + preuve de mutation en copie temporaire).

## Réponses aux points d'audit LOT 4b (rapport sans modification)

1. **`projects/repository.py`** : modifié au LOT 4 uniquement pour ajouter `_unique_slug()` afin d'éviter la violation de contrainte `UNIQUE(slug)` lors de l'instanciation multiple d'un template sous le même nom (étape `f`).
2. **Affichage SQL (`echo`)** : `backend/svc-nocode-core/app/core/database.py` (ligne 8) définit `echo=settings.ENVIRONMENT == "development"` (`ENVIRONMENT` vaut `"development"` par défaut dans `config.py`), ce qui logue les requêtes SQL et leurs paramètres. `svc-iam` n'active pas `echo=True`. Hors périmètre de correction LOT 4b (noté pour un lot ultérieur).
3. **Types `organization_id`, `company_id`, `product_id` (`number` vs `UUID`)** : incohérence conservée pour décision produit ultérieure (les tables générées par `generator_engine.py` utilisent un `id` `Integer` auto-incrémenté côté backend exporté, tandis que `nocode-core` utilise des `tracking_id` UUID).

## Lot 5 — Générateur web : socle statique React + Vite (`web_runtime`)

- **Versions npm exactes retenues dans `backend/svc-nocode-core/app/modules/generator/web_runtime/package.json`** (vérifiées via `npm view <pkg> time --json` le 2026-11-26, toutes publiées depuis au moins 14 jours) :
  - `react`: `19.3.1` (publiée le `2026-10-14T16:47:15.290Z`)
  - `react-dom`: `19.3.1` (publiée le `2026-10-14T16:49:10.081Z`)
  - `react-router-dom`: `7.18.5` (publiée le `2026-10-27T21:14:19.826Z`)
  - `vite`: `8.3.8` (publiée le `2026-11-11T02:49:46.387Z`)
  - `@vitejs/plugin-react`: `6.3.0` (publiée le `2026-11-09T06:12:31.033Z`)
  - `vitest`: `5.1.0` (publiée le `2026-11-02T16:12:37.770Z`)
- **Constats hors périmètre (signalés sans correction)** :
  - `backend/svc-nocode-core/app/modules/ai/crypto.py:22` dépend encore de `settings.ENVIRONMENT != "development"` pour émettre un avertissement lorsque `AI_KEYS_ENCRYPTION_KEY` est absente.
  - `FieldType.DATETIME` (`"datetime"`) est absent de `GeneratorEngine.TYPE_MAP` (`backend/svc-nocode-core/app/modules/generator/generator_engine.py:21-29`) et retombe sur `("String", "str")` dans le backend généré (à traiter au Lot 6/7).
  - Aucun type `uuid` ou `reference` n'existe dans `FieldType` (`backend/svc-nocode-core/app/modules/schema/models.py:10-18`) ; les clés étrangères de templates utilisent `number` (mappé vers `Float`/`float`).
  - `preview_renderer.py` présente des écarts documentés dans `docs/section-config.md` (`text-section`, sections mobiles non gérées, `navbar.links` supposé uniquement objet).

## Lot 6 — Backend exporté sécurisé et fonctionnel

- **Modèle de données de l'application exportée (mono-organisation)** : tous les utilisateurs authentifiés de l'application exportée partagent les mêmes données métiers (pas d'isolation par `owner_id` au sein de l'app exportée). La table d'authentification est nommée `app_auth_users` afin d'éviter toute collision avec les tables métier du projet.
- **Décision sur `FieldType` (Partie 0.4 & 2.7)** : `FieldType` dans `backend/svc-nocode-core/app/modules/schema/models.py` est stocké comme un `ENUM` PostgreSQL natif (`Column(Enum(FieldType))`). Conformément à la règle 2.7, `FieldType` n'a pas été modifié : `GeneratorEngine` typage automatiquement en `UUID(as_uuid=True)` + `ForeignKey(..., ondelete="RESTRICT")` toute colonne cible d'une relation (`many_to_one` ou `one_to_many`), quel que soit son `FieldType` déclaré.
- **Versions pip exactes retenues dans `backend/requirements.txt` exporté** (vérifiées via l'API JSON PyPI le 2026-11-26, toutes publiées depuis au moins 14 jours) :
  - `fastapi==0.162.5` (publiée le `2026-11-11T22:29:51Z`)
  - `uvicorn==0.54.0` (publiée le `2026-09-25T06:52:35Z`)
  - `sqlalchemy==2.0.57` (publiée le `2026-11-04T00:58:47Z`)
  - `psycopg2-binary==2.9.13` (publiée le `2026-09-09T23:54:05Z`)
  - `pydantic==2.14.3` (publiée le `2026-11-05T09:17:02Z`)
  - `pydantic-settings==2.16.2` (publiée le `2026-10-28T11:14:26Z`)
  - `email-validator==2.3.0` (publiée le `2025-08-26T13:09:05Z`)
  - `PyJWT==2.15.1` (publiée le `2026-09-28T18:40:41Z`)
  - `bcrypt==5.0.0` (publiée le `2025-09-25T19:49:05Z`)

## Lot 7 — Frontend exporté connecté à l'API

- **Nouvelles dépendances de développement ajoutées dans `web_runtime/package.json`** (versions exactes sans `^`/`~`, toutes publiées depuis au moins 14 jours au 10/12/2026) :
  - `@testing-library/react`: `16.3.3` (publiée le `2026-08-27T17:41:18.735Z`)
  - `@testing-library/user-event`: `14.6.13` (publiée le `2026-11-18T23:59:54.641Z`)
  - `jsdom`: `31.0.1` (publiée le `2026-11-13T06:36:48.104Z`)
  - Aucune dépendance d'exécution ajoutée (toujours uniquement `react`, `react-dom`, `react-router-dom`).

### Checklist de vérification manuelle en navigateur réel (Lot 7 — étape f)

1. **Démarrer le backend exporté** (ex. `e-commerce`) avec `DATABASE_URL`, `SECRET_KEY` (≥ 32 car.) et `CORS_ORIGINS=http://localhost:4173,http://127.0.0.1:4173` sur `http://127.0.0.1:8000`.
2. **Construire et servir le frontend exporté** : dans `frontend/`, vérifier `public/config.json` (`{"apiUrl": "http://127.0.0.1:8000"}`), puis exécuter `npm ci && npm run build && npx vite preview --host 127.0.0.1 --port 4173`.
3. **Inscription (`#/register`)** : ouvrir `http://127.0.0.1:4173/#/register`, créer un compte (email valide + mot de passe ≥ 8 car.) ; vérifier la redirection vers `#/login` et qu'un mot de passe trop court affiche une erreur sous le champ.
4. **Connexion (`#/login`)** : se connecter avec le compte créé ; vérifier la redirection vers `#/`, la présence du bouton **Déconnexion** dans la barre de navigation, et l'absence du jeton dans l'URL, le DOM et la console navigateur.
5. **Création d'une ligne & rechargement** : soumettre un formulaire connecté (ex. `organizations` ou `products`), vérifier le message de succès, la remise à zéro du formulaire et l'apparition immédiate de la ligne dans la liste/table ; recharger la page (`F5`) et vérifier que la session (`sessionStorage`) et la ligne persistent.
6. **Déconnexion** : cliquer sur **Déconnexion** dans la barre de navigation ; vérifier la redirection vers `#/login` et l'effacement du jeton dans `sessionStorage`.
7. **Expiration de session** : se reconnecter, corrompre/expirer le jeton dans `sessionStorage` puis recharger ou paginer une liste ; vérifier l'effacement automatique du jeton et la redirection vers `#/login` avec retour à la page d'origine après reconnexion.

## Lot 8 — Livraison du projet exporté, stockage persistant et preview sécurisée

- **Contournement local de build Docker** : `tests/acceptance/export.build-override.yml` ajoute `build.network: host` (avec `DOCKER_BUILDKIT=0`) pour construire le projet exporté dans les tests sur les postes dont le bridge Docker n'a pas d'accès Internet. Ce fichier n'est **jamais** inclus dans les archives ZIP exportées.
- **Stockage persistant** : archives ZIP dans `/data/exports` (rétention explicite des 20 plus récentes par projet) et previews dans `/data/previews` (volumes nommés dans `infra/docker-compose.v1.yml`), avec suppression automatique lors de la suppression d'un projet.
- **Workflows** : non exportés en V1 ; avertissement `workflows: N défini(s), non exporté(s)` dans `warnings` et dans la section `Limites connues` du `README.md`. Constat Partie 1.4 : les actions `send_email` et `send_sms` de `backend/svc-nocode-core/app/modules/workflow_engine/service.py` (lignes 216 et 231) sont bien de simples `print(...)`.
- **Limites de taille d'export (`422 EXPORT_TOO_LARGE`)** : 50 tables, 100 champs par table, 50 pages, 200 sections par page, 20 Mo de ZIP final.
- **Preview sécurisée** : rejet strict de `../`, `%2e%2e`, `%00`, chemins absolus, liens symboliques et listing de dossier (`404` uniforme) ; en-têtes `Content-Security-Policy`, `X-Content-Type-Options: nosniff` et `Referrer-Policy: no-referrer`.

## Lot 9 — Scénario « Pressing de l'Étoile » de bout en bout et robustesse de la génération

- **Normalisation des identifiants IA (`backend/svc-nocode-core/app/modules/ai/validation.py`)** : `normalize_identifier(raw, kind)` normalise les noms produits par un LLM (minuscules, retrait des accents NFKD, espaces/tirets -> `_`, suppression des autres caractères, préfixe `t_`/`f_` si chiffre initial, rejet vide / > 63 caractères / réservé) en préservant le libellé d'origine dans `display_name` (tables) et `label` (champs), et rejette toute collision après normalisation en citant les deux noms d'origine (`502 AI_INVALID_OUTPUT`).
- **Scénario « Pressing de l'Étoile » (`tests/acceptance/pressing_verify.py`, `tests/acceptance/pressing.sh`)** : 13 étapes bout en bout vérifiées 2 fois de suite sur la même pile (durée ~54 s <= 15 min, ZIP 65,7 Ko <= 5 Mo, 52 appels HTTP réels, 4 tables, 13 lignes, rapport dans `tests/acceptance/out/pressing_report.md` ignoré par Git).
- **Défaut hors périmètre détecté par la mesure (NON corrigé conformément aux règles du Lot 9)** :
  - **Étape `c` — Concurrence `generate-app`** : 2 appels parallèles `POST /api/nocode/api/ai/projects/{project_id}/generate-app` (répétés 10 fois) produisent systématiquement `[200, 500]` au lieu de `[200, 409]` (`10/10` itérations). Aucun doublon n'est créé en base (`4` tables conservées grâce à la contrainte d'unicité DB), mais la `IntegrityError` concurrente remonte en HTTP `500` brut au lieu de `409 PROJECT_NOT_EMPTY`.
  - **Fichier suspect** : `backend/svc-nocode-core/app/modules/ai/service.py` (`_ensure_replaceable` vérifie l'état avant l'appel LLM sans verrou `SELECT ... FOR UPDATE` ni capture de `IntegrityError` -> `409`).
- **Traitement d'un champ IA réservé (`id` / `created_at`)** : rejeté par `normalize_identifier(..., "field")` dès la validation Pydantic -> 1 essai de correction puis `502 AI_INVALID_OUTPUT` (rien écrit en base).
- **Descriptions extrêmes (`e`)** : description vide -> `422` ; 20 000 caractères -> `422` ; caractères de contrôle + emoji -> `200` (jamais `500`).

## Lot 10 — Nettoyage de `portal-user`, couche API unique et audit AST

- **Dépendances de développement ajoutées dans `frontend/portal-user/package.json`** (versions exactes sans `^`/`~`, toutes publiées depuis au moins 14 jours au 12/12/2026) :
  - `vitest`: `5.1.0` (`2026-11-02T16:12:37.770Z`)
  - `vite`: `8.3.8` (`2026-11-11T02:49:46.387Z`, peerDependency requise par `vitest@5.1.0`)
  - `@testing-library/react`: `16.3.3` (`2026-08-27T17:41:18.735Z`)
  - `@testing-library/user-event`: `14.6.13` (`2026-11-18T23:59:54.641Z`)
  - `@testing-library/jest-dom`: `8.0.0` (`2026-11-19T03:09:34.583Z`)
  - `jsdom`: `31.0.1` (`2026-11-13T06:36:48.104Z`)
  - `@babel/parser`: `7.29.15` (`2026-11-20T17:27:25.176Z`)
  - `@babel/traverse`: `7.29.16` (`2026-11-27T19:37:16.660Z`)
- **Configuration de l'adresse de l'API du portail** : par défaut `src/api/client.js` utilise `/api/nocode/api` et `/api/iam` (via le gateway/proxy). Pour pointer vers une autre URL en développement local, définir `REACT_APP_API_BASE_URL` et `REACT_APP_IAM_URL` (ex. dans `.env.local` non commité) ou injecter `window.__APP_CONFIG__ = { apiBaseUrl, iamBaseUrl }`.
- **Écarts d'API résolus** : les 10 appels `/v1/workspaces/*`, `/v1/projects/*`, `/v1/blueprints/*` de l'ancien `blueprintApi.js` et la route `/app/blueprint/:blueprintUuid` (dont le backend `/api/v1` avait été supprimé au Lot 2) ont été retirés.

### Checklist de vérification manuelle (Lot 10 — étape i)

1. Démarrer la pile backend (`svc-iam`, `svc-nocode-core`, `svc-api-gateway`).
2. Lancer le portail : `cd frontend/portal-user && npm ci && npm start` (ou `npm run build`).
3. **Inscription & Connexion** : créer un compte sur `/auth/signup`, puis se connecter sur `/login` ; vérifier l'absence du lien « Oublié ? » et l'arrivée sur `/app/dashboard`.
4. **Création de projet** : cliquer sur « Nouveau Projet », tester un nom de 300 caractères (refus immédiat côté client), puis créer un projet valide et vérifier son affichage.
5. **Déconnexion** : utiliser le menu utilisateur → « Déconnexion » → redirection vers `/login`.
6. **Session expirée** : se reconnecter, corrompre `platform.access_token` dans `localStorage`, recharger une page protégée → toast « Session expirée » et redirection `/login?next=...`.
7. **Coupure serveur** : couper `svc-nocode-core`, recharger le tableau de bord → message lisible + bouton « Réessayer ».
8. **Route inconnue** : visiter `/inexistant` → page `NotFoundPage` avec lien retour vers `/`.

## Lot 11 — Fonctionnalités de `portal-user` : modèles, prompt, régénération sûre et export

- **Test navigateur Playwright (`e`)** : `SKIP` (Playwright non installé sur cet hôte) ; remplacé par la checklist manuelle ci-dessous + intégration réelle sous Node (`tests/acceptance/lot11_integration.mjs`, >= 40 appels HTTP réels contre la pile).
- **Pagination serveur des projets (Constat 0.2)** : `GET /api/projects/` dans `svc-nocode-core` renvoie la liste complète sans pagination serveur (aucun changement backend autorisé dans le Lot 11).

### Checklist de vérification manuelle en navigateur réel (Lot 11 — étape e)

1. Démarrer la pile backend (`svc-iam`, `svc-nocode-core`, `svc-api-gateway`) et `portal-user` (`cd frontend/portal-user && npm ci && npm start`).
2. **Création à partir d'un modèle** : sur `/app/dashboard`, cliquer « Nouveau Projet » → onglet « À partir d'un modèle » → vérifier les 3 modèles chargés depuis le serveur (nom, tables, pages) → saisir un nom → « Créer depuis ce modèle » → vérifier l'ouverture immédiate dans l'éditeur.
3. **Création par description IA** : cliquer « Nouveau Projet » → onglet « Décrire mon application » → vérifier le compteur `X / 4 000`, l'état de chargement « Cela peut prendre une minute » et le bouton « Annuler » ; après annulation, vérifier l'état « Génération non terminée » + bouton « Réessayer » sur le tableau de bord.
4. **Régénération sûre** : dans l'éditeur, cliquer « Regénérer avec l'IA » → vérifier la boîte de dialogue (comptes exacts tables/pages/sections, bouton « Remplacer » désactivé tant que la case n'est pas cochée, fermeture par `Échap`, focus restitué). Cocher et confirmer → vérifier le rechargement de l'éditeur.
5. **Export & Aperçu** : cliquer « Télécharger le projet » → vérifier le panneau d'avertissements (`workflows`, sections mobiles), le téléchargement du ZIP nettoyé, puis cliquer « Voir l'aperçu » → vérifier l'ouverture dans un nouvel onglet (`rel="noopener noreferrer"`) et le bouton « Copier le lien » (aucune option Vercel).

## Lot 12 — Recette navigateur automatisée (`tests/e2e/`) et protocole de correction

- **Dépendances Playwright exactes retenues dans `tests/e2e/package.json`** (vérifiées via `npm view <pkg> time --json`, publiées depuis au moins 14 jours avant le 12/12/2026) :
  - `@playwright/test`: `1.65.1` (`2026-11-13T21:12:37.610Z`)
  - `@axe-core/playwright`: `4.14.1` (`2026-11-24T15:59:38.852Z`)
  - Navigateur installé sur l'hôte (jamais dans Docker) : Chromium `159.0.8154.6` (`chromium-1255` + `chromium_headless_shell-1255`).
- **Outils de recette** :
  - `bash tests/acceptance/recette_start.sh` démarre la pile complète + `fake-ai` + `portal-user` en prévisualisation statique avec proxy same-origin (`tests/acceptance/portal_proxy.py`), crée 2 comptes aléatoires et échoue si une session est déjà active.
  - `bash tests/acceptance/recette_stop.sh` arrête processus/bases/fichiers temporaires de manière idempotente (y compris après arrêt brutal).
  - Override Docker dédié : `infra/docker-compose.recette.yml`.
- **Documents livrés** : `docs/RECETTE_MANUELLE.md` (42 points `R01`–`R42`), `docs/BUGS.md` (`BUG-01` à `BUG-04`), `docs/PROTOCOLE_CORRECTION.md` (cycle obligatoire en 6 étapes).
- **Artéfacts d'échec et rapports E2E** : `tests/acceptance/out/e2e/` (ignoré par `.gitignore`).
