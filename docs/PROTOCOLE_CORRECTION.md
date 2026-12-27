# Protocole de Correction des Défauts (Lot 12)

Toute anomalie détectée lors de la recette manuelle (`docs/RECETTE_MANUELLE.md`), des scénarios E2E (`tests/e2e/`) ou des tests d'acceptation suit obligatoirement ce protocole en **6 étapes**, sans exception.

## Règles impératives

1. **Aucune correction sans test de reproduction** : un correctif qui ne s'accompagne pas d'un test automatisé prouvant d'abord l'échec du défaut est **refusé**.
2. **Taille maximale d'un lot de corrections** : **10 défauts maximum** par lot (`fix/lot-xx`), afin de garder les revues lisibles et réversibles.
3. **Interdiction de contourner ou d'assouplir un test** : on corrige le produit, jamais l'assertion du test.

## Cycle obligatoire en 6 étapes

1. **Enregistrement dans `docs/BUGS.md`**
   - Attribuer un identifiant unique `BUG-XX`.
   - Classer la gravité : `bloquant V1` / `gênant` / `cosmétique`.
   - Renseigner les étapes exactes de reproduction, le résultat attendu, le résultat obtenu et la preuve (capture, log ou trace).
2. **Écriture du test de reproduction (RED)**
   - Ajouter un test automatisé (unitaire, intégration ou Playwright) qui reproduit exactement `BUG-XX`.
   - Exécuter ce test et **constater son échec** sur le code non corrigé.
3. **Correction minimale (GREEN)**
   - Appliquer la correction la plus simple et la plus ciblée possible, sans refactorisation hors sujet.
4. **Validation du test de reproduction**
   - Relancer le test ajouté à l'étape 2 et vérifier qu'il **passe**.
5. **Non-régression complète**
   - Exécuter l'ensemble de la suite (`run_all.sh` + `e2e.sh` sur clone neuf avec `env -i`) et vérifier que **100 %** des tests restent verts.
   - Mettre à jour le statut de `BUG-XX` dans `docs/BUGS.md` → `Corrigé`.
6. **Commit atomique**
   - Un commit par défaut au format strict :
     ```text
     fix(BUG-XX): description courte et factuelle du correctif
     ```
   - Jamais de commit regroupant plusieurs défauts non liés ou mélangeant refactorisation et correctif.
