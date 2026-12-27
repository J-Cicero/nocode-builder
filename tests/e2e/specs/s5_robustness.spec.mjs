import { test, expect } from '@playwright/test';
import { loadE2EConfig, registerViaApi, loginViaUi, uniqueId } from './helpers.mjs';

test('S5 — Robustesse : double-clic = 1 projet, déconnexion multi-onglets, retour arrière navigateur sans donnée', async ({ context, page }) => {
  const cfg = loadE2EConfig();
  const user = await registerViaApi(cfg.gatewayUrl, 's5');
  const uid = uniqueId('s5');

  await loginViaUi(page, cfg.portalUrl, user.email, user.password);

  // 1. Double-clic sur Créer depuis ce modèle = 1 seul appel & 1 seul projet
  let instantiateCount = 0;
  page.on('request', (req) => {
    if (req.url().includes('/templates/') && req.url().includes('/instantiate') && req.method() === 'POST') {
      instantiateCount++;
    }
  });

  await page.getByRole('button', { name: /Nouveau Projet/i }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.locator('form button[type="button"]').filter({ hasText: /tables/i }).first()).toBeVisible();
  const projName = `DoubleClic ${uid}`;
  await dialog.getByLabel(/Nom du projet/i).fill(projName);
  const submitBtn = dialog.getByRole('button', { name: /Créer depuis ce modèle/i });
  await Promise.all([
    page.waitForURL(/\/app\/editor\/[0-9a-f-]+/i),
    submitBtn.dblclick(),
  ]);
  expect(instantiateCount).toBe(1);

  await page.goto(`${cfg.portalUrl}/app/dashboard`);
  await expect(page.getByText(projName)).toHaveCount(1);

  // 2. Deux onglets connectés : déconnexion dans l'onglet 1 -> l'onglet 2 redirige à sa prochaine action
  const tab2 = await context.newPage();
  await tab2.goto(`${cfg.portalUrl}/app/dashboard`);
  await expect(tab2.getByText(projName)).toBeVisible();

  // Déconnexion dans l'onglet 1
  await page.locator('nav button').last().click();
  await Promise.all([
    page.waitForURL(/\/login/),
    page.getByRole('button', { name: /Déconnexion/i }).click(),
  ]);

  // Action dans l'onglet 2 (navigation/reload vers route protégée) -> redirigé vers /login
  await tab2.reload();
  await expect(tab2).toHaveURL(/\/login/);
  await tab2.close();

  // 3. Retour arrière navigateur après déconnexion -> aucune donnée affichée
  await page.goBack();
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByText(projName)).toHaveCount(0);
});
