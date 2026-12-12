import React, { useRef, useState } from 'react';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ToastProvider } from '../src/context/ToastContext';
import { AuthProvider } from '../src/store/authStore';
import { ProjectProvider, useProjects } from '../src/store/projectStore';
import NewProjectModal from '../src/components/dashboard/NewProjectModal';
import RegenerateConfirmModal from '../src/components/workspace/RegenerateConfirmModal';
import ExportPanel, { sanitizeExportFilename } from '../src/components/editor/ExportPanel';
import EditorHeader from '../src/components/editor/EditorHeader';
import { configureClient, clearTokens, setTokens } from '../src/api/client';

function jsonRes(status, data) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: () => 'application/json' },
    text: async () => JSON.stringify(data),
    blob: async () => new Blob(['PK\x03\x04fakezip']),
  };
}

function wrap(ui) {
  return render(
    <ToastProvider>
      <AuthProvider>
        <ProjectProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </ProjectProvider>
      </AuthProvider>
    </ToastProvider>
  );
}

describe('Lot 11a — Nouveau projet (Modèles + Décrire + erreurs IA)', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    clearTokens();
    setTokens('tok-11', 'ref-11');
  });

  it('charge les modèles depuis API, instancie en 1 seul appel, refuse nom vide/201 car., masque sélecteur si 0 modèle IA', async () => {
    const instantiateCalls = [];
    const fetchMock = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/templates/e-commerce/instantiate')) {
        instantiateCalls.push(JSON.parse(opts.body));
        return jsonRes(201, { tracking_id: 'proj-tpl-1', name: 'Boutique Test' });
      }
      if (url.includes('/templates')) {
        return jsonRes(200, [
          { id: 'e-commerce', name: 'E-Commerce', description: 'Boutique en ligne', tables_count: 3, pages_count: 3, section_types: ['hero', 'data-table'] },
        ]);
      }
      if (url.includes('/ai/models')) return jsonRes(200, []);
      if (url.includes('/projects/')) return jsonRes(200, []);
      return jsonRes(200, {});
    });
    configureClient({ apiBaseUrl: 'http://api.test/api/nocode/api', iamBaseUrl: 'http://api.test/api/iam', fetchImpl: fetchMock });

    const user = userEvent.setup();
    const onClose = vi.fn();
    wrap(<NewProjectModal isOpen onClose={onClose} />);

    expect(await screen.findByText('E-Commerce')).toBeInTheDocument();
    expect(screen.getByText(/3 tables · 3 pages/i)).toBeInTheDocument();

    // Nom vide -> refus client
    await user.click(screen.getByRole('button', { name: /Créer depuis ce modèle/i }));
    expect(await screen.findByText(/nom du projet est obligatoire/i)).toBeInTheDocument();
    expect(instantiateCalls).toHaveLength(0);

    // Nom 201 caractères -> refus client
    const nameInput = screen.getByLabelText(/Nom du projet/i);
    await user.type(nameInput, 'X'.repeat(201));
    await user.click(screen.getByRole('button', { name: /Créer depuis ce modèle/i }));
    expect(await screen.findByText(/ne doit pas dépasser 200 caractères/i)).toBeInTheDocument();
    expect(instantiateCalls).toHaveLength(0);

    // Nom valide avec emoji -> 1 seul appel POST /templates/{id}/instantiate
    await user.clear(nameInput);
    await user.type(nameInput, 'Ma Boutique ✨');
    await user.click(screen.getByRole('button', { name: /Créer depuis ce modèle/i }));
    await waitFor(() => expect(instantiateCalls).toHaveLength(1));
    expect(onClose).toHaveBeenCalled();

    // Onglet Décrire : sélecteur de modèles masqué si liste vide
    const view2 = wrap(<NewProjectModal isOpen onClose={vi.fn()} initialTab="describe" />);
    await waitFor(() => expect(screen.getByLabelText(/Décrivez votre application/i)).toBeInTheDocument());
    expect(screen.queryByLabelText(/Modèle d'IA/i)).not.toBeInTheDocument();
    view2.unmount();
  });

  it('traduit chaque code AI_* et affiche Réessayer + Détails sur AI_INVALID_OUTPUT', async () => {
    const cases = [
      [503, 'AI_NOT_CONFIGURED', /IA n'est pas configurée/i],
      [503, 'AI_RATE_LIMITED', /Trop de demandes/i],
      [504, 'AI_TIMEOUT', /trop de temps/i],
      [502, 'AI_PROVIDER_AUTH', /service d'IA est indisponible/i],
      [502, 'AI_INVALID_OUTPUT', /pas produit un résultat valide/i],
    ];

    for (const [status, code, regex] of cases) {
      configureClient({
        apiBaseUrl: 'http://api.test/api/nocode/api',
        iamBaseUrl: 'http://api.test/api/iam',
        fetchImpl: vi.fn().mockImplementation(async (url, opts) => {
          if (url.includes('/generate-app')) {
            return jsonRes(status, { code, detail: 'Detail technique test', errors: ['table invalide'] });
          }
          if (url.includes('/projects/') && !url.includes('/ai/') && opts?.method === 'POST') {
            return jsonRes(201, { tracking_id: 'p-ai-1', name: 'Test IA' });
          }
          if (url.includes('/templates')) return jsonRes(200, []);
          if (url.includes('/ai/models')) return jsonRes(200, []);
          if (url.includes('/projects/')) return jsonRes(200, []);
          return jsonRes(200, {});
        }),
      });

      const user = userEvent.setup();
      const view = wrap(<NewProjectModal isOpen onClose={vi.fn()} initialTab="describe" />);
      await user.type(screen.getByLabelText(/Nom du projet/i), 'Pressing Test');
      await user.type(screen.getByLabelText(/Décrivez votre application/i), 'Application complète de gestion de pressing avec clients.');
      await user.click(screen.getByRole('button', { name: /Générer l'application/i }));
      expect(await screen.findByText(regex)).toBeInTheDocument();
      if (code === 'AI_INVALID_OUTPUT') {
        expect(screen.getByRole('button', { name: /Réessayer/i })).toBeInTheDocument();
        expect(screen.getByText('Détails')).toBeInTheDocument();
      }
      view.unmount();
    }
  });
});

describe('Lot 11b — Régénération sûre et accessibilité de la boîte de dialogue', () => {
  it('affiche les comptes exacts, désactive Remplacer sans case, ferme sur Échap et rend le focus', async () => {
    const onConfirm = vi.fn();

    function Host() {
      const [open, setOpen] = useState(false);
      const btnRef = useRef(null);
      return (
        <div>
          <button ref={btnRef} type="button" onClick={() => setOpen(true)}>
            Ouvrir confirmation
          </button>
          <RegenerateConfirmModal
            isOpen={open}
            onClose={() => setOpen(false)}
            onConfirm={onConfirm}
            counts={{ tables: 4, pages: 3, sections: 9 }}
            triggerRef={btnRef}
          />
        </div>
      );
    }

    const user = userEvent.setup();
    render(<Host />);
    const trigger = screen.getByRole('button', { name: /Ouvrir confirmation/i });
    await user.click(trigger);

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(screen.getByText(/4 table\(s\) de données/i)).toBeInTheDocument();
    expect(screen.getByText(/3 page\(s\)/i)).toBeInTheDocument();
    expect(screen.getByText(/9 section\(s\)/i)).toBeInTheDocument();

    const replaceBtn = screen.getByRole('button', { name: /^Remplacer$/i });
    expect(replaceBtn).toBeDisabled();

    await user.click(screen.getByRole('checkbox'));
    expect(replaceBtn).toBeEnabled();
    await user.click(replaceBtn);
    expect(onConfirm).toHaveBeenCalledTimes(1);

    // Échap ferme et rend le focus au bouton déclencheur
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(trigger);
  });

  it("replace=true n'est jamais envoyé sans confirmation dans EditorHeader", async () => {
    const aiUrls = [];
    configureClient({
      apiBaseUrl: 'http://api.test/api/nocode/api',
      iamBaseUrl: 'http://api.test/api/iam',
      fetchImpl: vi.fn().mockImplementation(async (url) => {
        if (url.includes('/generate-app')) {
          aiUrls.push(url);
          return jsonRes(200, { success: true });
        }
        if (url.includes('/schema/')) return jsonRes(200, { tables: [{ name: 'clients' }] });
        if (url.includes('/interface/')) return jsonRes(200, { pages: [{ sections: [{ type: 'hero' }] }] });
        if (url.includes('/projects/')) return jsonRes(200, [{ tracking_id: 'p1', name: 'P1' }]);
        return jsonRes(200, {});
      }),
    });

    function EditorHost() {
      const { setCurrentProject } = useProjects();
      React.useEffect(() => {
        setCurrentProject({ tracking_id: 'p1', name: 'P1', description: 'Pressing test' });
      }, [setCurrentProject]);
      return <EditorHeader />;
    }

    const user = userEvent.setup();
    setTokens('tok-11', 'ref-11');
    wrap(<EditorHost />);

    await screen.findByText('P1');
    await user.click(screen.getByRole('button', { name: /Regénérer avec l'IA/i }));
    await screen.findByRole('dialog');
    expect(aiUrls).toHaveLength(0);

    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: /^Remplacer$/i }));
    await waitFor(() => expect(aiUrls).toHaveLength(1));
    expect(aiUrls[0]).toContain('replace=true');
  });
});

describe('Lot 11c — ExportPanel, warnings, erreurs et aperçu', () => {
  beforeEach(() => {
    clearTokens();
    setTokens('tok-11', 'ref-11');
    window.URL.createObjectURL = vi.fn(() => 'blob:mock-url');
    window.URL.revokeObjectURL = vi.fn();
  });

  it('sanitizeExportFilename nettoie les noms malveillants', () => {
    const clean1 = sanitizeExportFilename("Pressing de l'Étoile! /../; rm -rf");
    expect(clean1).toMatch(/^[A-Za-z0-9._-]+\.zip$/);
    expect(clean1).not.toContain('..');
    expect(sanitizeExportFilename('a"; filename="x\r\nSet-Cookie: z=1')).not.toMatch(/["\r\n;]/);
  });

  it('désactive Télécharger si 0 table', () => {
    wrap(<ExportPanel projectId="p1" projectName="Vide" tablesCount={0} />);
    expect(screen.getByRole('button', { name: /Télécharger le projet/i })).toBeDisabled();
    expect(screen.getByText(/Ajoutez au moins une table/i)).toBeInTheDocument();
  });

  it('affiche les warnings, déclenche le téléchargement et ouvre un aperçu rel="noopener noreferrer"', async () => {
    configureClient({
      apiBaseUrl: 'http://api.test/api/nocode/api',
      iamBaseUrl: 'http://api.test/api/iam',
      fetchImpl: vi.fn().mockImplementation(async (url) => {
        if (url.includes('/deploy-preview')) {
          return jsonRes(200, { deployment_id: 'dep-42', preview_url: '/public-deployments/dep-42/' });
        }
        if (url.includes('/generator/download/')) {
          return {
            ok: true,
            status: 200,
            headers: { get: () => 'application/zip' },
            blob: async () => new Blob(['PK\x03\x04zipdata']),
            text: async () => 'PK',
          };
        }
        if (url.includes('/generator/p1')) {
          return jsonRes(201, {
            tracking_id: 'gen-1',
            warnings: ['workflows: 1 défini(s), non exporté(s)', 'section mobile-header non prise en charge'],
          });
        }
        return jsonRes(200, {});
      }),
    });

    const user = userEvent.setup();
    wrap(<ExportPanel projectId="p1" projectName="Pressing Étoile" tablesCount={4} />);

    await user.click(screen.getByRole('button', { name: /Télécharger le projet/i }));
    const exportedMsgs = await screen.findAllByText(/Le projet a été exporté avec 2 avertissements/i);
    expect(exportedMsgs.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/workflows: 1 défini/i)).toBeInTheDocument();

    // Aperçu statique (aucune option Vercel)
    expect(screen.queryByText(/Vercel/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Voir l'aperçu/i }));
    const link = await screen.findByRole('link', { name: /Ouvrir l'aperçu/i });
    expect(link).toHaveAttribute('href', '/public-deployments/dep-42/');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('affiche EXPORT_INVALID_NAMES (avec bouton schéma) et EXPORT_TOO_LARGE', async () => {
    const onGoToSchema = vi.fn();
    configureClient({
      apiBaseUrl: 'http://api.test/api/nocode/api',
      iamBaseUrl: 'http://api.test/api/iam',
      fetchImpl: vi.fn().mockResolvedValue(
        jsonRes(422, { code: 'EXPORT_INVALID_NAMES', detail: ['Table "users" réservée'] })
      ),
    });

    const user = userEvent.setup();
    const v1 = wrap(<ExportPanel projectId="p1" projectName="Bad" tablesCount={1} onGoToSchema={onGoToSchema} />);
    await user.click(screen.getByRole('button', { name: /Télécharger le projet/i }));
    expect(await screen.findByText(/Table "users" réservée/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Ouvrir l'écran de schéma/i }));
    expect(onGoToSchema).toHaveBeenCalledTimes(1);
    v1.unmount();

    configureClient({
      apiBaseUrl: 'http://api.test/api/nocode/api',
      iamBaseUrl: 'http://api.test/api/iam',
      fetchImpl: vi.fn().mockResolvedValue(
        jsonRes(422, { code: 'EXPORT_TOO_LARGE', detail: 'Maximum 50 tables dépassé' })
      ),
    });
    wrap(<ExportPanel projectId="p1" projectName="TooBig" tablesCount={51} />);
    await user.click(screen.getByRole('button', { name: /Télécharger le projet/i }));
    expect(await screen.findByText(/limites de taille/i)).toBeInTheDocument();
  });
});
