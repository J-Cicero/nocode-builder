import React, { useRef, useState } from "react";
import { useProjects } from "../../store/projectStore";
import { useToast } from "../../context/ToastContext";
import {
  Layout,
  Database,
  Zap,
  ArrowLeft,
  Monitor,
  Tablet,
  Download,
  Sparkles,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import schemaApi from "../../api/schemaApi";
import interfaceApi from "../../api/interfaceApi";
import aiApi from "../../api/aiApi";
import { formatApiError } from "../../api/client";
import RegenerateConfirmModal from "../workspace/RegenerateConfirmModal";
import ExportPanel from "./ExportPanel";

export default function EditorHeader() {
  const { currentProject, activeView, setActiveView, viewportMode, setViewportMode } = useProjects();
  const navigate = useNavigate();
  const toast = useToast();

  const [isExportOpen, setIsExportOpen] = useState(false);
  const [exportTablesCount, setExportTablesCount] = useState(0);

  const [isRegenOpen, setIsRegenOpen] = useState(false);
  const [regenLoading, setRegenLoading] = useState(false);
  const [regenCounts, setRegenCounts] = useState({ tables: 0, pages: 0, sections: 0 });
  const regenBtnRef = useRef(null);

  const projectId = currentProject?.tracking_id || currentProject?.uuid || currentProject?.id;

  const loadProjectCounts = async (pid) => {
    let tables = 0;
    let pages = 0;
    let sections = 0;
    try {
      const { data: sch } = await schemaApi.getSchema(pid);
      tables = Array.isArray(sch?.tables) ? sch.tables.length : 0;
    } catch {
      tables = 0;
    }
    try {
      const { data: iface } = await interfaceApi.getInterface(pid);
      const pList = Array.isArray(iface?.pages) ? iface.pages : [];
      pages = pList.length;
      sections = pList.reduce((acc, p) => acc + (Array.isArray(p.sections) ? p.sections.length : 0), 0);
    } catch {
      pages = 0;
      sections = 0;
    }
    return { tables, pages, sections };
  };

  const handleOpenExport = async () => {
    if (!projectId) return;
    const counts = await loadProjectCounts(projectId);
    setExportTablesCount(counts.tables);
    setIsExportOpen(true);
  };

  const handleOpenRegenerate = async () => {
    if (!projectId) return;
    const counts = await loadProjectCounts(projectId);
    setRegenCounts(counts);
    setIsRegenOpen(true);
  };

  const handleConfirmRegenerate = async () => {
    if (!projectId || regenLoading) return;
    setRegenLoading(true);
    try {
      await aiApi.generateApp(
        projectId,
        { description: currentProject?.description || currentProject?.name || "Application complète" },
        { replace: true }
      );
      setIsRegenOpen(false);
      toast.success("Application regénérée avec succès.");
      window.dispatchEvent(new CustomEvent("enoc:refresh-editor"));
    } catch (err) {
      toast.error(formatApiError(err));
      window.dispatchEvent(new CustomEvent("enoc:refresh-editor"));
    } finally {
      setRegenLoading(false);
    }
  };

  const tabs = [
    { id: "interface", label: "Interface", icon: Layout },
    { id: "data", label: "Données", icon: Database },
    { id: "logic", label: "Logique", icon: Zap },
  ];

  return (
    <>
      <div className="h-14 bg-white border-b border-gray-200 flex items-center justify-between px-4 shadow-sm z-50">
        <div className="flex items-center gap-4">
          <button
            type="button"
            aria-label="Retour au tableau de bord"
            onClick={() => navigate("/app/dashboard")}
            className="p-1.5 hover:bg-[#FBF4E9] rounded-xl text-[#A08060] transition-colors"
          >
            <ArrowLeft size={16} />
          </button>

          <div className="flex flex-col">
            <span className="font-bold text-sm text-[#1A0E0A] truncate max-w-[200px]">
              {currentProject?.name || "Projet"}
            </span>
          </div>

          <div className="flex items-center bg-[#FBF4E9] p-1 rounded-xl border border-[#E8D9C4]">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              const active = activeView === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveView(tab.id)}
                  className={`px-3 py-1 rounded-lg text-xs font-bold flex items-center gap-1.5 transition-all ${
                    active ? "bg-white text-[#C4622D] shadow-sm" : "text-[#7A5C44]"
                  }`}
                >
                  <Icon size={14} />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden md:flex items-center bg-[#FBF4E9] p-1 rounded-xl border border-[#E8D9C4] mr-2">
            <button
              type="button"
              aria-label="Vue bureau"
              onClick={() => setViewportMode("desktop")}
              className={`p-1.5 rounded-lg ${viewportMode === "desktop" ? "bg-white text-[#C4622D]" : "text-[#A08060]"}`}
            >
              <Monitor size={15} />
            </button>
            <button
              type="button"
              aria-label="Vue tablette"
              onClick={() => setViewportMode("tablet")}
              className={`p-1.5 rounded-lg ${viewportMode === "tablet" ? "bg-white text-[#C4622D]" : "text-[#A08060]"}`}
            >
              <Tablet size={15} />
            </button>
          </div>

          <button
            ref={regenBtnRef}
            type="button"
            onClick={handleOpenRegenerate}
            className="px-3 py-1.5 rounded-xl border border-[#E8D9C4] bg-[#FBF4E9] text-[#1A0E0A] text-xs font-bold hover:border-[#C4622D] flex items-center gap-1.5"
          >
            <Sparkles size={14} className="text-[#C4622D]" />
            <span>Regénérer avec l&apos;IA</span>
          </button>

          <button
            type="button"
            onClick={handleOpenExport}
            className="px-3.5 py-1.5 rounded-xl bg-[#C4622D] text-white text-xs font-bold hover:bg-[#a94f20] flex items-center gap-1.5"
          >
            <Download size={14} />
            <span>Télécharger le projet</span>
          </button>
        </div>
      </div>

      <RegenerateConfirmModal
        isOpen={isRegenOpen}
        onClose={() => setIsRegenOpen(false)}
        onConfirm={handleConfirmRegenerate}
        counts={regenCounts}
        loading={regenLoading}
        triggerRef={regenBtnRef}
      />

      {isExportOpen && (
        <div className="fixed inset-0 z-[250] bg-black/40 backdrop-blur-sm flex items-center justify-center p-4">
          <ExportPanel
            projectId={projectId}
            projectName={currentProject?.name || "application"}
            tablesCount={exportTablesCount}
            onGoToSchema={() => {
              setIsExportOpen(false);
              setActiveView("data");
            }}
            onClose={() => setIsExportOpen(false)}
          />
        </div>
      )}
    </>
  );
}
