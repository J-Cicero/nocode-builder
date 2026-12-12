import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { X, Sparkles, LayoutTemplate, Loader2, RefreshCw } from 'lucide-react';
import templatesApi from '../../api/templatesApi';
import projectsApi from '../../api/projectsApi';
import aiApi from '../../api/aiApi';
import { formatApiError } from '../../api/client';
import { useProjects } from '../../store/projectStore';

const INCOMPLETE_KEY = 'nocode.incomplete_projects';

export function getIncompleteProjects() {
  try {
    const raw = sessionStorage.getItem(INCOMPLETE_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

export function markProjectIncomplete(projectId, description) {
  try {
    const map = getIncompleteProjects();
    map[projectId] = { description, updatedAt: Date.now() };
    sessionStorage.setItem(INCOMPLETE_KEY, JSON.stringify(map));
  } catch {
    return;
  }
}

export function clearProjectIncomplete(projectId) {
  try {
    const map = getIncompleteProjects();
    delete map[projectId];
    sessionStorage.setItem(INCOMPLETE_KEY, JSON.stringify(map));
  } catch {
    return;
  }
}

/**
 * Fenêtre unique « Nouveau projet » (Lot 11 Partie 1) :
 * - Onglet 1 : « À partir d'un modèle » (GET /api/templates -> 1 seul POST /templates/{id}/instantiate)
 * - Onglet 2 : « Décrire mon application » (création + generate-app avec timer, Annuler, erreurs par code)
 */
export default function NewProjectModal({ isOpen, onClose, initialTab = 'template', retryProject = null }) {
  const navigate = useNavigate();
  const { loadProjects } = useProjects();

  const [activeTab, setActiveTab] = useState(retryProject ? 'describe' : initialTab);

  // Onglet Modèles
  const [templates, setTemplates] = useState([]);
  const [tplLoading, setTplLoading] = useState(false);
  const [tplError, setTplError] = useState(null);
  const [selectedTemplateId, setSelectedTemplateId] = useState('');
  const [tplName, setTplName] = useState('');
  const [tplDescription, setTplDescription] = useState('');
  const [tplSubmitting, setTplSubmitting] = useState(false);
  const [tplSubmitError, setTplSubmitError] = useState('');

  // Onglet Décrire
  const [aiName, setAiName] = useState(retryProject?.name || '');
  const [aiDescription, setAiDescription] = useState(retryProject?.description || '');
  const [models, setModels] = useState([]);
  const [selectedModelId, setSelectedModelId] = useState('');
  const [aiLoading, setAiLoading] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [aiError, setAiError] = useState(null);
  const [createdProjectId, setCreatedProjectId] = useState(retryProject?.tracking_id || null);

  const abortRef = useRef(null);

  useEffect(() => {
    if (retryProject) {
      setActiveTab('describe');
      setAiName(retryProject.name || '');
      setAiDescription(retryProject.description || '');
      setCreatedProjectId(retryProject.tracking_id || null);
    }
  }, [retryProject]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const controller = new AbortController();

    const loadData = async () => {
      setTplLoading(true);
      setTplError(null);
      try {
        const { data } = await templatesApi.list({ signal: controller.signal });
        setTemplates(Array.isArray(data) ? data : []);
        if (Array.isArray(data) && data.length > 0) {
          setSelectedTemplateId((prev) => prev || data[0].id);
        }
      } catch (err) {
        if (err?.code !== 'ABORTED') setTplError(formatApiError(err));
      } finally {
        setTplLoading(false);
      }

      try {
        const { data: mData } = await aiApi.getModels({ signal: controller.signal });
        const unlocked = Array.isArray(mData) ? mData.filter((m) => !m.locked) : [];
        setModels(unlocked);
        if (unlocked.length > 0) {
          const def = unlocked.find((m) => m.is_default) || unlocked[0];
          setSelectedModelId(def.id || def.tracking_id || '');
        }
      } catch {
        setModels([]);
      }
    };

    loadData();
    return () => {
      controller.abort();
      if (abortRef.current) abortRef.current.abort();
    };
  }, [isOpen]);

  useEffect(() => {
    if (!aiLoading) {
      setElapsedSec(0);
      return undefined;
    }
    const id = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [aiLoading]);

  if (!isOpen) return null;

  const handleInstantiateTemplate = async (e) => {
    e.preventDefault();
    if (tplSubmitting) return;
    const trimmed = tplName.trim();
    if (!trimmed) {
      setTplSubmitError('Le nom du projet est obligatoire.');
      return;
    }
    if (trimmed.length > 200) {
      setTplSubmitError('Le nom du projet ne doit pas dépasser 200 caractères.');
      return;
    }
    if (!selectedTemplateId) {
      setTplSubmitError('Veuillez choisir un modèle.');
      return;
    }

    setTplSubmitting(true);
    setTplSubmitError('');
    try {
      const { data } = await templatesApi.instantiate(selectedTemplateId, {
        name: trimmed,
        description: tplDescription.trim() || undefined,
      });
      await loadProjects?.();
      onClose();
      navigate(`/app/editor/${data.tracking_id}`);
    } catch (err) {
      setTplSubmitError(formatApiError(err));
      await loadProjects?.();
    } finally {
      setTplSubmitting(false);
    }
  };

  const runDescribeGeneration = async (existingId = null) => {
    if (aiLoading) return;
    const trimmedName = aiName.trim();
    const trimmedDesc = aiDescription.trim();
    if (!existingId && (!trimmedName || trimmedName.length > 200)) {
      setAiError({
        code: 'VALIDATION_ERROR',
        message: !trimmedName
          ? 'Le nom du projet est obligatoire.'
          : 'Le nom du projet ne doit pas dépasser 200 caractères.',
      });
      return;
    }
    if (trimmedDesc.length < 10 || trimmedDesc.length > 4000) {
      setAiError({
        code: 'VALIDATION_ERROR',
        message: 'La description doit contenir entre 10 et 4 000 caractères.',
      });
      return;
    }

    const controller = new AbortController();
    abortRef.current = controller;
    setAiLoading(true);
    setAiError(null);

    let pid = existingId || createdProjectId;
    try {
      if (!pid) {
        const { data: created } = await projectsApi.create(
          { name: trimmedName, description: trimmedDesc },
          { signal: controller.signal }
        );
        pid = created.tracking_id;
        setCreatedProjectId(pid);
        markProjectIncomplete(pid, trimmedDesc);
        await loadProjects?.();
      }

      const payload = { description: trimmedDesc };
      if (selectedModelId) payload.model_id = selectedModelId;

      await aiApi.generateApp(pid, payload, { signal: controller.signal });
      clearProjectIncomplete(pid);
      await loadProjects?.();
      onClose();
      navigate(`/app/editor/${pid}`);
    } catch (err) {
      if (err?.code === 'ABORTED') {
        if (pid) {
          markProjectIncomplete(pid, trimmedDesc);
          await loadProjects?.();
        }
        setAiError({
          code: 'ABORTED',
          message: 'Génération annulée. Le projet reste disponible sur votre tableau de bord.',
        });
      } else {
        if (pid) {
          markProjectIncomplete(pid, trimmedDesc);
        }
        setAiError({
          code: err?.code || 'AI_ERROR',
          message: formatApiError(err),
          details: err?.details || null,
        });
      }
    } finally {
      setAiLoading(false);
      abortRef.current = null;
    }
  };

  const handleDescribeSubmit = (e) => {
    e.preventDefault();
    runDescribeGeneration(createdProjectId);
  };

  const handleCancelAi = () => {
    if (abortRef.current) {
      abortRef.current.abort();
    }
  };

  return (
    <div className="fixed inset-0 z-[200] flex items-center justify-center p-4 bg-[#1A0E0A]/60 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-project-modal-title"
        className="relative bg-white w-full max-w-2xl rounded-3xl shadow-2xl border border-[#E8D9C4] overflow-hidden max-h-[90vh] flex flex-col"
      >
        <div className="p-6 border-b border-[#E8D9C4] flex items-center justify-between">
          <h2 id="new-project-modal-title" className="text-2xl font-serif font-bold text-[#1A0E0A]">
            Nouveau projet
          </h2>
          <button
            type="button"
            aria-label="Fermer"
            onClick={() => {
              if (abortRef.current) abortRef.current.abort();
              onClose();
            }}
            className="p-2 hover:bg-[#FBF4E9] rounded-xl text-[#A08060]"
          >
            <X size={20} />
          </button>
        </div>

        {/* Onglets */}
        <div className="flex border-b border-[#E8D9C4] px-6 bg-[#FBF4E9]/50" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'template'}
            onClick={() => setActiveTab('template')}
            className={`px-4 py-3 text-sm font-bold border-b-2 flex items-center gap-2 transition-colors ${
              activeTab === 'template'
                ? 'border-[#C4622D] text-[#C4622D]'
                : 'border-transparent text-[#7A5C44]'
            }`}
          >
            <LayoutTemplate size={16} />
            <span>À partir d&apos;un modèle</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'describe'}
            onClick={() => setActiveTab('describe')}
            className={`px-4 py-3 text-sm font-bold border-b-2 flex items-center gap-2 transition-colors ${
              activeTab === 'describe'
                ? 'border-[#C4622D] text-[#C4622D]'
                : 'border-transparent text-[#7A5C44]'
            }`}
          >
            <Sparkles size={16} />
            <span>Décrire mon application</span>
          </button>
        </div>

        <div className="p-6 overflow-y-auto flex-1">
          {activeTab === 'template' ? (
            <form onSubmit={handleInstantiateTemplate} className="space-y-5">
              {tplLoading ? (
                <div role="status" className="py-8 text-center text-[#7A5C44]">
                  Chargement des modèles...
                </div>
              ) : tplError ? (
                <div role="alert" className="p-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
                  {tplError}
                </div>
              ) : templates.length === 0 ? (
                <p className="text-sm text-[#7A5C44]">Aucun modèle disponible sur le serveur.</p>
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  {templates.map((tpl) => {
                    const selected = tpl.id === selectedTemplateId;
                    return (
                      <button
                        key={tpl.id}
                        type="button"
                        onClick={() => setSelectedTemplateId(tpl.id)}
                        className={`p-4 rounded-2xl border-2 text-left transition-all space-y-2 ${
                          selected
                            ? 'border-[#C4622D] bg-[#FFF0E8]'
                            : 'border-[#E8D9C4] bg-white hover:border-[#C4622D]/50'
                        }`}
                      >
                        <div className="font-bold text-sm text-[#1A0E0A]">{tpl.name}</div>
                        <p className="text-xs text-[#7A5C44] line-clamp-2">{tpl.description}</p>
                        <div className="text-[11px] font-semibold text-[#C4622D]">
                          {tpl.tables_count ?? 0} tables · {tpl.pages_count ?? 0} pages
                        </div>
                        {Array.isArray(tpl.section_types) && tpl.section_types.length > 0 && (
                          <div className="text-[10px] text-[#7A5C44] truncate">
                            {tpl.section_types.join(', ')}
                          </div>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}

              {tplSubmitError && (
                <div role="alert" className="p-3 bg-red-50 border border-red-200 text-red-700 rounded-xl text-sm">
                  {tplSubmitError}
                </div>
              )}

              <div className="space-y-1.5">
                <label htmlFor="tpl-project-name" className="text-sm font-bold text-[#1A0E0A] block">
                  Nom du projet
                </label>
                <input
                  id="tpl-project-name"
                  type="text"
                  value={tplName}
                  onChange={(e) => setTplName(e.target.value)}
                  placeholder="Ex : Ma boutique artisanale"
                  className="w-full px-4 py-3 bg-[#FBF4E9] border border-[#E8D9C4] rounded-xl text-sm outline-none focus:ring-2 focus:ring-[#C4622D]"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="tpl-project-desc" className="text-sm font-bold text-[#1A0E0A] block">
                  Description (optionnel)
                </label>
                <textarea
                  id="tpl-project-desc"
                  value={tplDescription}
                  onChange={(e) => setTplDescription(e.target.value)}
                  placeholder="Objectif de votre application..."
                  className="w-full px-4 py-3 bg-[#FBF4E9] border border-[#E8D9C4] rounded-xl text-sm outline-none focus:ring-2 focus:ring-[#C4622D] min-h-[80px]"
                />
              </div>

              <div className="flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="px-4 py-2.5 rounded-xl border border-[#E8D9C4] text-sm font-semibold text-[#7A5C44]"
                >
                  Annuler
                </button>
                <button
                  type="submit"
                  disabled={tplSubmitting || templates.length === 0}
                  className="px-5 py-2.5 rounded-xl bg-[#C4622D] text-white text-sm font-bold hover:bg-[#a94f20] disabled:opacity-40 flex items-center gap-2"
                >
                  {tplSubmitting && <Loader2 size={15} className="animate-spin" />}
                  <span>Créer depuis ce modèle</span>
                </button>
              </div>
            </form>
          ) : (
            <form onSubmit={handleDescribeSubmit} className="space-y-5">
              <div className="space-y-1.5">
                <label htmlFor="ai-project-name" className="text-sm font-bold text-[#1A0E0A] block">
                  Nom du projet
                </label>
                <input
                  id="ai-project-name"
                  type="text"
                  disabled={aiLoading || Boolean(createdProjectId)}
                  value={aiName}
                  onChange={(e) => setAiName(e.target.value)}
                  placeholder="Ex : Pressing de l'Étoile"
                  className="w-full px-4 py-3 bg-[#FBF4E9] border border-[#E8D9C4] rounded-xl text-sm outline-none focus:ring-2 focus:ring-[#C4622D]"
                />
              </div>

              <div className="space-y-1.5">
                <div className="flex justify-between items-center">
                  <label htmlFor="ai-project-desc" className="text-sm font-bold text-[#1A0E0A]">
                    Décrivez votre application
                  </label>
                  <span className="text-xs text-[#7A5C44]">
                    {aiDescription.length} / 4 000
                  </span>
                </div>
                <textarea
                  id="ai-project-desc"
                  disabled={aiLoading}
                  value={aiDescription}
                  onChange={(e) => setAiDescription(e.target.value)}
                  placeholder="Décrivez vos tables, vos écrans et vos besoins métiers (10 à 4 000 caractères)..."
                  className="w-full px-4 py-3 bg-[#FBF4E9] border border-[#E8D9C4] rounded-xl text-sm outline-none focus:ring-2 focus:ring-[#C4622D] min-h-[120px]"
                />
              </div>

              {models.length > 0 && (
                <div className="space-y-1.5">
                  <label htmlFor="ai-model-select" className="text-sm font-bold text-[#1A0E0A] block">
                    Modèle d&apos;IA
                  </label>
                  <select
                    id="ai-model-select"
                    disabled={aiLoading}
                    value={selectedModelId}
                    onChange={(e) => setSelectedModelId(e.target.value)}
                    className="w-full px-4 py-2.5 bg-[#FBF4E9] border border-[#E8D9C4] rounded-xl text-sm outline-none"
                  >
                    {models.map((m) => (
                      <option key={m.id || m.tracking_id} value={m.id || m.tracking_id}>
                        {m.display_name || m.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {aiLoading && (
                <div role="status" className="p-4 bg-[#FFF0E8] border border-[#C4622D]/30 rounded-xl flex items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    <Loader2 size={18} className="animate-spin text-[#C4622D]" />
                    <div className="text-sm">
                      <div className="font-bold text-[#1A0E0A]">
                        Génération en cours ({elapsedSec} s)
                      </div>
                      <div className="text-xs text-[#7A5C44]">Cela peut prendre une minute</div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={handleCancelAi}
                    className="px-3 py-1.5 rounded-lg bg-white border border-[#E8D9C4] text-xs font-bold text-[#1A0E0A]"
                  >
                    Annuler
                  </button>
                </div>
              )}

              {aiError && (
                <div role="alert" className="p-4 bg-red-50 border border-red-200 rounded-xl space-y-2 text-sm text-red-700">
                  <p className="font-semibold">{aiError.message}</p>
                  {aiError.code === 'AI_INVALID_OUTPUT' && (
                    <div className="space-y-2">
                      {aiError.details && (
                        <details className="text-xs text-red-800">
                          <summary className="cursor-pointer font-semibold">Détails</summary>
                          <pre className="mt-1 whitespace-pre-wrap bg-white/80 p-2 rounded-lg">
                            {Array.isArray(aiError.details)
                              ? aiError.details.join('\n')
                              : String(aiError.details)}
                          </pre>
                        </details>
                      )}
                      <button
                        type="button"
                        onClick={() => runDescribeGeneration(createdProjectId)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#C4622D] text-white text-xs font-bold"
                      >
                        <RefreshCw size={13} />
                        <span>Réessayer</span>
                      </button>
                    </div>
                  )}
                </div>
              )}

              <div className="flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  disabled={aiLoading}
                  onClick={onClose}
                  className="px-4 py-2.5 rounded-xl border border-[#E8D9C4] text-sm font-semibold text-[#7A5C44]"
                >
                  Fermer
                </button>
                <button
                  type="submit"
                  disabled={aiLoading}
                  className="px-5 py-2.5 rounded-xl bg-[#C4622D] text-white text-sm font-bold hover:bg-[#a94f20] disabled:opacity-40 flex items-center gap-2"
                >
                  <Sparkles size={15} />
                  <span>Générer l&apos;application</span>
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
