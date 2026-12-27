import fs from 'fs';
import path from 'path';
import crypto from 'crypto';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const ROOT_DIR = path.resolve(__dirname, '..', '..', '..');
export const OUT_E2E_DIR = path.join(ROOT_DIR, 'tests', 'acceptance', 'out', 'e2e');

export function loadE2EConfig() {
  const cfgPath = process.env.E2E_CONFIG_FILE || path.join(OUT_E2E_DIR, 'runtime_config.json');
  if (!fs.existsSync(cfgPath)) {
    throw new Error(`Fichier de configuration E2E introuvable : ${cfgPath}`);
  }
  return JSON.parse(fs.readFileSync(cfgPath, 'utf-8'));
}

export function uniqueId(prefix = 'e2e') {
  return `${prefix}_${crypto.randomBytes(4).toString('hex')}`;
}

export async function loginViaUi(page, portalUrl, email, password) {
  await page.goto(`${portalUrl}/login`);
  await page.getByPlaceholder('nom@exemple.com').fill(email);
  await page.getByPlaceholder('••••••••').fill(password);
  await Promise.all([
    page.waitForURL((u) => !u.pathname.includes('/login')),
    page.getByRole('button', { name: /Se connecter/i }).click(),
  ]);
}

export async function registerViaApi(gatewayUrl, prefix = 'user') {
  const id = uniqueId(prefix);
  const email = `${id}@example.com`;
  const password = `E2ePass!${id}`;
  const res = await fetch(`${gatewayUrl}/api/iam/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password, name: 'Test', surname: id }),
  });
  if (!res.ok) {
    throw new Error(`registerViaApi failed (${res.status}): ${await res.text()}`);
  }
  return { email, password };
}
