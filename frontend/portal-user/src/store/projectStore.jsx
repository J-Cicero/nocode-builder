import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from "react";
import projectsApi from "../api/projectsApi";
import { formatApiError } from "../api/client";
import { useAuth } from "./authStore";

const ProjectContext = createContext();

export function ProjectProvider({ children }) {
  const { token, isAuthenticated } = useAuth();
  const [projects, setProjects] = useState([]);
  const [currentProject, setCurrentProject] = useState(null);
  const [activeTab, setActiveTab] = useState("interface");
  const [activeView, setActiveView] = useState("interface");
  const [viewportMode, setViewportMode] = useState("desktop");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const reqIdRef = useRef(0);

  const loadProjects = useCallback(
    async (signal) => {
      if (!token && !isAuthenticated) {
        setProjects([]);
        setLoading(false);
        return;
      }
      const reqId = ++reqIdRef.current;
      setLoading(true);
      setError(null);
      try {
        const { data } = await projectsApi.getAll({ signal });
        if (reqId !== reqIdRef.current) return;
        const arr = Array.isArray(data) ? data : (Array.isArray(data?.projects) ? data.projects : []);
        setProjects(arr.map((p) => ({ ...p, tracking_id: p.tracking_id || p.uuid })));
      } catch (err) {
        if (reqId !== reqIdRef.current || err?.code === "ABORTED") return;
        setError(formatApiError(err));
      } finally {
        if (reqId === reqIdRef.current) {
          setLoading(false);
        }
      }
    },
    [token, isAuthenticated]
  );

  useEffect(() => {
    const controller = new AbortController();
    loadProjects(controller.signal);
    return () => controller.abort();
  }, [loadProjects]);

  const createProject = async (data) => {
    setError(null);
    try {
      const payload = {
        name: data.name,
        description: data.description || null,
        is_public: data.is_public || false,
      };
      const { data: created } = await projectsApi.create(payload);
      const mappedCreated = { ...created, tracking_id: created.tracking_id || created.uuid };
      setProjects((prev) => {
        const currentProjects = Array.isArray(prev) ? prev : [];
        return [...currentProjects, mappedCreated];
      });
      return mappedCreated;
    } catch (err) {
      const msg = formatApiError(err);
      setError(msg);
      throw err;
    }
  };

  const deleteProject = async (tracking_id) => {
    await projectsApi.delete(tracking_id);
    setProjects((prev) => prev.filter((p) => p.tracking_id !== tracking_id));
    if (currentProject?.tracking_id === tracking_id) {
      setCurrentProject(null);
    }
  };

  const updateProject = async (tracking_id, updates) => {
    const { data } = await projectsApi.update(tracking_id, updates);
    setProjects((prev) =>
      prev.map((p) => (p.tracking_id === tracking_id ? data : p))
    );
    if (currentProject?.tracking_id === tracking_id) {
      setCurrentProject(data);
    }
    return data;
  };

  const value = {
    projects,
    currentProject,
    activeTab,
    loading,
    error,
    loadProjects,
    createProject,
    deleteProject,
    updateProject,
    setCurrentProject,
    setActiveTab,
    activeView,
    setActiveView,
    viewportMode,
    setViewportMode,
  };

  return <ProjectContext.Provider value={value}>{children}</ProjectContext.Provider>;
}

export function useProjects() {
  const context = useContext(ProjectContext);
  if (!context) {
    throw new Error("useProjects must be used within ProjectProvider");
  }
  return context;
}
