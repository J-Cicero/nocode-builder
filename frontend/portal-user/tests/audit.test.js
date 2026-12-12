import fs from 'fs';
import os from 'os';
import path from 'path';
import { describe, it, expect } from 'vitest';
import { auditDirectory } from '../scripts/frontend_audit.mjs';

describe('Lot 10a — Audit statique AST (frontend_audit.mjs)', () => {
  it('passe avec 0 violation sur le vrai dossier src/', () => {
    const srcDir = path.resolve(process.cwd(), 'src');
    const violations = auditDirectory(srcDir);
    expect(violations).toEqual([]);
  });

  it('auto-test : détecte les 9 règles sur des fixtures fautives et 0 sur un dossier propre', () => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'lot10-audit-selftest-'));
    try {
      // Dossier propre
      const cleanDir = path.join(tmp, 'clean');
      fs.mkdirSync(path.join(cleanDir, 'pages'), { recursive: true });
      fs.writeFileSync(
        path.join(cleanDir, 'router.jsx'),
        `import { Routes, Route } from 'react-router-dom';
         export default function R() { return <Routes><Route path="/" element={<div />} /></Routes>; }`
      );
      fs.writeFileSync(
        path.join(cleanDir, 'pages', 'Home.jsx'),
        `import { useState } from 'react';
         import { Link } from 'react-router-dom';
         export default function Home() {
           const [n, setN] = useState(0);
           return <div id="top"><Link to="/">Accueil</Link><a href="#top">Haut</a><button type="button" onClick={() => setN(n + 1)}>OK</button></div>;
         }`
      );
      expect(auditDirectory(cleanDir)).toEqual([]);

      // Dossier fautif avec 1 violation de CHAQUE règle (9 règles)
      const badDir = path.join(tmp, 'bad');
      fs.mkdirSync(path.join(badDir, 'pages'), { recursive: true });
      fs.writeFileSync(
        path.join(badDir, 'router.jsx'),
        `import { Routes, Route } from 'react-router-dom';
         export default function R() { return <Routes><Route path="/" element={<div />} /></Routes>; }`
      );
      fs.writeFileSync(
        path.join(badDir, 'pages', 'StubPage.jsx'),
        `export default function StubPage() { return <div>Stub</div>; }`
      );
      fs.writeFileSync(
        path.join(badDir, 'Broken.jsx'),
        `import { Link, useNavigate } from 'react-router-dom';
         export default function Broken() {
           const navigate = useNavigate();
           async function run() {
             try {
               await fetch('/api/test');
             } catch (e) {}
             console.log('token:', 'abc');
             navigate('/does-not-exist');
           }
           return (
             <div>
               <h1>Page</h1>
               <p>Bientôt disponible</p>
               <button>Dead</button>
               <a href="#missing-id">Lien mort</a>
               <Link to="/missing-route">Route absente</Link>
               <div dangerouslySetInnerHTML={{ __html: '<b>x</b>' }} />
               <button type="button" onClick={run}>Go</button>
             </div>
           );
         }`
      );

      const badViolations = auditDirectory(badDir);
      const foundRules = new Set(badViolations.map((v) => v.rule));
      const expectedRules = [
        'DEAD_BUTTON',
        'DEAD_ANCHOR',
        'UNKNOWN_ROUTE',
        'STUB_ROUTE_PAGE',
        'EMPTY_OR_LOG_CATCH',
        'RAW_HTTP_OUTSIDE_API',
        'FORBIDDEN_TEXT',
        'DANGEROUS_HTML',
        'SECRET_CONSOLE_LOG',
      ];
      for (const rule of expectedRules) {
        expect(foundRules.has(rule), `Règle non détectée : ${rule}`).toBe(true);
      }
      expect(foundRules.size).toBe(expectedRules.length);
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  });
});
