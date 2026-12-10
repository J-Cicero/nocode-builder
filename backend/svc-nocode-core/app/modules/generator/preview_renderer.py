from __future__ import annotations

from html import escape
from pathlib import Path
import re
import shutil
from urllib.parse import quote

from app.core.storage import get_previews_dir

SUPPORTED_PREVIEW_WEB_TYPES = frozenset(
    {"navbar", "hero", "stats-row", "data-table", "form", "card-grid", "text-section"}
)

_ALLOWED_CSS_PROPS = frozenset(
    {"color", "background-color", "padding", "margin", "text-align", "font-size", "font-weight", "border-radius"}
)
_CAMEL_TO_KEBAB = {
    "backgroundColor": "background-color",
    "textAlign": "text-align",
    "fontSize": "font-size",
    "fontWeight": "font-weight",
    "borderRadius": "border-radius",
}
_UNSAFE_CSS_RE = re.compile(r"url\s*\(|expression\s*\(|javascript:|data:|;|[{}<>]", re.IGNORECASE)


def _e(value: object, fallback: str = "") -> str:
    if value is None:
        return escape(fallback, quote=True)
    return escape(str(value), quote=True)


def sanitize_preview_url(raw: object) -> str:
    if not isinstance(raw, str):
        return "#"
    value = raw.strip()
    if not value:
        return "#"
    if any(ord(ch) <= 0x1F or ord(ch) == 0x7F for ch in value):
        return "#"
    if value.startswith("//"):
        return "#"
    if value.startswith(("/", "./", "../", "#")):
        return escape(value, quote=True)
    low = value.lower()
    if low.startswith(("http://", "https://", "mailto:", "tel:")):
        return escape(value, quote=True)
    return "#"


def sanitize_preview_styles(raw_styles: object) -> str:
    if not isinstance(raw_styles, dict):
        return ""
    parts: list[str] = []
    for k, v in raw_styles.items():
        css_key = _CAMEL_TO_KEBAB.get(str(k), str(k))
        if css_key not in _ALLOWED_CSS_PROPS:
            continue
        val_str = str(v).strip()
        if not val_str or len(val_str) > 80 or _UNSAFE_CSS_RE.search(val_str):
            continue
        parts.append(f"{css_key}:{escape(val_str, quote=True)}")
    return ";".join(parts)


def get_public_deployments_dir() -> Path:
    return get_previews_dir()


def slugify_page_path(path: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (path or "").strip().strip("/"))
    return cleaned or fallback


def build_static_site_files(project_name: str, pages: list[dict]) -> dict[str, str]:
    files: dict[str, str] = {}
    navigation_items: list[str] = []
    normalized_pages: list[dict] = []

    for index, page in enumerate(pages):
        slug = slugify_page_path(page.get("chemin", ""), f"page-{index + 1}")
        dev = slugify_page_path(page.get("type_page", "desktop"), "desktop")
        filename = f"{slug}-{dev}.html"
        normalized = {**page, "_preview_filename": filename}
        normalized_pages.append(normalized)
        navigation_items.append(
            f'<a href="./{quote(filename)}" class="nav-link">{_e(page.get("nom"), "Page")}</a>'
        )

    for page in normalized_pages:
        files[page["_preview_filename"]] = _render_page(project_name, page, navigation_items)

    home_page = next(
        (page for page in normalized_pages if page.get("est_accueil")),
        normalized_pages[0] if normalized_pages else None,
    )
    if home_page:
        files["index.html"] = _render_page(project_name, home_page, navigation_items)

    return files


def render_preview_site(project_name: str, pages: list[dict], deployment_id: str) -> str:
    root = get_public_deployments_dir() / deployment_id
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    for filename, content in build_static_site_files(project_name, pages).items():
        (root / filename).write_text(content, encoding="utf-8")
    return str(root)


def _render_page(project_name: str, page: dict, navigation_items: list[str]) -> str:
    components_html = "\n".join(_render_component(component) for component in page.get("composants", []))
    page_name = _e(page.get("nom"), "Page")
    safe_proj = _e(project_name, "Application")
    return f"""<!DOCTYPE html>
<html lang="fr">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{page_name} - {safe_proj}</title>
    <style>
      :root {{
        --bg: #faf7f2;
        --surface: #ffffff;
        --ink: #1f1612;
        --muted: #6b5b52;
        --accent: #c4622d;
        --line: #e6dacb;
      }}
      * {{ box-sizing: border-box; }}
      body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--ink); }}
      .shell {{ max-width: 1120px; margin: 0 auto; padding: 24px; }}
      .topbar {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 24px; padding: 16px 20px; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; }}
      .nav {{ display: flex; gap: 10px; flex-wrap: wrap; }}
      .nav-link {{ text-decoration: none; color: var(--ink); border: 1px solid var(--line); background: var(--bg); padding: 8px 12px; border-radius: 999px; font-size: 13px; }}
      .canvas {{ display: flex; flex-direction: column; gap: 18px; }}
      .block {{ background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 20px; width: 100%; }}
      .btn {{ display: inline-block; background: var(--accent); color: #fff; padding: 10px 18px; border-radius: 8px; text-decoration: none; border: none; font-weight: 600; }}
      .btn:disabled {{ opacity: 0.55; cursor: not-allowed; }}
      .input {{ width: 100%; border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; background: #fff; }}
      .label {{ display: block; margin-bottom: 6px; font-size: 13px; font-weight: 600; }}
      .muted {{ color: var(--muted); font-size: 14px; }}
      .unsupported {{ background: #fff7ed; border: 1px dashed #c2410c; border-radius: 12px; padding: 16px; color: #7c2d12; }}
      table {{ width: 100%; border-collapse: collapse; }}
      th, td {{ border-bottom: 1px solid var(--line); padding: 10px; text-align: left; }}
    </style>
  </head>
  <body>
    <div class="shell">
      <div class="topbar">
        <div>
          <h1 style="margin:0;font-size:20px;">{page_name}</h1>
          <p class="muted" style="margin:4px 0 0;">{safe_proj}</p>
        </div>
        <nav class="nav">{''.join(navigation_items)}</nav>
      </div>
      <main class="canvas">
        {components_html or '<div class="block"><p class="muted">Aucune section sur cette page.</p></div>'}
      </main>
    </div>
  </body>
</html>"""


