#!/usr/bin/env node
/**
 * Audit statique AST (@babel/parser + @babel/traverse) pour frontend/portal-user (Lot 10).
 *
 * Règles vérifiées (FAIL avec fichier:ligne et nom de règle) :
 *   1. DEAD_BUTTON       : <button> sans onClick, sans type="submit" dans un <form> avec onSubmit, ni disabled
 *   2. DEAD_ANCHOR       : <a href="#"> ou <a href="#x"> sans élément id="x" dans l'application
 *   3. UNKNOWN_ROUTE     : <Link to="..."> ou navigate("...") vers un chemin absent du routeur
 *   4. STUB_ROUTE_PAGE   : composant de route dans pages/ avec un seul élément et aucun hook (hors NotFoundPage)
 *   5. EMPTY_OR_LOG_CATCH: bloc catch vide ou limité à console.*
 *   6. RAW_HTTP_OUTSIDE_API: appel fetch() ou axios hors src/api/
 *   7. FORBIDDEN_TEXT    : textes visibles « bientôt », « coming soon », « Lorem », « TODO », ou <h1>Page</h1>
 *   8. DANGEROUS_HTML    : utilisation de dangerouslySetInnerHTML
 *   9. SECRET_CONSOLE_LOG: console.* contenant token, password ou email
 */
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import * as parser from '@babel/parser';
import traverseModule from '@babel/traverse';

const traverse = traverseModule.default || traverseModule;

const FORBIDDEN_TEXT_RE = /\b(bient[oô]t|coming\s+soon|lorem|todo)\b/i;
const SECRET_CONSOLE_RE = /\b(token|password|passwd|mot_de_passe|email)\b/i;

function walkFiles(dir, out = []) {
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name === 'build' || entry.name === 'dist') continue;
      walkFiles(full, out);
    } else if (/\.(js|jsx)$/.test(entry.name) && !entry.name.endsWith('.test.js') && !entry.name.endsWith('.test.jsx')) {
      out.push(full);
    }
  }
  return out;
}

function parseFile(filePath) {
  const code = fs.readFileSync(filePath, 'utf-8');
  return {
    code,
    ast: parser.parse(code, {
      sourceType: 'module',
      plugins: ['jsx', 'classProperties', 'optionalChaining', 'nullishCoalescingOperator'],
    }),
  };
}

function extractRouterPaths(rootDir) {
  const routerFile = path.join(rootDir, 'router.jsx');
  const routePatterns = [];
  if (!fs.existsSync(routerFile)) return routePatterns;
  const { ast } = parseFile(routerFile);
  traverse(ast, {
    JSXOpeningElement(p) {
      if (p.node.name?.name !== 'Route') return;
      for (const attr of p.node.attributes) {
        if (attr.type === 'JSXAttribute' && attr.name?.name === 'path' && attr.value?.type === 'StringLiteral') {
          const val = attr.value.value;
          if (val !== '*') routePatterns.push(val);
        }
      }
    },
  });
  return routePatterns;
}

function matchesAnyRoute(targetPath, routePatterns) {
  if (!targetPath || !routePatterns.length) return true;
  if (typeof targetPath !== 'string' || !targetPath.startsWith('/')) return true;
  const clean = targetPath.split('?')[0].split('#')[0].replace(/\/+$/, '') || '/';
  for (const pattern of routePatterns) {
    const cleanPat = pattern.replace(/\/+$/, '') || '/';
    const regexStr =
      '^' +
      cleanPat
        .split('/')
        .map((seg) => (seg.startsWith(':') ? '[^/]+' : seg.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))
        .join('/') +
      '$';
    if (new RegExp(regexStr).test(clean)) return true;
  }
  return false;
}

function getJsxAttr(openingEl, name) {
  return openingEl.attributes.find((a) => a.type === 'JSXAttribute' && a.name?.name === name);
}

function getStringAttrValue(attr) {
  if (!attr || !attr.value) return null;
  if (attr.value.type === 'StringLiteral') return attr.value.value;
  if (attr.value.type === 'JSXExpressionContainer' && attr.value.expression?.type === 'StringLiteral') {
    return attr.value.expression.value;
  }
  return null;
}

