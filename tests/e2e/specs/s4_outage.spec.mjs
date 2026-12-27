import { execFileSync } from 'child_process';
import { test, expect } from '@playwright/test';
import { loadE2EConfig, registerViaApi, loginViaUi } from './helpers.mjs';

test('S4 — Panne : arrêt svc-nocode-core -> message lisible sans écran blanc, reprise via Réessayer sans recharger', async ({ page }) => {
  const cfg = loadE2EConfig();
  const user = await registerViaApi(cfg.gatewayUrl, 's4');
  await loginViaUi(page, cfg.portalUrl, user.email, user.password);
  await expect(page.getByText(/Que construisez-vous aujourd'hui/i)).toBeVisible();

  // Couper svc-nocode-core pendant l'utilisation
  execFileSync(cfg.pythonBin, [cfg.recetteCtlScript, 'stop-nocode', '--state-file', cfg.stateFile]);

  try {
    // Recharger pour déclencher GET /api/projects/ pendant la panne
    await page.reload();
    const alertBox = page.getByRole('alert').first();
    await expect(alertBox).toBeVisible();
    await expect(alertBox).toContainText(/serveur|joindre|problème/i);
    await expect(page.getByRole('button', { name: /Réessayer/i })).toBeVisible();
    expect((await page.locator('body').innerText()).trim().length).toBeGreaterThan(20);
  } finally {
    // Redémarrer svc-nocode-core
    execFileSync(cfg.pythonBin, [cfg.recetteCtlScript, 'start-nocode', '--state-file', cfg.stateFile]);
  }

  // Cliquer Réessayer SANS recharger la page -> reprise propre
  await Promise.all([
    page.waitForResponse((r) => r.url().includes('/api/nocode/api/projects/') && r.status() === 200),
    page.getByRole('button', { name: /Réessayer/i }).click(),
  ]);
  await expect(page.getByText(/Aucun projet trouvé/i)).toBeVisible();
});