def _render_component(component: dict) -> str:
    config = component.get("config") or {}
    props = config.get("props") or {}
    ui_type = str(config.get("uiType") or "text-section")
    inline_style = sanitize_preview_styles(config.get("styles") or props.get("styles"))
    style_attr = f' style="{inline_style}"' if inline_style else ""

    if ui_type == "navbar":
        title = _e(props.get("title") or config.get("title"), "Application")
        links = props.get("links", config.get("links", []))
        parts = []
        for item in links if isinstance(links, list) else []:
            if isinstance(item, dict):
                href = sanitize_preview_url(item.get("path") or item.get("href") or "#")
                label = _e(item.get("label") or item.get("path"), "Lien")
            else:
                href = "#"
                label = _e(item, "Lien")
            parts.append(f'<a href="{href}" style="margin-left:16px;color:#fff;text-decoration:none;font-weight:600;">{label}</a>')
        return f'<header class="block" style="display:flex;justify-content:space-between;align-items:center;background:#1e293b;color:#fff;"><h2 style="margin:0;font-size:18px;">{title}</h2><nav>{"".join(parts)}</nav></header>'

    if ui_type == "hero":
        title = _e(props.get("title") or config.get("title"), "Bienvenue")
        subtitle = _e(props.get("subtitle") or config.get("subtitle"), "")
        cta = props.get("cta") or config.get("cta") or {}
        cta_html = ""
        if isinstance(cta, dict) and cta.get("label"):
            href = sanitize_preview_url(cta.get("href") or cta.get("path") or "#")
            cta_html = f'<a href="{href}" class="btn">{_e(cta.get("label"))}</a>'
        return f'<section class="block"{style_attr} style="text-align:center;padding:36px 24px;"><h1 style="margin:0 0 12px;">{title}</h1><p class="muted" style="margin:0 auto 20px;max-width:600px;">{subtitle}</p>{cta_html}</section>'

    if ui_type == "text-section":
        title = _e(props.get("title") or config.get("title"), "")
        content = _e(props.get("content") or props.get("text") or config.get("content"), "")
        h_html = f'<h3 style="margin-top:0;">{title}</h3>' if title else ""
        return f'<section class="block"{style_attr}>{h_html}<p class="muted">{content}</p></section>'

    if ui_type == "stats-row":
        stats = props.get("stats", config.get("stats", []))
        if not isinstance(stats, list):
            stats = []
        cards_html = "".join(
            f'<div class="block" style="flex:1;min-width:180px;"><div class="muted">{_e(s.get("label") if isinstance(s, dict) else s, "Stat")}</div><div style="font-size:24px;font-weight:700;color:#c4622d;margin-top:6px;">{_e(s.get("value", "—") if isinstance(s, dict) else "—")}</div></div>'
            for s in stats
        )
        return f'<div style="display:flex;gap:16px;flex-wrap:wrap;">{cards_html}</div>'

    if ui_type == "data-table":
        title = _e(props.get("title") or config.get("title"), "Données")
        cols = props.get("columns", config.get("columns", []))
        if not isinstance(cols, list) or not cols:
            cols = ["Colonne"]
        ths = "".join(
            f'<th>{_e(c.get("label") or c.get("field") if isinstance(c, dict) else c)}</th>'
            for c in cols
        )
        return (
            f'<section class="block"{style_attr}><h3 style="margin-top:0;">{title}</h3>'
            f'<table><thead><tr>{ths}</tr></thead><tbody>'
            f'<tr><td class="muted" colspan="{max(len(cols), 1)}">Aperçu : les données apparaissent dans l&#x27;application exportée</td></tr>'
            f'</tbody></table></section>'
        )

    if ui_type == "form":
        title = _e(props.get("title") or config.get("title"), "Formulaire")
        fields = props.get("fields", config.get("fields", []))
        f_html = "".join(
            f'<div style="margin-bottom:12px;"><label class="label">{_e(f.get("label") or f.get("name") if isinstance(f, dict) else f, "Champ")}</label><input class="input" type="text" disabled /></div>'
            for f in (fields if isinstance(fields, list) else [])
        )
        return (
            f'<section class="block"{style_attr}><h3 style="margin-top:0;">{title}</h3>'
            f'<form>{f_html}<p class="muted">Ce formulaire sera connecté à l&#x27;API de l&#x27;application</p>'
            f'<button type="button" class="btn" disabled>Enregistrer</button></form></section>'
        )

    if ui_type == "card-grid":
        title = _e(props.get("title") or config.get("title"), "Éléments")
        return (
            f'<section class="block"{style_attr}><h3 style="margin-top:0;">{title}</h3>'
            f'<p class="muted">Aperçu : les données apparaissent dans l&#x27;application exportée</p></section>'
        )

    # Mobile types & unknown types
    safe_type = _e(ui_type, "inconnue")
    title = _e(props.get("title") or config.get("title"), "")
    t_html = f'<p class="muted" style="margin:6px 0 0;">{title}</p>' if title else ""
    return f'<div class="unsupported"><strong>Section « {safe_type} » non prise en charge dans l&#x27;export web</strong>{t_html}</div>'
