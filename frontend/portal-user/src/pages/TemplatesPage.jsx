import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Loader2, Sparkles } from 'lucide-react';
import Navbar from '../components/layout/Navbar';
import templatesApi from '../api/templatesApi';
import { formatApiError } from '../api/client';
import { useAuth } from '../store/authStore';
import { useProjects } from '../store/projectStore';
import { useToast } from '../context/ToastContext';

/**
 * Page Catalogue de Modèles (Lot 11 Partie 1.1).
 * - Charge la liste exclusivement depuis GET /api/templates (aucun modèle codé en dur)
 * - Instancie en UN SEUL appel atomique POST /templates/{id}/instantiate
 */
export default function TemplatesPage() {
  const navigate = useNavigate();
  const { isAuthenticated } = useAuth();
  const { loadProjects } = useProjects();
  const toast = useToast();

  const [templates, setTemplates] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [creatingId, setCreatingId] = useState(null);
  const reqIdRef = useRef(0);

  const fetchTemplates = useCallback(async (signal) => {
    const reqId = ++reqIdRef.current;
    setLoading(true);
    setError(null);
    try {
      const { data } = await templatesApi.list({ signal });
      if (reqId !== reqIdRef.current) return;
      setTemplates(Array.isArray(data) ? data : []);
    } catch (err) {
      if (reqId !== reqIdRef.current || err?.code === 'ABORTED') return;
      setError(formatApiError(err));
    } finally {
      if (reqId === reqIdRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchTemplates(controller.signal);
    return () => controller.abort();
  }, [fetchTemplates]);

  const handleUseTemplate = async (tpl) => {
    if (!isAuthenticated) {
      navigate('/login?next=%2Ftemplates');
      return;
    }
    if (creatingId) return;
    setCreatingId(tpl.id);
    try {
      const { data } = await templatesApi.instantiate(tpl.id, {
        name: tpl.name,
        description: tpl.description || undefined,
      });
      await loadProjects?.();
      toast.success(`Projet « ${data.name} » créé depuis le modèle.`);
      navigate(`/app/editor/${data.tracking_id}`);
    } catch (err) {
      toast.error(formatApiError(err));
      await loadProjects?.();
    } finally {
      setCreatingId(null);
    }
  };

  return (
    <div className="min-h-screen flex flex-col bg-[#FBF4E9]">
      <Navbar />

      <main className="flex-1 max-w-6xl mx-auto w-full px-6 py-10 space-y-8">
        <div className="flex items-center justify-between gap-4">
          <div>
            <button
              type="button"
              onClick={() => navigate(isAuthenticated ? '/app/dashboard' : '/')}
              className="inline-flex items-center gap-1.5 text-sm font-semibold text-[#7A5C44] hover:text-[#C4622D] mb-2"
            >
              <ArrowLeft size={16} />
              <span>Retour</span>
            </button>
            <h1 className="text-3xl font-serif font-bold text-[#1A0E0A]">
              Modèles prêts à l&apos;emploi
            </h1>
            <p className="text-[#7A5C44] mt-1">
              Démarrez immédiatement avec un schéma de données et des pages configurés par le serveur.
            </p>
          </div>
        </div>

        {loading ? (
          <div role="status" className="py-16 text-center text-[#7A5C44]">
            Chargement des modèles...
          </div>
        ) : error ? (
          <div role="alert" className="p-6 bg-red-50 border border-red-200 rounded-2xl flex items-center justify-between gap-4">
            <span className="text-red-700 font-medium">{error}</span>
            <button
              type="button"
              onClick={() => fetchTemplates()}
              className="px-4 py-2 rounded-xl bg-[#C4622D] text-white font-bold text-sm"
            >
              Réessayer
            </button>
          </div>
        ) : templates.length === 0 ? (
          <div className="p-12 bg-white rounded-2xl border border-[#E8D9C4] text-center text-[#7A5C44]">
            Aucun modèle disponible pour le moment.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            {templates.map((tpl) => (
              <div
                key={tpl.id}
                className="bg-white rounded-2xl border border-[#E8D9C4] p-6 flex flex-col justify-between gap-5 shadow-sm"
              >
                <div className="space-y-3">
                  <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#FFF0E8] text-[#C4622D] text-xs font-bold">
                    <Sparkles size={13} />
                    <span>
                      {tpl.tables_count ?? 0} tables · {tpl.pages_count ?? 0} pages
                    </span>
                  </div>
                  <h2 className="text-xl font-serif font-bold text-[#1A0E0A]">{tpl.name}</h2>
                  <p className="text-sm text-[#7A5C44] leading-relaxed">{tpl.description}</p>
                  {Array.isArray(tpl.section_types) && tpl.section_types.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {tpl.section_types.map((st) => (
                        <span
                          key={st}
                          className="px-2 py-0.5 rounded-md bg-[#FBF4E9] border border-[#E8D9C4] text-[11px] font-medium text-[#7A5C44]"
                        >
                          {st}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <button
                  type="button"
                  disabled={Boolean(creatingId)}
                  onClick={() => handleUseTemplate(tpl)}
                  className="w-full py-3 px-4 rounded-xl bg-[#C4622D] text-white font-bold text-sm hover:bg-[#a94f20] disabled:opacity-40 flex items-center justify-center gap-2"
                >
                  {creatingId === tpl.id && <Loader2 size={15} className="animate-spin" />}
                  <span>Utiliser ce modèle</span>
                </button>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
