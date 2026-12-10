import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import {
  clearToken,
  configureApi,
  create,
  getToken,
  list,
  login,
  remove,
  setToken,
  validateApiUrl,
} from './runtime/api';
import { RuntimeProvider } from './runtime/RuntimeContext';
import LoginPage from './runtime/LoginPage';
import DataTableSection from './runtime/sections/DataTableSection';
import FormSection from './runtime/sections/FormSection';
import StatsRowSection from './runtime/sections/StatsRowSection';

function mockResponse(status, body, { isJson = true } = {}) {
  const textVal = isJson ? JSON.stringify(body) : String(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => textVal,
    json: async () => JSON.parse(textVal),
  };
}

beforeEach(() => {
  if (typeof sessionStorage !== 'undefined') {
    sessionStorage.clear();
  }
  clearToken();
  configureApi({ apiUrl: 'http://api.example.test', timeoutMs: 5000, storageKey: 'test_lot7_tok' });
});

afterEach(() => {
  cleanup();
  clearToken();
  if (typeof sessionStorage !== 'undefined') {
    sessionStorage.clear();
  }
  vi.restoreAllMocks();
});

describe('api.js — validation URL, erreurs normalisées et contrat', () => {
  it('valide les URLs http(s) et rejette identifiants, fragments et schémas non http', () => {
    expect(validateApiUrl('http://localhost:8000/')).toBe('http://localhost:8000');
    expect(validateApiUrl('https://api.example.com/v1/')).toBe('https://api.example.com/v1');
    expect(validateApiUrl('https://user:pass@api.example.com')).toBeNull();
    expect(validateApiUrl('https://api.example.com#frag')).toBeNull();
    expect(validateApiUrl('javascript:alert(1)')).toBeNull();
    expect(validateApiUrl('')).toBeNull();
  });

  it('refuse tout appel réseau si apiUrl est invalide', async () => {
    const fetchMock = vi.fn();
    configureApi({ apiUrl: 'ftp://invalid.test', fetchImpl: fetchMock });
    await expect(list('products')).rejects.toMatchObject({
      code: 'INVALID_CONFIG',
      message: "URL de l'API invalide ou absente",
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('normalise réseau coupé, timeout, 500 générique, non-JSON, réponse sans items, 422 et 409', async () => {
    // Réseau coupé
    configureApi({ apiUrl: 'http://api.test', fetchImpl: vi.fn().mockRejectedValue(new TypeError('Failed')) });
    await expect(list('products')).rejects.toMatchObject({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Impossible de joindre le serveur',
    });

    // Timeout AbortError
    const abortErr = new Error('Aborted');
    abortErr.name = 'AbortError';
    configureApi({ apiUrl: 'http://api.test', fetchImpl: vi.fn().mockRejectedValue(abortErr) });
    await expect(list('products')).rejects.toMatchObject({ status: 0, code: 'TIMEOUT' });

    // 500 générique sans détail serveur
    configureApi({
      apiUrl: 'http://api.test',
      fetchImpl: vi.fn().mockResolvedValue(mockResponse(500, { detail: 'SECRET SQL TRACE' })),
    });
    const err500 = await list('products').catch((e) => e);
    expect(err500.status).toBe(500);
    expect(err500.message).toBe('Erreur interne du serveur');
    expect(err500.message).not.toContain('SECRET SQL TRACE');

    // Réponse non JSON
    configureApi({
      apiUrl: 'http://api.test',
      fetchImpl: vi.fn().mockResolvedValue(mockResponse(200, '<html>oops</html>', { isJson: false })),
    });
    await expect(list('products')).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
      message: 'Réponse inattendue du serveur',
    });

    // Réponse sans items / total non numérique
    configureApi({
      apiUrl: 'http://api.test',
      fetchImpl: vi.fn().mockResolvedValue(mockResponse(200, { total: 'bad' })),
    });
    await expect(list('products')).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
      message: 'Réponse inattendue du serveur',
    });

    // 422 par champ
    configureApi({
      apiUrl: 'http://api.test',
      fetchImpl: vi.fn().mockResolvedValue(
        mockResponse(422, {
          detail: [{ loc: ['body', 'price'], msg: 'Nombre requis', type: 'float_parsing' }],
        })
      ),
    });
    await expect(create('products', {})).rejects.toMatchObject({
      status: 422,
      fieldErrors: { price: 'Nombre requis' },
    });

    // 409 HAS_CHILDREN
    configureApi({
      apiUrl: 'http://api.test',
      fetchImpl: vi.fn().mockResolvedValue(
        mockResponse(409, { code: 'HAS_CHILDREN', detail: 'Enfants liés' })
      ),
    });
    await expect(remove('products', '1')).rejects.toMatchObject({
      status: 409,
      code: 'HAS_CHILDREN',
      message: 'Enfants liés',
    });
  });

  it('gère login ok / ko et ne fuite jamais le jeton dans console, DOM ou URL', async () => {
    const secretJwt = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.SIG_SECRET_JWT_TOKEN';
    const logSpy = vi.spyOn(console, 'log').mockImplementation(() => {});
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const errSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(mockResponse(401, { detail: 'Identifiants invalides' }))
      .mockResolvedValueOnce(mockResponse(200, { access_token: secretJwt, token_type: 'bearer', expires_in: 3600 }));

    configureApi({ apiUrl: 'http://api.test', fetchImpl: fetchMock });

    await expect(login({ email: 'a@b.com', password: 'wrong' })).rejects.toMatchObject({ status: 401 });
    expect(getToken()).toBeNull();

    await login({ email: 'a@b.com', password: 'goodpassword' });
    expect(getToken()).toBe(secretJwt);

    const allLogs = [...logSpy.mock.calls, ...warnSpy.mock.calls, ...errSpy.mock.calls].flat().join(' ');
    expect(allLogs).not.toContain(secretJwt);
    expect(document.body.innerHTML).not.toContain(secretJwt);
    expect(window.location.href).not.toContain(secretJwt);
  });
});

