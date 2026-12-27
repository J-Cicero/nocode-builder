import { test, expect } from '@playwright/test';
import { loadE2EConfig, registerViaApi, loginViaUi, uniqueId } from './helpers.mjs';

test('S6 — Saisies hostiles : XSS, 300 car., emoji, accents, Entrée, collage 10 000 car.', async ({ page }) => {
  const cfg = loadE2EConfig();
  const user = await registerViaApi(cfg.gatewayUrl, 's6');
  const uid = uniqueId('s6');

  await loginViaUi(page, cfg.portalUrl, user.email, user.password);

  // Ouvrir Nouveau Projet
  await page.getByRole('button', { name: /Nouveau Projet/i }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.locator('form button[type="button"]').filter({ hasText: /tables/i }).first()).toBeVisible();

  // 1. Nom de 300 caractères -> refus côté client
  const nameInput = dialog.getByLabel(/Nom du projet/i);
  await nameInput.fill('A'.repeat(300));
  await nameInput.press('Enter');
  await expect(dialog.getByText(/ne doit pas dépasser 200 caractères/i)).toBeVisible();

  // 2. Collage de 10 000 caractères dans la description de l'onglet Décrire -> refus propre, aucun crash
  await dialog.getByRole('tab', { name: /Décrire mon application/i }).click();
  await dialog.getByLabel(/Nom du projet/i).fill(`LongDesc ${uid}`);
  await dialog.getByLabel(/Décrivez votre application/i).fill('X'.repeat(10000));
  await dialog.getByRole('button', { name: /Générer l'application/i }).click();
  await expect(dialog.getByText(/entre 10 et 4 000 caractères/i)).toBeVisible();

  // 3. Nom XSS + accents + emoji via onglet Modèle -> aucune exécution (window.__xss === undefined)
  await dialog.getByRole('tab', { name: /À partir d'un modèle/i }).click();
  const xssName = `<img src=x onerror=window.__xss=1> Étoile ✨ ${uid}`;
  await dialog.getByLabel(/Nom du projet/i).fill(xssName);
  await Promise.all([
    page.waitForURL(/\/app\/editor\/[0-9a-f-]+/i),
    dialog.getByRole('button', { name: /Créer depuis ce modèle/i }).click(),
  ]);

  await page.goto(`${cfg.portalUrl}/app/dashboard`);
  await expect(page.getByText(xssName)).toBeVisible();
  const xssExecuted = await page.evaluate(() => window.__xss);
  expect(xssExecuted).toBeUndefined();
});