function hasFormWithOnSubmitAncestor(pathNode) {
  let cur = pathNode.parentPath;
  while (cur) {
    if (cur.node?.type === 'JSXElement') {
      const name = cur.node.openingElement?.name?.name;
      if (name === 'form' && getJsxAttr(cur.node.openingElement, 'onSubmit')) {
        return true;
      }
    }
    cur = cur.parentPath;
  }
  return false;
}

export function auditDirectory(targetDir) {
  const absRoot = path.resolve(targetDir);
  const files = walkFiles(absRoot);
  const routePatterns = extractRouterPaths(absRoot);

  // Pass 1: collect all HTML id="..." values across the app
  const declaredIds = new Set();
  const parsedFiles = [];
  for (const file of files) {
    const parsed = parseFile(file);
    parsedFiles.push({ file, ...parsed });
    traverse(parsed.ast, {
      JSXOpeningElement(p) {
        const idAttr = getJsxAttr(p.node, 'id');
        const val = getStringAttrValue(idAttr);
        if (val) declaredIds.add(val);
      },
    });
  }

  const violations = [];
  const add = (rule, file, line, detail) => {
    violations.push({
      rule,
      file: path.relative(absRoot, file).replace(/\\/g, '/'),
      line: line || 1,
      detail,
    });
  };

  for (const { file, code, ast } of parsedFiles) {
    const rel = path.relative(absRoot, file).replace(/\\/g, '/');
    const isApiDir = rel.startsWith('api/') || rel === 'api';

    // Rule 4: stub route page check (only files in pages/ except NotFoundPage.jsx)
    if (rel.startsWith('pages/') && !rel.endsWith('NotFoundPage.jsx')) {
      let hookCount = 0;
      let jsxElementCount = 0;
      let hasRouterLinkOrNavigate = false;
      traverse(ast, {
        CallExpression(p) {
          const callee = p.node.callee;
          const name = callee.type === 'Identifier' ? callee.name : callee.property?.name;
          if (name && /^use[A-Z]/.test(name)) hookCount++;
        },
        JSXElement(p) {
          jsxElementCount++;
          const tag = p.node.openingElement?.name?.name;
          if (tag === 'Link' || tag === 'Navigate') hasRouterLinkOrNavigate = true;
        },
      });
      if (hookCount === 0 && jsxElementCount <= 1 && !hasRouterLinkOrNavigate) {
        add('STUB_ROUTE_PAGE', file, 1, 'Composant de route stub (<=1 élément JSX et aucun hook)');
      }
    }

    traverse(ast, {
      // Rule 1: DEAD_BUTTON & Rule 2: DEAD_ANCHOR & Rule 3: UNKNOWN_ROUTE (<Link>) & Rule 8: DANGEROUS_HTML
      JSXOpeningElement(p) {
        const tag = p.node.name?.name;
        const line = p.node.loc?.start?.line;

        for (const attr of p.node.attributes) {
          if (attr.type === 'JSXAttribute' && attr.name?.name === 'dangerouslySetInnerHTML') {
            add('DANGEROUS_HTML', file, attr.loc?.start?.line || line, 'dangerouslySetInnerHTML interdit');
          }
        }

        if (tag === 'button') {
          const hasOnClick = Boolean(getJsxAttr(p.node, 'onClick'));
          const hasSpread = p.node.attributes.some((a) => a.type === 'JSXSpreadAttribute');
          const hasDisabled = Boolean(getJsxAttr(p.node, 'disabled'));
          const typeVal = getStringAttrValue(getJsxAttr(p.node, 'type'));
          const isSubmitInForm = typeVal === 'submit' && hasFormWithOnSubmitAncestor(p);
          if (!hasOnClick && !hasSpread && !hasDisabled && !isSubmitInForm) {
            add('DEAD_BUTTON', file, line, '<button> sans onClick, sans type="submit" dans un <form onSubmit>, ni disabled');
          }
        }

        if (tag === 'a') {
          const hrefVal = getStringAttrValue(getJsxAttr(p.node, 'href'));
          if (hrefVal === '#') {
            add('DEAD_ANCHOR', file, line, '<a href="#"> sans cible');
          } else if (hrefVal && hrefVal.startsWith('#')) {
            const targetId = hrefVal.slice(1);
            if (!declaredIds.has(targetId)) {
              add('DEAD_ANCHOR', file, line, `<a href="${hrefVal}"> sans élément id="${targetId}" dans l'application`);
            }
          }
        }

        if (tag === 'Link' && routePatterns.length > 0) {
          const toVal = getStringAttrValue(getJsxAttr(p.node, 'to'));
          if (toVal && toVal.startsWith('/') && !matchesAnyRoute(toVal, routePatterns)) {
            add('UNKNOWN_ROUTE', file, line, `<Link to="${toVal}"> absent du routeur`);
          }
        }
      },

      // Rule 7: FORBIDDEN_TEXT in JSXText & standalone <h1>Page</h1>
      JSXText(p) {
        const txt = p.node.value.trim();
        if (!txt) return;
        if (FORBIDDEN_TEXT_RE.test(txt)) {
          add('FORBIDDEN_TEXT', file, p.node.loc?.start?.line, `Texte interdit détecté : "${txt.slice(0, 60)}"`);
        }
      },
      JSXElement(p) {
        const tag = p.node.openingElement?.name?.name;
        if (tag === 'h1') {
          const text = p.node.children
            .filter((c) => c.type === 'JSXText')
            .map((c) => c.value.trim())
            .join(' ')
            .trim();
          if (text === 'Page') {
            add('FORBIDDEN_TEXT', file, p.node.loc?.start?.line, '<h1>Page</h1> seul interdit');
          }
        }
      },

      // Rule 5: EMPTY_OR_LOG_CATCH
      CatchClause(p) {
        const stmts = p.node.body?.body || [];
        const line = p.node.loc?.start?.line;
        if (stmts.length === 0) {
          add('EMPTY_OR_LOG_CATCH', file, line, 'Bloc catch vide');
          return;
        }
        const isConsoleOnly = stmts.every(
          (st) =>
            st.type === 'ExpressionStatement' &&
            st.expression?.type === 'CallExpression' &&
            st.expression.callee?.type === 'MemberExpression' &&
            st.expression.callee.object?.name === 'console'
        );
        if (isConsoleOnly) {
          add('EMPTY_OR_LOG_CATCH', file, line, 'Bloc catch limité à console.*');
        }
      },

      // Rule 3: navigate(...) & Rule 6: RAW_HTTP_OUTSIDE_API & Rule 9: SECRET_CONSOLE_LOG
      CallExpression(p) {
        const line = p.node.loc?.start?.line;
        const callee = p.node.callee;

        if (callee.type === 'Identifier' && callee.name === 'navigate' && routePatterns.length > 0) {
          const firstArg = p.node.arguments[0];
          if (firstArg?.type === 'StringLiteral' && firstArg.value.startsWith('/')) {
            if (!matchesAnyRoute(firstArg.value, routePatterns)) {
              add('UNKNOWN_ROUTE', file, line, `navigate("${firstArg.value}") absent du routeur`);
            }
          }
        }

        if (!isApiDir) {
          if (callee.type === 'Identifier' && (callee.name === 'fetch' || callee.name === 'axios')) {
            add('RAW_HTTP_OUTSIDE_API', file, line, `Appel ${callee.name}() hors src/api/`);
          }
          if (
            callee.type === 'MemberExpression' &&
            callee.object?.type === 'Identifier' &&
            callee.object.name === 'axios'
          ) {
            add('RAW_HTTP_OUTSIDE_API', file, line, 'Appel axios.* hors src/api/');
          }
        }

        if (
          callee.type === 'MemberExpression' &&
          callee.object?.type === 'Identifier' &&
          callee.object.name === 'console'
        ) {
          const snippet = code.slice(p.node.start, p.node.end);
          if (SECRET_CONSOLE_RE.test(snippet)) {
            add('SECRET_CONSOLE_LOG', file, line, `console.* sensible détecté : ${snippet.slice(0, 80)}`);
          }
        }
      },
    });
  }

  return violations;
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const target = process.argv[2] || path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'src');
  const violations = auditDirectory(target);
  if (violations.length > 0) {
    for (const v of violations) {
      console.error(`[${v.rule}] ${v.file}:${v.line} — ${v.detail}`);
    }
    console.error(`AUDIT FAILED: ${violations.length} violation(s) détectée(s).`);
    process.exit(1);
  }
  console.log(`AUDIT PASS: 0 violation dans ${target}`);
}