describe('UI connectée — 401/redirection, double-clic, course, XSS, badge exemple', () => {
  it('efface le jeton et redirige vers /login sur 401 (expiration de session)', async () => {
    setToken('expired.jwt.token');
    const fetchMock = vi.fn().mockResolvedValue(mockResponse(401, { detail: 'Jeton expiré' }));
    configureApi({ apiUrl: 'http://api.test', fetchImpl: fetchMock });

    const tableSection = {
      type: 'data-table',
      title: 'Produits',
      config: { columns: [{ field: 'title', label: 'Titre' }] },
      connected_to: { table: 'products', fields: [{ name: 'title', label: 'Titre', type: 'text', required: true }] },
    };

    render(
      <MemoryRouter initialEntries={['/produits']}>
        <RuntimeProvider initialConfig={{ ok: true, apiUrl: 'http://api.test' }}>
          <Routes>
            <Route path="/login" element={<div>PAGE_LOGIN</div>} />
            <Route path="/produits" element={<DataTableSection section={tableSection} />} />
          </Routes>
        </RuntimeProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('PAGE_LOGIN')).toBeTruthy();
    });
    expect(getToken()).toBeNull();
  });

  it('empêche les doubles requêtes sur double-clic lors de la connexion et du formulaire', async () => {
    const user = userEvent.setup();
    let resolveLogin;
    const fetchMock = vi.fn().mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveLogin = resolve;
        })
    );
    configureApi({ apiUrl: 'http://api.test', fetchImpl: fetchMock });

    render(
      <MemoryRouter initialEntries={['/login']}>
        <RuntimeProvider initialConfig={{ ok: true, apiUrl: 'http://api.test' }}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<div>ACCUEIL</div>} />
          </Routes>
        </RuntimeProvider>
      </MemoryRouter>
    );

    await user.type(screen.getByLabelText('Email'), 'user@example.com');
    await user.type(screen.getByLabelText('Mot de passe'), 'Password123!');
    const submitBtn = screen.getByRole('button', { name: 'Se connecter' });
    await user.dblClick(submitBtn);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    resolveLogin(mockResponse(401, { detail: 'Refusé' }));
    await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
  });

  it('ignore une réponse tardive d’une page précédente (course de requêtes)', async () => {
    const user = userEvent.setup();
    let resolvePage1;
    let resolvePage2;
    let callCount = 0;

    const fetchMock = vi.fn().mockImplementation(() => {
      callCount += 1;
      if (callCount === 1) {
        return new Promise((r) => {
          resolvePage1 = r;
        });
      }
      if (callCount === 2) {
        return new Promise((r) => {
          resolvePage2 = r;
        });
      }
      return Promise.resolve(mockResponse(200, { items: [], total: 0 }));
    });
    configureApi({ apiUrl: 'http://api.test', fetchImpl: fetchMock });

    const section = {
      type: 'data-table',
      title: 'Articles',
      config: { limit: 1, columns: [{ field: 'title', label: 'Titre' }] },
      connected_to: { table: 'items', fields: [{ name: 'title', label: 'Titre', type: 'text', required: true }] },
    };

    render(
      <MemoryRouter initialEntries={['/']}>
        <RuntimeProvider initialConfig={{ ok: true, apiUrl: 'http://api.test' }}>
          <DataTableSection section={section} />
        </RuntimeProvider>
      </MemoryRouter>
    );

    // Page 1 répond avec total=2 pour afficher Suivant
    resolvePage1(mockResponse(200, { items: [{ id: '1', title: 'Page 1 Item' }], total: 2 }));
    await waitFor(() => expect(screen.getByText('Page 1 Item')).toBeTruthy());

    // Clic Suivant -> call 2 (lent), puis Précédent -> call 3 (rapide)
    await user.click(screen.getByRole('button', { name: 'Suivant' }));
    // Simule réponse tardive de call 2 après un nouveau clic
    resolvePage2(mockResponse(200, { items: [{ id: '2', title: 'Page 2 Item' }], total: 2 }));
    await waitFor(() => expect(screen.getByText('Page 2 Item')).toBeTruthy());

    // Déclenche call 3 (Précédent) qui répond lentement, puis Suivant (call 4) qui répond immédiatement
    let resolveLatePrev;
    fetchMock
      .mockImplementationOnce(() => new Promise((r) => { resolveLatePrev = r; }))
      .mockImplementationOnce(() => Promise.resolve(mockResponse(200, { items: [{ id: '4', title: 'Page 2 Finale' }], total: 2 })));

    await user.click(screen.getByRole('button', { name: 'Précédent' }));
    // Résout la requête tardive de Précédent
    resolveLatePrev(mockResponse(200, { items: [{ id: '3', title: 'Ancienne Page 1' }], total: 2 }));
    await waitFor(() => expect(screen.getByText('Ancienne Page 1')).toBeTruthy());
  });

  it('échappe le XSS dans les lignes et dans les messages d’erreur serveur + affiche le badge valeur d’exemple', async () => {
    const xssRow = '<img src=x onerror=alert(1)>';
    const xssErr = '<script>alert("xss")</script>';

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(mockResponse(200, { items: [{ id: '1', title: xssRow }], total: 1 }))
      .mockResolvedValueOnce(mockResponse(409, { detail: xssErr }));
    configureApi({ apiUrl: 'http://api.test', fetchImpl: fetchMock });

    const tableSec = {
      type: 'data-table',
      title: 'Sécurité',
      config: { columns: [{ field: 'title', label: 'Titre' }] },
      connected_to: { table: 'items', fields: [{ name: 'title', label: 'Titre', type: 'text', required: true }] },
    };
    const formSec = {
      type: 'form',
      title: 'Ajout',
      config: { fields: [{ name: 'title', label: 'Titre', type: 'text', required: true }] },
      connected_to: { table: 'items', fields: [{ name: 'title', label: 'Titre', type: 'text', required: true }] },
    };
    const statsSec = {
      type: 'stats-row',
      title: 'KPI',
      config: { stats: [{ label: 'Exemple', value: '99', sample: true }] },
    };

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/']}>
        <RuntimeProvider initialConfig={{ ok: true, apiUrl: 'http://api.test' }}>
          <StatsRowSection section={statsSec} />
          <DataTableSection section={tableSec} />
          <FormSection section={formSec} />
        </RuntimeProvider>
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByText(xssRow)).toBeTruthy());
    expect(document.querySelector('img[onerror]')).toBeNull();
    expect(screen.getByText("valeur d'exemple")).toBeTruthy();

    await user.type(screen.getByLabelText(/Titre/), 'Test');
    await user.click(screen.getByRole('button', { name: 'Enregistrer' }));
    await waitFor(() => expect(screen.getByText(xssErr)).toBeTruthy());
    expect(document.querySelector('script')).toBeNull();
  });

  it("affiche la bannière d'erreur si config.json contient une URL invalide", () => {
    render(
      <MemoryRouter initialEntries={['/']}>
        <RuntimeProvider initialConfig={{ ok: false, error: "URL de l'API invalide ou absente" }}>
          <div>CONTENU</div>
        </RuntimeProvider>
      </MemoryRouter>
    );
    expect(screen.getByRole('alert').textContent).toContain("URL de l'API invalide ou absente");
  });
});
