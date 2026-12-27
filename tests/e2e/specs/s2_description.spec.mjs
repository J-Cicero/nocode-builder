import { test, expect } from '@playwright/test';
import { loadE2EConfig, registerViaApi, loginViaUi, uniqueId } from './helpers.mjs';

test('S2 — Description IA (pressing) : 4 tables, annulation puis confirmation de régénération sans replace=true avant confirmation', async ({ page }) => {
  const cfg = loadE2EConfig();
  const user = await registerViaApi(cfg.gatewayUrl, 's2');
  const uid = uniqueId('s2');

  const replaceRequestsBeforeConfirm = [];
  let confirmedByUser = false;
  page.on('request', (req) => {
    if (req.url().includes('/generate-app') && req.url().includes('replace=true')) {
      if (!confirmedByUser) {
        replaceRequestsBeforeConfirm.push(req.url());
      }
    }
  });

  await loginViaUi(page, cfg.portalUrl, user.email, user.password);

  // Ouvrir Nouveau Projet -> onglet Décrire mon application
  await page.getByRole('button', { name: /Nouveau Projet/i }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('tab', { name: /Décrire mon application/i }).click();
  await dialog.getByLabel(/Nom du projet/i).fill(`Pressing E2E ${uid}`);
  await dialog
    .getByLabel(/Décrivez votre application/i)
    .fill('Application complète de gestion de pressing avec clients, vêtements et commandes [[FIXTURE:pressing]]');

  await Promise.all([
    page.waitForURL(/\/app\/editor\/[0-9a-f-]+/i),
    dialog.getByRole('button', { name: /Générer l'application/i }).click(),
  ]);

  // Vérifier les 4 tables dans l'onglet Données
  await page.getByRole('button', { name: 'Données', exact: true }).click();
  for (const tbl of ['Clients', 'Vêtements', 'Commandes']) {
    await expect(page.getByText(tbl, { exact: false }).first()).toBeVisible();
  }

  // Regénération : ouvrir puis ANNULER -> aucun replace=true envoyé
  await page.getByRole('button', { name: /Regénérer avec l'IA/i }).click();
  const confirmDialog = page.getByRole('dialog');
  await expect(confirmDialog).toBeVisible();
  await expect(confirmDialog.getByText(/4 table\(s\) de données/i)).toBeVisible();
  await expect(confirmDialog.getByRole('button', { name: /^Remplacer$/i })).toBeDisabled();
  await confirmDialog.getByRole('button', { name: /^Annuler$/i }).click();
  await expect(confirmDialog).toBeHidden();
  expect(replaceRequestsBeforeConfirm).toHaveLength(0);

  // Regénération : rouvrir, cocher la case, CONFIRMER -> replace=true envoyé
  await page.getByRole('button', { name: /Regénérer avec l'IA/i }).click();
  const confirmDialog2 = page.getByRole('dialog');
  await expect(confirmDialog2).toBeVisible();
  await confirmDialog2.getByRole('checkbox').check();
  expect(replaceRequestsBeforeConfirm).toHaveLength(0);

  confirmedByUser = true;
  const [regenRes] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/generate-app') && r.url().includes('replace=true')),
    confirmDialog2.getByRole('button', { name: /^Remplacer$/i }).click(),
  ]);
  expect(regenRes.status()).toBe(200);
  await expect(confirmDialog2).toBeHidden();
});
