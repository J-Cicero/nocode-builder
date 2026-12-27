# Recette Manuelle V1 — NoCode Builder (`portal-user` & application exportée)

Démarrage de la pile locale de recette :
```bash
bash tests/acceptance/recette_start.sh
```
Arrêt propre (y compris après incident) :
```bash
bash tests/acceptance/recette_stop.sh
```

---

## 1. Inscription, connexion et déconnexion

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R01** | Ouvrir `/` (landing) puis cliquer **Connexion** → `/login` | Page de connexion sans bouton « Oublié ? », champs email et mot de passe visibles | |
| **R02** | Cliquer **Inscrivez-vous gratuitement** → `/auth/signup`, créer un compte valide | Compte créé, connexion automatique, redirection vers `/app/dashboard` | |
| **R03** | Se déconnecter via le menu utilisateur → **Déconnexion** | Session effacée, redirection vers `/login` | |
| **R04** | Cliquer sur le bouton **Précédent** du navigateur après déconnexion | Aucune donnée utilisateur ou projet affichée, retour sur `/login` | |
| **R05** | Tenter de se connecter avec un mot de passe erroné | Message d'erreur clair en français, aucune stacktrace | |
| **R06** | Se connecter avec le compte A sur `/login?next=/app/settings` | Redirection directe vers `/app/settings` après connexion | |
| **R07** | Se connecter via `/login?next=https://evil.example` | Paramètre externe ignoré, redirection vers `/app/dashboard` | |

## 2. Création depuis les modèles

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R08** | Sur `/app/dashboard`, cliquer **Nouveau Projet** → onglet **À partir d'un modèle** | Les 3 modèles serveur (`e-commerce`, `crm-sales`, `saas-dashboard`) s'affichent avec nombre de tables et pages | |
| **R09** | Instancier le modèle **E-Commerce** avec un nom valide | 1 seule requête serveur, ouverture directe dans `/app/editor/:id` avec tables et pages | |
| **R10** | Instancier le modèle **CRM Sales** | Projet ouvert dans l'éditeur avec ses tables et pages | |
| **R11** | Instancier le modèle **SaaS Dashboard** | Projet ouvert dans l'éditeur avec ses tables et pages | |
| **R12** | Tenter de créer avec un nom vide ou de 201+ caractères | Refus côté client avant appel réseau, message lisible | |

## 3. Création par description (IA)

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R13** | Onglet **Décrire mon application** : vérifier le compteur de caractères | Compteur `X / 4 000` mis à jour en direct ; sélecteur de modèles masqué si catalogue vide | |
| **R14** | Saisir une description (< 10 caractères) puis valider | Message de validation (10 à 4 000 caractères), aucun appel IA lancé | |
| **R15** | Lancer la génération sur un prompt pressing valide | État de chargement avec durée écoulée, texte « Cela peut prendre une minute », bouton **Annuler** ; à la fin, ouverture de l'éditeur avec 4 tables | |
| **R16** | Lancer une génération et cliquer **Annuler** avant la fin | Requête annulée, retour possible sur `/app/dashboard` où le projet porte le badge **Génération non terminée** + bouton **Réessayer** | |

## 4. Édition des sections et persistance

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R17** | Modifier le titre d'une section `hero` dans l'inspecteur et recharger (`F5`) | Titre persisté côté serveur (`PATCH`) et identique après rechargement | |
| **R18** | Vérifier l'affichage et l'édition des sections `navbar`, `text-section`, `stats-row` | Rendu propre, modifications enregistrées sans erreur | |
| **R19** | Vérifier l'affichage et l'édition des sections `data-table`, `card-grid`, `form` | Rendu propre, liaisons de table visibles, modifications persistées | |
| **R20** | Vérifier l'affichage des sections mobiles (`mobile-header`, `mobile-card-list`, `bottom-nav`) | Rendu sans crash ; aucune mention « bientôt disponible » dans l'inspecteur | |

## 5. Regénération avec confirmation

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R21** | Dans l'éditeur, cliquer **Regénérer avec l'IA** | Boîte de dialogue accessible affichant les comptes exacts (tables, pages, sections) ; bouton **Remplacer** désactivé | |
| **R22** | Appuyer sur `Échap` ou cliquer **Annuler** | Fermeture sans appel réseau, contenu du projet inchangé, focus rendu au bouton déclencheur | |
| **R23** | Rouvrir, cocher « Je comprends que mes modifications seront remplacées » et cliquer **Remplacer** | Appel `generate-app?replace=true` envoyé, éditeur rechargé depuis le serveur avec le nouveau contenu | |

