import fs from 'fs';
import path from 'path';
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { loadE2EConfig, registerViaApi, loginViaUi, OUT_E2E_DIR } from './helpers.mjs';

test('S9 — Accessibilité (@axe-core/playwright) sur 5 écrans portail + 2 écrans app exportée (0 critical)', async ({ page }) => {
  const cfg = loadE2EConfig();
  const user = await registerViaApi(cfg.gatewayUrl, 's9');

  const criticalViolations = [];
  const seriousViolations = [];

  const scan = async (label, url) => {
    await page.goto(url);
    await page.waitForLoadState('networkidle');
    const results = await new AxeBuilder({ page }).analyze();
    for (const v of results.violations) {
      const entry = {
        screen: label,
        id: v.id,
        impact: v.impact,
        description: v.description,
        help: v.help,
        nodes: v.nodes.length,
      };
      if (v.impact === 'critical') criticalViolations.push(entry);
      if (v.impact === 'serious') seriousViolations.push(entry);
    }
  };

  // 5 écrans du portail
  await scan('portal:/', `${cfg.portalUrl}/`);
  await scan('portal:/login', `${cfg.portalUrl}/login`);
  await scan('portal:/auth/signup', `${cfg.portalUrl}/auth/signup`);
  await scan('portal:/templates', `${cfg.portalUrl}/templates`);

  await loginViaUi(page, cfg.portalUrl, user.email, user.password);
  await scan('portal:/app/dashboard', `${cfg.portalUrl}/app/dashboard`);

  // 2 écrans de l'application exportée
  await scan('exported:#/login', `${cfg.exportedWebUrl}/#/login`);
  await scan('exported:#/register', `${cfg.exportedWebUrl}/#/register`);

  fs.mkdirSync(OUT_E2E_DIR, { recursive: true });
  fs.writeFileSync(
    path.join(OUT_E2E_DIR, 'axe_report.json'),
    JSON.stringify({ critical: criticalViolations, serious: seriousViolations }, null, 2)
  );

  expect(
    criticalViolations,
    `Violations accessibilité CRITICAL détectées : ${JSON.stringify(criticalViolations, null, 2)}`
  ).toEqual([]);
});
