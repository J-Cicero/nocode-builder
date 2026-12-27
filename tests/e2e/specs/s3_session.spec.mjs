import { test, expect } from '@playwright/test';
import { loadE2EConfig, registerViaApi, loginViaUi } from './helpers.mjs';

test('S3 — Session : jeton expiré (TTL court) et jeton altéré -> toast, /login, retour à la page d’origine', async ({ page }) => {
  const cfg = loadE2EConfig();
  const user = await registerViaApi(cfg.gatewayUrl, 's3');

  // Partie A : jeton expiré réellement émis par svc-iam (short-TTL = 0 min -> exp immédiat)
  await loginViaUi(page, cfg.portalUrl, user.email, user.password);
  await page.goto(`${cfg.portalUrl}/app/settings`);
  await expect(page).toHaveURL(/\/app\/settings/);

  // Obtenir un jeton réel émis par svc-iam avec ACCESS_TOKEN_EXPIRE_MINUTES=0
  const shortLoginRes = await fetch(`${cfg.shortTtlIamUrl}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: user.email, password: user.password }),
  });
  expect(shortLoginRes.status).toBe(200);
  const { access_token: expiredToken } = await shortLoginRes.json();

  await page.evaluate((tok) => {
    localStorage.setItem('platform.access_token', tok);
  }, expiredToken);

  // Déclencher un appel protégé (navigation vers dashboard -> GET /api/projects/ -> 401)
  await page.goto(`${cfg.portalUrl}/app/dashboard`);
  await page.waitForURL(/\/login/);
  await expect(page.getByText(/Session expirée/i)).toBeVisible();

  // Reconnexion -> retour sur la page d'origine (/app/dashboard)
  await page.getByPlaceholder('nom@exemple.com').fill(user.email);
  await page.getByPlaceholder('••••••••').fill(user.password);
  await Promise.all([
    page.waitForURL(/\/app\/dashboard/),
    page.getByRole('button', { name: /Se connecter/i }).click(),
  ]);

  // Partie B : jeton altéré dans localStorage
  await page.evaluate(() => {
    localStorage.setItem('platform.access_token', 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0YW1wZXIifQ.invalidsig');
  });
  await page.reload();
  await page.waitForURL(/\/login/);
  await expect(page.getByText(/Session expirée/i)).toBeVisible();

  const storedAfter401 = await page.evaluate(() => localStorage.getItem('platform.access_token'));
  expect(storedAfter401).toBeNull();
});
