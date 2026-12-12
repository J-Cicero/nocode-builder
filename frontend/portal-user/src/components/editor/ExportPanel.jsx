import React, { useEffect, useRef, useState } from 'react';
import { Download, Eye, Copy, AlertTriangle, CheckCircle2, Loader2, X } from 'lucide-react';
import generatorApi from '../../api/generatorApi';
import { formatApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';

/**
 * Nettoie un nom de fichier d'archive pour n'autoriser que [A-Za-z0-9._-].
 */
export function sanitizeExportFilename(rawName) {
  const base = String(rawName || 'application')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/\.{2,}/g, '_')
    .replace(/[^A-Za-z0-9._-]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 80);
  const safe = base || 'application';
  return safe.endsWith('.zip') ? safe : `${safe}.zip`;
}

/**
 * Panneau d'export ZIP et d'aperçu statique (Lot 11 Partie 3).
 * - Aucune option Vercel
 * - Désactivé avec explication si 0 table
 * - Affiche warnings avant ET après le téléchargement
 * - Traduit EXPORT_INVALID_NAMES (avec lien vers l'écran schéma) et EXPORT_TOO_LARGE
 * - Annule la requête au démontage (AbortController)
 */
export default function ExportPanel({
  projectId,
  projectName = 'application',
  tablesCount = 0,
  onGoToSchema,
  onClose,
}) {
  const toast = useToast();
  const [exportStatus, setExportStatus] = useState('idle'); // idle | preparing | downloading | done | error
  const [warnings, setWarnings] = useState([]);
  const [exportError, setExportError] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewUrl, setPreviewUrl] = useState(null);
  const [previewError, setPreviewError] = useState(null);
  const abortRef = useRef(null);

  useEffect(() => {
    return () => {
      if (abortRef.current) {
        abortRef.current.abort();
      }
    };
  }, []);

  const hasTables = Number(tablesCount) > 0;

  const handleDownloadProject = async () => {
    if (!projectId || !hasTables || exportStatus === 'preparing' || exportStatus === 'downloading') return;
    if (abortRef.current) abortRef.current.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setExportStatus('preparing');
    setExportError(null);
    setWarnings([]);

    try {
      const genRes = await generatorApi.generate(
        projectId,
        { nom: projectName || 'application' },
        { signal: controller.signal }
      );
      const genWarnings = Array.isArray(genRes.data?.warnings) ? genRes.data.warnings : [];
      setWarnings(genWarnings);

      const trackingId = genRes.data?.tracking_id;
      if (!trackingId) {
        throw new Error('Identifiant de génération manquant.');
      }

      setExportStatus('downloading');
      const dlRes = await generatorApi.download(trackingId, { signal: controller.signal });
      const blob = dlRes.data instanceof Blob ? dlRes.data : new Blob([dlRes.data], { type: 'application/zip' });
      const filename = sanitizeExportFilename(projectName);

      if (typeof window !== 'undefined' && window.URL?.createObjectURL) {
        const url = window.URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        if (window.URL.revokeObjectURL) {
          window.URL.revokeObjectURL(url);
        }
      }

      setExportStatus('done');
      if (genWarnings.length > 0) {
        toast.info(`Le projet a été exporté avec ${genWarnings.length} avertissements.`);
      } else {
        toast.success(`Archive ${filename} téléchargée.`);
      }
    } catch (err) {
      if (err?.code === 'ABORTED') return;
      setExportStatus('error');
      setExportError({
        code: err?.code || 'EXPORT_ERROR',
        message: formatApiError(err),
        details: err?.details || null,
      });
    }
  };

  const handleDeployPreview = async () => {
    if (!projectId || previewLoading) return;
    if (abortRef.current) abortRef.current.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const res = await generatorApi.deployPreview(projectId, { signal: controller.signal });
      const url = res.data?.preview_url || (res.data?.deployment_id ? `/public-deployments/${res.data.deployment_id}/` : null);
      if (!url) {
        throw new Error("Adresse d'aperçu introuvable.");
      }
      setPreviewUrl(url);
      toast.success('Aperçu statique prêt.');
    } catch (err) {
      if (err?.code === 'ABORTED') return;
      setPreviewError(formatApiError(err));
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleCopyPreviewUrl = async () => {
    if (!previewUrl) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(previewUrl);
        toast.success('Lien copié dans le presse-papiers.');
      } else {
        toast.info(previewUrl);
      }
    } catch (err) {
      toast.error(formatApiError(err));
    }
  };

  return (
    <div className="bg-white rounded-2xl border border-[#E8D9C4] shadow-xl p-6 space-y-5 max-w-lg w-full">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-bold text-[#1A0E0A]">Export et Aperçu</h2>
        {onClose && (
          <button
            type="button"
            aria-label="Fermer le panneau d'export"
            onClick={onClose}
            className="p-1.5 rounded-lg text-gray-400 hover:text-gray-700"
          >
            <X size={18} />
          </button>
        )}
      </div>

      {/* Section Téléchargement ZIP */}
      <div className="space-y-3">
        <button
          type="button"
          disabled={!hasTables || exportStatus === 'preparing' || exportStatus === 'downloading'}
          onClick={handleDownloadProject}
          className="w-full py-3 px-4 rounded-xl bg-[#C4622D] text-white font-bold text-sm hover:bg-[#a94f20] disabled:opacity-40 flex items-center justify-center gap-2"
        >
          {(exportStatus === 'preparing' || exportStatus === 'downloading') ? (
            <Loader2 size={16} className="animate-spin" />
          ) : (
            <Download size={16} />
          )}
          <span>
            {exportStatus === 'preparing'
              ? 'Préparation de l’archive...'
              : exportStatus === 'downloading'
              ? 'Téléchargement en cours...'
              : 'Télécharger le projet'}
          </span>
        </button>

        {!hasTables && (
          <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-xl p-3">
            Ajoutez au moins une table de données avant de télécharger le projet.
          </p>
        )}

        {exportStatus === 'done' && (
          <div className="flex items-center gap-2 text-sm text-green-700 bg-green-50 border border-green-200 rounded-xl p-3">
            <CheckCircle2 size={16} className="shrink-0" />
            <span>
              {warnings.length > 0
                ? `Le projet a été exporté avec ${warnings.length} avertissements`
                : 'Export terminé avec succès.'}
            </span>
          </div>
        )}

        {warnings.length > 0 && (
          <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 space-y-2" role="status">
            <div className="flex items-center gap-2 text-sm font-bold text-amber-900">
              <AlertTriangle size={16} />
              <span>Avertissements ({warnings.length})</span>
            </div>
            <ul className="list-disc pl-5 text-xs text-amber-800 space-y-1">
              {warnings.map((w, idx) => (
                <li key={idx}>{w}</li>
              ))}
            </ul>
          </div>
        )}

        {exportError && (
          <div role="alert" className="bg-red-50 border border-red-200 rounded-xl p-4 space-y-2 text-sm text-red-700">
            <p className="font-semibold">{exportError.message}</p>
            {exportError.code === 'EXPORT_INVALID_NAMES' && exportError.details && (
              <div className="space-y-2">
                {Array.isArray(exportError.details) ? (
                  <ul className="list-disc pl-5 text-xs">
                    {exportError.details.map((d, i) => (
                      <li key={i}>{String(d)}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs">{String(exportError.details)}</p>
                )}
                {onGoToSchema && (
                  <button
                    type="button"
                    onClick={onGoToSchema}
                    className="text-xs font-bold underline text-[#C4622D]"
                  >
                    Ouvrir l&apos;écran de schéma
                  </button>
                )}
              </div>
            )}
            {exportError.code === 'EXPORT_TOO_LARGE' && exportError.details && (
              <p className="text-xs">{String(exportError.details)}</p>
            )}
          </div>
        )}
      </div>

      {/* Section Aperçu statique (sans Vercel) */}
      <div className="pt-4 border-t border-[#E8D9C4] space-y-3">
        <button
          type="button"
          disabled={previewLoading}
          onClick={handleDeployPreview}
          className="w-full py-2.5 px-4 rounded-xl border border-[#E8D9C4] bg-[#FBF4E9] text-[#1A0E0A] font-semibold text-sm hover:border-[#C4622D] flex items-center justify-center gap-2 disabled:opacity-40"
        >
          {previewLoading ? <Loader2 size={16} className="animate-spin" /> : <Eye size={16} />}
          <span>Voir l&apos;aperçu</span>
        </button>

        {previewError && (
          <div role="alert" className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-xl p-3">
            {previewError}
          </div>
        )}

        {previewUrl && (
          <div className="bg-[#FBF4E9] border border-[#E8D9C4] rounded-xl p-3 flex items-center justify-between gap-2">
            <a
              href={previewUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="text-xs font-bold text-[#C4622D] underline truncate"
            >
              Ouvrir l&apos;aperçu ({previewUrl})
            </a>
            <button
              type="button"
              onClick={handleCopyPreviewUrl}
              className="px-2.5 py-1.5 rounded-lg bg-white border border-[#E8D9C4] text-xs font-semibold text-[#1A0E0A] hover:border-[#C4622D] flex items-center gap-1 shrink-0"
            >
              <Copy size={13} />
              <span>Copier le lien</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
