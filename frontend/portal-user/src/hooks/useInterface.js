import { useCallback, useEffect, useRef, useState } from "react";
import interfaceApi from "../api/interfaceApi";
import { emitAppError, formatApiError } from "../api/client";

const byOrdre = (a, b) => (a?.ordre ?? 0) - (b?.ordre ?? 0);

/**
 * useInterface — Gestionnaire de l'interface du Système B (Lot 11 Partie 4).
 * Chaque modification est persistée par le serveur (PATCH/POST/DELETE).
 * En cas d'échec, un toast d'erreur est affiché et l'état revient à l'état serveur.
 */
export function useInterface(projectId) {
  const [pages, setPages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const reqIdRef = useRef(0);

  const hydrate = useCallback(
    async (pid = projectId, signal) => {
      if (!pid) return;
      const reqId = ++reqIdRef.current;
      setLoading(true);
      setError(null);
      try {
        const { data } = await interfaceApi.getInterface(pid, { signal });
        if (reqId !== reqIdRef.current) return;
        const pageList = (data.pages || []).slice().sort(byOrdre);
        setPages(pageList);
      } catch (err) {
        if (reqId !== reqIdRef.current || err?.code === "ABORTED") return;
        setError(formatApiError(err));
      } finally {
        if (reqId === reqIdRef.current) {
          setLoading(false);
        }
      }
    },
    [projectId]
  );

  useEffect(() => {
    const controller = new AbortController();
    hydrate(projectId, controller.signal);
    return () => controller.abort();
  }, [hydrate, projectId]);

  const withServerRollback = useCallback(
    async (action) => {
      try {
        return await action();
      } catch (err) {
        emitAppError(err);
        await hydrate(projectId);
        throw err;
      }
    },
    [hydrate, projectId]
  );

  const createPage = useCallback(
    (payload) =>
      withServerRollback(async () => {
        const { data } = await interfaceApi.createPage(projectId, payload);
        setPages((prev) => [...prev, data].sort(byOrdre));
        return data;
      }),
    [projectId, withServerRollback]
  );

  const updatePage = useCallback(
    (pageId, updates) =>
      withServerRollback(async () => {
        const { data } = await interfaceApi.updatePage(pageId, updates);
        setPages((prev) =>
          prev.map((p) => (p.tracking_id === pageId ? { ...p, ...data } : p))
        );
        return data;
      }),
    [withServerRollback]
  );

  const deletePage = useCallback(
    (pageId) =>
      withServerRollback(async () => {
        await interfaceApi.deletePage(pageId);
        setPages((prev) => prev.filter((p) => p.tracking_id !== pageId));
      }),
    [withServerRollback]
  );

  const createComponent = useCallback(
    (pageId, payload) =>
      withServerRollback(async () => {
        const { data } = await interfaceApi.createComponent(pageId, payload);
        setPages((prev) =>
          prev.map((page) => {
            if (page.tracking_id === pageId) {
              const comps = [...(page.composants || []), data];
              return { ...page, composants: comps };
            }
            return page;
          })
        );
        return data;
      }),
    [withServerRollback]
  );

  const updateComponent = useCallback(
    (compId, updates) =>
      withServerRollback(async () => {
        const { data } = await interfaceApi.updateComponent(compId, updates);
        setPages((prev) =>
          prev.map((page) => ({
            ...page,
            composants: (page.composants || []).map((c) =>
              c.tracking_id === compId ? { ...c, ...data } : c
            ),
          }))
        );
        return data;
      }),
    [withServerRollback]
  );

  const deleteComponent = useCallback(
    (compId) =>
      withServerRollback(async () => {
        await interfaceApi.deleteComponent(compId);
        setPages((prev) =>
          prev.map((page) => ({
            ...page,
            composants: (page.composants || []).filter((c) => c.tracking_id !== compId),
          }))
        );
      }),
    [withServerRollback]
  );

  const updateSection = useCallback(
    (sectionId, updates) =>
      withServerRollback(async () => {
        const { data } = await interfaceApi.updateSection(sectionId, updates);
        setPages((prev) =>
          prev.map((page) => ({
            ...page,
            sections: (page.sections || []).map((s) =>
              s.tracking_id === sectionId ? { ...s, ...data } : s
            ),
          }))
        );
        return data;
      }),
    [withServerRollback]
  );

  const deleteSection = useCallback(
    (sectionId) =>
      withServerRollback(async () => {
        await interfaceApi.deleteSection(sectionId);
        setPages((prev) =>
          prev.map((page) => ({
            ...page,
            sections: (page.sections || []).filter((s) => s.tracking_id !== sectionId),
          }))
        );
      }),
    [withServerRollback]
  );

  return {
    pages,
    loading,
    error,
    hydrate,
    createPage,
    updatePage,
    deletePage,
    createComponent,
    updateComponent,
    deleteComponent,
    updateSection,
    deleteSection,
  };
}

export default useInterface;
