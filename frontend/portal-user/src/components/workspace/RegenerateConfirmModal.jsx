import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, X, Loader2 } from 'lucide-react';

/**
 * Fenêtre de confirmation accessible pour la régénération IA (Lot 11 Partie 2).
 * - role="dialog", aria-modal="true"
 * - Piège de focus (Tab / Shift+Tab)
 * - Fermeture par Échap
 * - Restauration du focus vers le bouton déclencheur
 * - Case obligatoire « Je comprends que mes modifications seront remplacées »
 */
export default function RegenerateConfirmModal({
  isOpen,
  onClose,
  onConfirm,
  counts = { tables: 0, pages: 0, sections: 0 },
  loading = false,
  triggerRef = null,
}) {
  const [confirmed, setConfirmed] = useState(false);
  const dialogRef = useRef(null);
  const prevFocusedRef = useRef(null);

  useEffect(() => {
    if (!isOpen) {
      setConfirmed(false);
      return undefined;
    }

    prevFocusedRef.current = triggerRef?.current || document.activeElement;
    const dialogEl = dialogRef.current;

    const getFocusable = () => {
      if (!dialogEl) return [];
      return Array.from(
        dialogEl.querySelectorAll(
          'button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])'
        )
      );
    };

    const focusables = getFocusable();
    if (focusables.length > 0) {
      focusables[0].focus();
    }

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        if (!loading) onClose();
        return;
      }
      if (e.key === 'Tab') {
        const items = getFocusable();
        if (items.length === 0) return;
        const first = items[0];
        const last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      const target = prevFocusedRef.current;
      if (target && typeof target.focus === 'function') {
        target.focus();
      }
    };
  }, [isOpen, loading, onClose, triggerRef]);

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-[300] flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm">
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="regen-dialog-title"
        className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-[#E8D9C4] space-y-5"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-amber-100 text-amber-700 flex items-center justify-center shrink-0">
              <AlertTriangle size={20} />
            </div>
            <h2 id="regen-dialog-title" className="text-lg font-bold text-[#1A0E0A]">
              Remplacer le contenu du projet ?
            </h2>
          </div>
          <button
            type="button"
            aria-label="Fermer"
            disabled={loading}
            onClick={onClose}
            className="p-1.5 text-gray-400 hover:text-gray-700 rounded-lg"
          >
            <X size={18} />
          </button>
        </div>

        <div className="text-sm text-[#7A5C44] space-y-2">
          <p>Cette action va remplacer le contenu existant de ce projet :</p>
          <ul className="bg-[#FBF4E9] border border-[#E8D9C4] rounded-xl p-3 space-y-1 text-[#1A0E0A] font-medium">
            <li>{counts.tables} table(s) de données</li>
            <li>{counts.pages} page(s)</li>
            <li>{counts.sections} section(s)</li>
          </ul>
        </div>

        <label className="flex items-start gap-2.5 text-sm text-[#1A0E0A] cursor-pointer select-none">
          <input
            type="checkbox"
            checked={confirmed}
            disabled={loading}
            onChange={(e) => setConfirmed(e.target.checked)}
            className="mt-1 accent-[#C4622D]"
          />
          <span>Je comprends que mes modifications seront remplacées</span>
        </label>

        <div className="flex justify-end gap-3 pt-2">
          <button
            type="button"
            disabled={loading}
            onClick={onClose}
            className="px-4 py-2 rounded-xl border border-[#E8D9C4] text-sm font-semibold text-[#7A5C44] hover:bg-[#FBF4E9]"
          >
            Annuler
          </button>
          <button
            type="button"
            disabled={!confirmed || loading}
            onClick={() => onConfirm()}
            className="px-4 py-2 rounded-xl bg-[#C4622D] text-white text-sm font-bold hover:bg-[#a94f20] disabled:opacity-40 flex items-center gap-2"
          >
            {loading && <Loader2 size={15} className="animate-spin" />}
            <span>Remplacer</span>
          </button>
        </div>
      </div>
    </div>
  );
}
