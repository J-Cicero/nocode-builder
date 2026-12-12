/**
 * Lot 11d — Intégration réelle sous Node des MÊMES modules frontend/portal-user/src/api/*.js
 * contre la pile backend réelle (gateway -> svc-iam + svc-nocode-core + fake_ai.py).
 * Vérifie >= 40 appels HTTP réels.
 */
import assert from 'assert';
import crypto from 'crypto';
import { configureClient, setTokens, clearTokens } from '../../frontend/portal-user/src/api/client.js';
import authApi from '../../frontend/portal-user/src/api/authApi.js';
import projectsApi from '../../frontend/portal-user/src/api/projectsApi.js';
import templatesApi from '../../frontend/portal-user/src/api/templatesApi.js';
import schemaApi from '../../frontend/portal-user/src/api/schemaApi.js';
import interfaceApi from '../../frontend/portal-user/src/api/interfaceApi.js';
import aiApi from '../../frontend/portal-user/src/api/aiApi.js';
import generatorApi from '../../frontend/portal-user/src/api/generatorApi.js';

const gwBase = (process.env.GATEWAY_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const ncBase = (process.env.NOCODE_URL || gwBase).replace(/\/+$/, '');
let realHttpCalls = 0;

const countedFetch = async (url, opts) => {
  realHttpCalls++;
  return fetch(url, opts);
};

configureClient({
  apiBaseUrl: `${gwBase}/api/nocode/api`,
  iamBaseUrl: `${gwBase}/api/iam`,
  fetchImpl: countedFetch,
  timeoutMs: 90000,
});

const uid = crypto.randomBytes(4).toString('hex');
const email = `lot11_int_${uid}@example.com`;
const password = `Lot11Pass!${uid}`;

// 1. Register + login + me
await authApi.register({ email, password, name: 'Lot11', surname: 'Int' });
const loginRes = await authApi.login(email, password);
assert.ok(loginRes.data.access_token);
const meRes = await authApi.me();
assert.strictEqual(meRes.data.email, email);

// 2. Liste des modèles + instanciation des 3 modèles + lecture schéma/interface
const { data: templates } = await templatesApi.list();
assert.strictEqual(templates.length, 3, `Attendu 3 modèles, obtenu ${templates.length}`);
const instantiatedIds = [];
for (const tpl of templates) {
  const { data: created } = await templatesApi.instantiate(tpl.id, { name: `L11 ${tpl.id} ${uid}` });
  assert.ok(created.tracking_id);
  instantiatedIds.push(created.tracking_id);
  const { data: sch } = await schemaApi.getSchema(created.tracking_id);
  assert.ok(Array.isArray(sch.tables) && sch.tables.length > 0);
  const { data: iface } = await interfaceApi.getInterface(created.tracking_id);
  assert.ok(Array.isArray(iface.pages) && iface.pages.length > 0);
}

// 3. PATCH d'une section puis relecture
const firstPid = instantiatedIds[0];
const { data: iface1 } = await interfaceApi.getInterface(firstPid);
const firstSection = iface1.pages.flatMap((p) => p.sections || [])[0];
assert.ok(firstSection?.tracking_id, 'Section introuvable');
const newTitle = `Titre Modifié Lot11 ${uid}`;
await interfaceApi.updateSection(firstSection.tracking_id, { title: newTitle });
const { data: iface1After } = await interfaceApi.getInterface(firstPid);
const reloadedSec = iface1After.pages.flatMap((p) => p.sections || []).find((s) => s.tracking_id === firstSection.tracking_id);
assert.strictEqual(reloadedSec.title, newTitle);

// 4. Projet vide -> generate-app (fixture pressing) -> 409 PROJECT_NOT_EMPTY -> replace=true -> échec invalid_json (état inchangé)
const { data: pressingProj } = await projectsApi.create({ name: `Pressing L11 ${uid}`, description: 'Pressing' });
const pId = pressingProj.tracking_id;
await aiApi.generateApp(pId, { description: 'Application pressing [[FIXTURE:pressing]]' });
const { data: pSch1 } = await schemaApi.getSchema(pId);
assert.strictEqual(pSch1.tables.length, 4);

// Sans replace -> 409 PROJECT_NOT_EMPTY
let got409 = false;
try {
  await aiApi.generateApp(pId, { description: 'Sans replace [[FIXTURE:pressing]]' });
} catch (err) {
  assert.strictEqual(err.status, 409);
  assert.strictEqual(err.code, 'PROJECT_NOT_EMPTY');
  got409 = true;
}
assert.ok(got409, 'PROJECT_NOT_EMPTY 409 attendu');

// Avec replace=true -> succès
await aiApi.generateApp(pId, { description: 'Avec replace [[FIXTURE:pressing]]' }, { replace: true });

// Échec simulé (invalid_json) -> 502 AI_INVALID_OUTPUT et projet inchangé
let got502 = false;
try {
  await aiApi.generateApp(pId, { description: 'Rollback [[MODE:invalid_json]]' }, { replace: true });
} catch (err) {
  assert.strictEqual(err.status, 502);
  assert.strictEqual(err.code, 'AI_INVALID_OUTPUT');
  got502 = true;
}
assert.ok(got502, 'AI_INVALID_OUTPUT 502 attendu');
const { data: pSchAfterFail } = await schemaApi.getSchema(pId);
assert.strictEqual(pSchAfterFail.tables.length, 4);

// 5. Export + téléchargement (taille > 0, signature ZIP 'PK') pour pressing + les 3 templates
for (const targetPid of [pId, ...instantiatedIds]) {
  const { data: gen } = await generatorApi.generate(targetPid, { nom: `Export_${uid}` });
  assert.ok(gen.tracking_id);
  const { data: blob } = await generatorApi.download(gen.tracking_id);
  const buf = Buffer.from(await blob.arrayBuffer());
  assert.ok(buf.length > 1000, 'Archive ZIP trop petite');
  assert.strictEqual(buf.slice(0, 2).toString('ascii'), 'PK', 'Signature ZIP PK absente');
  const { data: gensListRaw } = await generatorApi.list(targetPid);
  const gensList = Array.isArray(gensListRaw) ? gensListRaw : gensListRaw.generations;
  assert.ok(gensList.length >= 1);
}

// 6. Aperçu statique -> page servie
const { data: preview } = await generatorApi.deployPreview(pId);
const previewPath = preview.preview_url || `/public-deployments/${preview.deployment_id}/`;
const fullPreviewUrl = previewPath.startsWith('http') ? previewPath : `${ncBase}${previewPath}`;
const prevRes = await countedFetch(fullPreviewUrl);
assert.strictEqual(prevRes.status, 200, `Preview status=${prevRes.status}`);
const prevHtml = await prevRes.text();
assert.ok(prevHtml.includes('<!DOCTYPE html>') || prevHtml.includes('<html'));

// 7. Liste projets + lecture modèle IA + lecture individuelle + 401 sur jeton modifié
const { data: allProjsRaw } = await projectsApi.getAll();
const allProjs = Array.isArray(allProjsRaw) ? allProjsRaw : allProjsRaw.projects;
assert.ok(allProjs.length >= 4);
for (const pid of [pId, ...instantiatedIds]) {
  await projectsApi.getById(pid);
  await schemaApi.listTables(pid);
  await schemaApi.listRelations(pid);
}
await aiApi.getModels();

// 401 sur jeton falsifié
setTokens('eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJmYWtlIn0.badsignature', 'ref');
let got401 = false;
try {
  await projectsApi.getAll();
} catch (err) {
  assert.strictEqual(err.status, 401);
  got401 = true;
}
assert.ok(got401, '401 attendu sur jeton falsifié');
clearTokens();

assert.ok(realHttpCalls >= 40, `Attendu >= 40 appels HTTP réels, obtenu ${realHttpCalls}`);
console.log(`LOT11_INTEGRATION_PASS real_http_calls=${realHttpCalls}`);
