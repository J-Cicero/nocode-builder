import fs from 'fs';
import { execFileSync } from 'child_process';
import { test, expect } from '@playwright/test';
import { loadE2EConfig, uniqueId, loginViaUi } from './helpers.mjs';

test('S1 — Parcours nominal : inscription, connexion, 3 modèles, PATCH section, export ZIP vérifié', async ({ page }) => {
  const cfg = loadE2EConfig();
  const uid = uniqueId('s1');
  const email = `${uid}@example.com`;
  const password = `Strong!${uid}99`;

  // 1. Inscription via UI
  await page.goto(`${cfg.portalUrl}/auth/signup`);
  const textInputs = page.locator('input[type="text"]');
  const textCount = await textInputs.count();
  for (let i = 0; i < textCount; i++) {
    await textInputs.nth(i).fill(i === 0 ? 'Alice' : 'Dupont');
  }
  await page.locator('input[type="email"]').first().fill(email);
  const pwdInputs = page.locator('input[type="password"]');
  const pwdCount = await pwdInputs.count();
  for (let i = 0; i < pwdCount; i++) {
    await pwdInputs.nth(i).fill(password);
  }
  await Promise.all([
    page.waitForURL(/\/app\/dashboard/),
    page.locator('button[type="submit"]').click(),
  ]);
  await expect(page.getByText(/Que construisez-vous aujourd'hui/i)).toBeVisible();

  // 2. Déconnexion puis reconnexion via /login
  await page.locator('nav button').last().click();
  await Promise.all([
    page.waitForURL(/\/login/),
    page.getByRole('button', { name: /Déconnexion/i }).click(),
  ]);
  await loginViaUi(page, cfg.portalUrl, email, password);
  await expect(page).toHaveURL(/\/app\/dashboard/);

  // 3. Instanciation des 3 modèles depuis la modale Nouveau Projet
  let lastProjectId = null;
  for (let idx = 0; idx < 3; idx++) {
    await page.goto(`${cfg.portalUrl}/app/dashboard`);
    await page.getByRole('button', { name: /Nouveau Projet/i }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    const templateButtons = dialog.locator('form button[type="button"]').filter({ hasText: /tables/i });
    await expect(templateButtons).toHaveCount(3);
    await templateButtons.nth(idx).click();
    await dialog.getByLabel(/Nom du projet/i).fill(`Projet S1 Modèle ${idx + 1} ${uid}`);
    await Promise.all([
      page.waitForURL(/\/app\/editor\/[0-9a-f-]+/i),
      dialog.getByRole('button', { name: /Créer depuis ce modèle/i }).click(),
    ]);
    const match = page.url().match(/\/app\/editor\/([^/?#]+)/);
    expect(match).not.toBeNull();
    lastProjectId = match[1];
  }

  // 4. Modifier le titre d'une section (PATCH réel via le token de session) et recharger
  const patchedTitle = `Titre Vérifié S1 ${uid}`;
  const token = await page.evaluate(() => localStorage.getItem('platform.access_token'));
  expect(token).toBeTruthy();
  const ifaceRes = await fetch(`${cfg.gatewayUrl}/api/nocode/api/interface/${lastProjectId}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(ifaceRes.status).toBe(200);
  const ifaceData = await ifaceRes.json();
  const firstSec = ifaceData.pages.flatMap((p) => p.sections || [])[0];
  expect(firstSec?.tracking_id).toBeTruthy();

  const patchRes = await fetch(`${cfg.gatewayUrl}/api/nocode/api/interface/sections/${firstSec.tracking_id}`, {
    method: 'PATCH',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ title: patchedTitle, config: { ...(firstSec.config || {}), title: patchedTitle } }),
  });
  expect(patchRes.status).toBe(200);

  // 5. Export ZIP depuis le panneau d'export dans l'éditeur
  await page.reload();
  await expect(page.getByText(`Projet S1 Modèle 3 ${uid}`)).toBeVisible();
  await page.getByRole('button', { name: /Télécharger le projet/i }).first().click();
  await expect(page.getByRole('heading', { name: /Export et Aperçu/i })).toBeVisible();
  const panelBtn = page.getByRole('button', { name: /Télécharger le projet/i }).nth(1);
  await expect(panelBtn).toBeEnabled();

  const [download] = await Promise.all([
    page.waitForEvent('download'),
    panelBtn.click(),
  ]);
  const dlPath = await download.path();
  expect(dlPath).toBeTruthy();
  const zipBuf = fs.readFileSync(dlPath);
  expect(zipBuf.slice(0, 2).toString('ascii')).toBe('PK');

  // Vérifier contenu réel du ZIP : README.md, docker-compose.yml, titre PATCHé dans site.config.json
  const pyCheck = execFileSync(
    cfg.pythonBin,
    [
      '-c',
      `import json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as zf:
    names = set(zf.namelist())
    assert 'README.md' in names, 'README.md missing'
    assert 'docker-compose.yml' in names, 'docker-compose.yml missing'
    site = zf.read('frontend/src/site.config.json').decode('utf-8')
    assert sys.argv[2] in site, 'patched title missing in site.config.json'
print('ZIP_OK')`,
      dlPath,
      patchedTitle,
    ],
    { encoding: 'utf-8' }
  );
  expect(pyCheck).toContain('ZIP_OK');
});