## 6. Export ZIP, README et aperçu statique

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R24** | Sur un projet sans table, ouvrir **Télécharger le projet** | Bouton désactivé avec explication visible (« Ajoutez au moins une table… ») | |
| **R25** | Sur un projet avec tables, cliquer **Télécharger le projet** | Panneau d'avertissements affiché avant/après, fichier `.zip` téléchargé au nom nettoyé `[A-Za-z0-9._-]+.zip` | |
| **R26** | Décompresser le ZIP et inspecter la racine + `README.md` | Présence de `README.md` (8 sections), `docker-compose.yml`, `.env.example`, `.gitignore`, `backend/`, `frontend/` ; titre modifié présent dans `frontend/src/site.config.json` | |
| **R27** | Cliquer **Voir l'aperçu** dans le panneau d'export | Aucune option Vercel ; lien `/public-deployments/<id>/` ouvrant un nouvel onglet (`noopener noreferrer`) + bouton **Copier le lien** | |

## 7. Exécution du projet exporté (Docker puis sans Docker)

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R28** | Copier `.env.example` → `.env`, générer `SECRET_KEY` et `POSTGRES_PASSWORD`, lancer `docker compose up -d --build --wait` | Services `db`, `api` (`/health` 200) et `web` démarrés proprement | |
| **R29** | Démarrer le projet exporté **sans Docker** (suivre la section dédiée du `README.md` : venv backend + `npm ci && npm run build && npx vite preview`) | Backend et frontend opérationnels en local | |
| **R30** | Dans le navigateur sur l'application exportée : inscription (`#/register`), connexion (`#/login`) | Compte créé, connexion réussie, bouton **Déconnexion** visible | |
| **R31** | Créer une ligne via un formulaire connecté, puis recharger (`F5`) | Ligne visible dans le tableau, toujours présente après rechargement | |
| **R32** | Cliquer **Déconnexion** puis accéder directement à une page protégée | Redirection vers `#/login`, aucune fuite de jeton dans la console ou l'URL | |

## 8. Gestion des erreurs et robustesse

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R33** | Couper `svc-nocode-core` en cours d'utilisation, recharger les projets | Message lisible (« Impossible de joindre le serveur » ou « Le serveur a rencontré un problème »), bouton **Réessayer**, pas d'écran blanc | |
| **R34** | Redémarrer `svc-nocode-core` et cliquer **Réessayer** (sans recharger l'onglet) | Reprise transparente et affichage des projets | |
| **R35** | Altérer `platform.access_token` dans `localStorage` puis déclencher une action | Toast « Session expirée », effacement du jeton, redirection `/login?next=...` | |
| **R36** | Tenter d'exporter un projet contenant une table au nom réservé (`users`) ou > 50 tables | Erreur lisible (`EXPORT_INVALID_NAMES` avec lien vers le schéma ou `EXPORT_TOO_LARGE`) | |
| **R37** | Double-cliquer rapidement sur le bouton de création de projet | 1 seule requête envoyée, 1 seul projet créé | |
| **R38** | Créer un projet nommé `<img src=x onerror=alert(1)>` + emoji + accents | Nom affiché échappé en texte brut, aucune boîte d'alerte exécutée | |

## 9. Isolation multi-comptes, clavier et responsive

| ID | Vérification & Étapes | Résultat attendu | OK / KO / Remarque |
|---|---|---|---|
| **R39** | Connecté avec le compte B, tenter d'ouvrir `/app/editor/<id_projet_A>` | Erreur 404 / Introuvable, aucune donnée du compte A affichée | |
| **R40** | Ouvrir 2 onglets connectés avec le compte A, se déconnecter dans le 1er puis agir dans le 2e | Le 2e onglet est redirigé vers `/login` | |
| **R41** | Navigation clavier (`Tab`, `Shift+Tab`, `Entrée`, `Échap`) sur `/login`, `/app/dashboard` et la boîte de confirmation | Focus visible, piège de focus fonctionnel dans les modales | |
| **R42** | Redimensionner à **375 px** (mobile) sur le portail ET sur l'application exportée | Aucun défilement horizontal, boutons principaux visibles et cliquables | |

---

## Modèle de rapport à renvoyer

```text
Date : AAAA-MM-JJ
Tag testé : lot-12
Navigateur / OS : ...

R01 — OK — ...
R02 — KO — ...
...
```
