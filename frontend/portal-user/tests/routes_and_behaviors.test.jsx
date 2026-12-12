import React from 'react';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ToastProvider } from '../src/context/ToastContext';
import { AuthProvider } from '../src/store/authStore';
import { ProjectProvider } from '../src/store/projectStore';
import { AppRoutes } from '../src/router';
import { configureClient, clearTokens, setTokens } from '../src/api/client';

function jsonRes(status, data) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: () => 'application/json' },
    text: async () => JSON.stringify(data),
    blob: async () => new Blob([JSON.stringify(data)]),
  };
}

function renderApp(initialEntries = ['/']) {
  return render(
    <ToastProvider>
      <AuthProvider>
        <ProjectProvider>
          <MemoryRouter initialEntries={initialEntries}>
            <AppRoutes />
          </MemoryRouter>
        </ProjectProvider>
      </AuthProvider>
    </ToastProvider>
  );
}

describe('Lot 10c/d/e — Parcours de routes, erreurs UI, concurrence et XSS', () => {
  beforeEach(() => {
    localStorage.clear();
    clearTokens();
    configureClient({
      apiBaseUrl: 'http://api.test/api/nocode/api',
      iamBaseUrl: 'http://api.test/api/iam',
      timeoutMs: 2000,
      fetchImpl: vi.fn().mockImplementation(async (url) => {
        if (url.includes('/projects/')) return jsonRes(200, []);
        if (url.includes('/templates')) {
          return jsonRes(200, [{ id: 'e-commerce', name: 'E-commerce', description: 'Boutique', tables_count: 3, pages_count: 3, section_types: ['hero'] }]);
        }
        if (url.includes('/ai/models')) return jsonRes(200, []);
        if (url.includes('/schema/')) return jsonRes(200, { tables: [], relations: [] });
        if (url.includes('/interface/')) return jsonRes(200, { pages: [] });
        if (url.includes('/workflows/')) return jsonRes(200, []);
        if (url.includes('/generator/')) return jsonRes(200, []);
        return jsonRes(200, {});
      }),
    });
  });

  it('rend les routes publiques et redirige les routes retirées sans crash ni texte interdit', async () => {
    for (const route of ['/', '/templates', '/login', '/auth/signup']) {
      const { unmount } = renderApp([route]);
      expect(document.body.textContent.trim().length).toBeGreaterThan(0);
      expect(document.body.textContent).not.toMatch(/bientôt|coming soon|lorem/i);
      expect(screen.queryByText(/Une erreur inattendue est survenue/i)).not.toBeInTheDocument();
      unmount();
    }

    // Routes retirées -> redirigent vers /
    for (const removed of ['/features', '/pricing', '/use-cases', '/blog', '/about']) {
      const { unmount } = renderApp([removed]);
      expect(screen.getByText(/Construisez des applications/i)).toBeInTheDocument();
      unmount();
    }
  });

  it('route inconnue -> NotFoundPage avec lien vers /', () => {
    renderApp(['/route-totalement-inconnue']);
    expect(screen.getByText(/Page introuvable/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Retour à l'accueil/i })).toHaveAttribute('href', '/');
  });

  it('accès protégé sans session -> redirection vers /login et ignore ?next= malveillant', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/auth/login')) return jsonRes(200, { access_token: 'tok-ok', refresh_token: 'ref-ok' });
      if (url.includes('/auth/me')) return jsonRes(200, { email: 'u@test.fr', name: 'Test', role: 'user' });
      if (url.includes('/projects/')) return jsonRes(200, []);
      return jsonRes(200, {});
    });
    configureClient({ fetchImpl: fetchMock });

    // Protected route without session shows LoginPage
    const { unmount } = renderApp(['/app/dashboard']);
    expect(screen.getByText(/Bon retour/i)).toBeInTheDocument();
    unmount();

    // Malicious ?next=https://evil.example or javascript:alert(1) -> falls back to /app/dashboard
    for (const evil of ['https://evil.example', 'javascript:alert(1)']) {
      localStorage.clear();
      clearTokens();
      const user = userEvent.setup();
      const view = renderApp([`/login?next=${encodeURIComponent(evil)}`]);
      await user.type(screen.getByPlaceholderText('nom@exemple.com'), 'u@test.fr');
      await user.type(screen.getByPlaceholderText('••••••••'), 'Password123!');
      await user.click(screen.getByRole('button', { name: /Se connecter/i }));
      await waitFor(() => {
        expect(screen.getByText(/Que construisez-vous aujourd'hui/i)).toBeInTheDocument();
      });
      view.unmount();
    }
  });

  it('affiche les erreurs lisibles sur le Dashboard, Login et échappe le XSS + refuse nom de 300 chars', async () => {
    // 1. Login error
    configureClient({
      fetchImpl: vi.fn().mockResolvedValue(jsonRes(401, { detail: 'Identifiants invalides' })),
    });
    const user = userEvent.setup();
    const loginView = renderApp(['/login']);
    await user.type(screen.getByPlaceholderText('nom@exemple.com'), 'bad@test.fr');
    await user.type(screen.getByPlaceholderText('••••••••'), 'wrong');
    await user.click(screen.getByRole('button', { name: /Se connecter/i }));
    await waitFor(() => {
      expect(screen.getByText(/Session expirée/i)).toBeInTheDocument();
    });
    loginView.unmount();

    // 2. Dashboard error state + Réessayer
    localStorage.setItem('authUser', JSON.stringify({ name: 'Alice', email: 'a@test.fr', role: 'user' }));
    setTokens('valid-tok', 'valid-ref');
    configureClient({
      fetchImpl: vi.fn().mockRejectedValue(new TypeError('Network down')),
    });
    const errDash = renderApp(['/app/dashboard']);
    await waitFor(() => {
      expect(screen.getByText(/Impossible de joindre le serveur/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Réessayer/i })).toBeInTheDocument();
    });
    errDash.unmount();

    // 3. XSS escaped in Dashboard project list + 300-char project name refused client-side
    const xssName = '<img src=x onerror=alert(1)>';
    const postSpy = vi.fn().mockResolvedValue(jsonRes(201, { tracking_id: 'p-new', name: 'OK' }));
    configureClient({
      fetchImpl: vi.fn().mockImplementation(async (url, opts) => {
        if (opts?.method === 'POST' && url.includes('/projects/')) return postSpy();
        if (url.includes('/templates')) {
          return jsonRes(200, [{ id: 'e-commerce', name: 'E-commerce', description: 'Boutique', tables_count: 3, pages_count: 3, section_types: ['hero'] }]);
        }
        if (url.includes('/projects/')) {
          return jsonRes(200, [{ tracking_id: 'p-xss', name: xssName, status: 'draft', description: 'desc' }]);
        }
        return jsonRes(200, []);
      }),
    });
    renderApp(['/app/dashboard']);
    await waitFor(() => {
      expect(screen.getByText(xssName)).toBeInTheDocument();
    });
    expect(document.querySelector('img[src="x"]')).toBeNull();

    // Open NewProjectModal and try 300-char name
    await user.click(screen.getByRole('button', { name: /Nouveau Projet/i }));
    const input = await screen.findByLabelText(/Nom du projet/i);
    await user.type(input, 'A'.repeat(300));
    await user.click(screen.getByRole('button', { name: /Créer depuis ce modèle/i }));
    expect(await screen.findByText(/ne doit pas dépasser 200 caractères/i)).toBeInTheDocument();
    expect(postSpy).not.toHaveBeenCalled();
  });

  it('double-clic sur Se connecter ne déclenche qu’une seule requête et démontage annule proprement', async () => {
    let resolveLogin;
    const fetchMock = vi.fn().mockImplementation(
      () =>
        new Promise((res) => {
          resolveLogin = res;
        })
    );
    configureClient({ fetchImpl: fetchMock });

    const user = userEvent.setup();
    const view = renderApp(['/login']);
    await user.type(screen.getByPlaceholderText('nom@exemple.com'), 'a@test.fr');
    await user.type(screen.getByPlaceholderText('••••••••'), 'Password123!');
    const btn = screen.getByRole('button', { name: /Se connecter/i });
    await user.dblClick(btn);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Unmount during in-flight request -> no crash / unhandled rejection
    view.unmount();
    resolveLogin(jsonRes(200, { access_token: 't', refresh_token: 'r' }));
  });
});
