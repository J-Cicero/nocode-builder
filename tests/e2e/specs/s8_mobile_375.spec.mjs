import fs from 'fs';
import path from 'path';
import { test, expect } from '@playwright/test';
import { loadE2EConfig, registerViaApi, loginViaUi, OUT_E2E_DIR } from './helpers.mjs';

test('S8 — Écran étroit 375 px : portail et application exportée sans défilement horizontal, boutons principaux visibles', async ({ page }) => {
  const cfg = loadE2EConfig();
  const user = await registerViaApi(cfg.gatewayUrl, 's8');
  await page.setViewportSize({ width: 375, height: 812 });

  const checks = [
    { name: 'portal:/', url: `${cfg.portalUrl}/`, button: /Commencer l'aventure/i },
    { name: 'portal:/login', url: `${cfg.portalUrl}/login`, button: /Se connecter/i },
    { name: 'exported:#/login', url: `${cfg.exportedWebUrl}/#/login`, button: /Se connecter/i },
    { name: 'exported:#/register', url: `${cfg.exportedWebUrl}/#/register`, button: /Créer|inscrire/i },
  ];

  const overflows = [];

  for (const item of checks) {
    await page.goto(item.url);
    await expect(page.getByRole('button', { name: item.button }).first()).toBeVisible();
    const metrics = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    if (metrics.scrollWidth > metrics.clientWidth) {
      overflows.push({ screen: item.name, ...metrics });
    }
  }

  // Dashboard connecté à 375 px
  await loginViaUi(page, cfg.portalUrl, user.email, user.password);
  await expect(page.getByRole('button', { name: /Nouveau Projet/i })).toBeVisible();
  const dashMetrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  if (dashMetrics.scrollWidth > dashMetrics.clientWidth) {
    overflows.push({ screen: 'portal:/app/dashboard', ...dashMetrics });
  }

  fs.mkdirSync(OUT_E2E_DIR, { recursive: true });
  fs.writeFileSync(path.join(OUT_E2E_DIR, 'mobile_375_report.json'), JSON.stringify(overflows, null, 2));

  expect(overflows, `Défilement horizontal détecté à 375px: ${JSON.stringify(overflows)}`).toEqual([]);
});
