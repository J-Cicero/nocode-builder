import { test, expect } from '@playwright/test';
import { loadE2EConfig, uniqueId } from './helpers.mjs';

test('S7 — Application exportée : inscription, création ligne, rechargement, déconnexion, route protégée, 0 erreur console/réseau/domaine externe', async ({ page }) => {
  const cfg = loadE2EConfig();
  const uid = uniqueId('s7');
  const email = `exp_${uid}@example.com`;
  const password = `ExportPass!${uid}`;

  const consoleErrors = [];
  const pageErrors = [];
  const failedRequests = [];
  const externalHosts = [];

  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', (err) => pageErrors.push(String(err)));
  page.on('requestfailed', (req) => failedRequests.push(`${req.method()} ${req.url()} (${req.failure()?.errorText})`));
  page.on('request', (req) => {
    try {
      const host = new URL(req.url()).hostname;
      if (host && host !== '127.0.0.1' && host !== 'localhost') {
        externalHosts.push(req.url());
      }
    } catch {
      // data: / blob: URLs
    }
  });

  // 1. Inscription sur l'application exportée (#/register)
  await page.goto(`${cfg.exportedWebUrl}/#/register`);
  await page.getByLabel(/Email/i).fill(email);
  await page.getByLabel(/Mot de passe/i).fill(password);
  await Promise.all([
    page.waitForURL(/#\/login/),
    page.getByRole('button', { name: /Créer|inscrire/i }).click(),
  ]);

  // 2. Connexion (#/login)
  await page.getByLabel(/Email/i).fill(email);
  await page.getByLabel(/Mot de passe/i).fill(password);
  await Promise.all([
    page.waitForURL((u) => !u.hash.includes('/login')),
    page.getByRole('button', { name: /Se connecter/i }).click(),
  ]);
  await expect(page.getByRole('button', { name: /Déconnexion/i })).toBeVisible();

  // 3. Naviguer vers la page avec formulaire (ex. /clients ou page contenant un form) et créer une ligne
  const navLinks = page.locator('nav a');
  const linkCount = await navLinks.count();
  let formSubmitted = false;
  const uniqueRowVal = `Client E2E ${uid}`;

  for (let i = 0; i < linkCount; i++) {
    const href = await navLinks.nth(i).getAttribute('href');
    if (!href || href.includes('login') || href.includes('register')) continue;
    await navLinks.nth(i).click();
    const forms = page.locator('main form');
    if ((await forms.count()) > 0) {
      const form = forms.first();
      const inputs = form.locator('input');
      const inCount = await inputs.count();
      for (let j = 0; j < inCount; j++) {
        const inp = inputs.nth(j);
        const type = (await inp.getAttribute('type')) || 'text';
        if (type === 'email') await inp.fill(`row_${uid}@example.com`);
        else if (type === 'number') await inp.fill('42');
        else if (type === 'date') await inp.fill('2026-12-12');
        else if (type === 'checkbox') await inp.check();
        else await inp.fill(j === 0 ? uniqueRowVal : `Val ${j} ${uid}`);
      }
      await Promise.all([
        page.waitForResponse((r) => r.request().method() === 'POST' && r.status() === 201),
        form.locator('button[type="submit"]').click(),
      ]);
      formSubmitted = true;
      break;
    }
  }
  expect(formSubmitted).toBe(true);
  await expect(page.getByText(uniqueRowVal)).toBeVisible();

  // 4. Rechargement -> donnée toujours présente
  await page.reload();
  await expect(page.getByText(uniqueRowVal)).toBeVisible();

  // Vérifier 0 erreur console, 0 pageerror, 0 requête échouée, 0 domaine externe sur tout le parcours authentifié
  expect(externalHosts, `Requêtes hors localhost: ${externalHosts.join(', ')}`).toEqual([]);
  expect(pageErrors, `Erreurs JS non gérées: ${pageErrors.join(', ')}`).toEqual([]);
  expect(failedRequests, `Requêtes échouées: ${failedRequests.join(', ')}`).toEqual([]);
  expect(consoleErrors, `Erreurs console: ${consoleErrors.join(', ')}`).toEqual([]);

  // 5. Déconnexion -> accès direct page protégée redirige vers #/login
  const currentUrl = page.url();
  await page.getByRole('button', { name: /Déconnexion/i }).click();
  await expect(page).toHaveURL(/#\/login/);

  await page.goto(currentUrl);
  await expect(page).toHaveURL(/#\/login/);
  expect(externalHosts, `Requêtes hors localhost: ${externalHosts.join(', ')}`).toEqual([]);
  expect(pageErrors, `Erreurs JS non gérées: ${pageErrors.join(', ')}`).toEqual([]);
});
