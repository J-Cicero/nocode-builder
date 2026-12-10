import json
import keyword
import os
from pathlib import Path
import re
import unicodedata
import zipfile
import shutil
from uuid import uuid4
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.storage import get_exports_dir, prune_project_exports
from app.modules.projects.repository import ProjectRepository
from app.modules.schema.repository import (
    SchemaRepository,
    TableSchemaRepository,
    FieldRepository,
    RelationRepository,
)
from app.modules.workflow_engine.repository import WorkflowRepository
from app.modules.interface_builder.repository import InterfaceRepository, PageRepository, ComposantRepository, SectionRepository


WEB_RUNTIME_DIR = Path(__file__).resolve().parent / "web_runtime"
SUPPORTED_WEB_SECTIONS = frozenset(
    {
        "navbar",
        "hero",
        "text-section",
        "stats-row",
        "card-grid",
        "data-table",
        "form",
    }
)

_IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_MAX_IDENTIFIER_LEN = 63

_PYTHON_RESERVED = frozenset(
    set(keyword.kwlist)
    | set(getattr(keyword, "softkwlist", []))
    | {"true", "false", "none", "self", "cls", "object", "type", "list", "dict", "set", "str", "int", "float", "bool"}
)

_SQL_RESERVED = frozenset(
    {
        "all", "alter", "and", "any", "as", "asc", "between", "by", "case", "check",
        "column", "constraint", "create", "cross", "database", "default", "delete",
        "desc", "distinct", "drop", "else", "end", "exists", "false", "foreign",
        "from", "full", "grant", "group", "having", "in", "index", "inner", "insert",
        "into", "is", "join", "key", "left", "like", "limit", "not", "null", "offset",
        "on", "or", "order", "outer", "primary", "public", "references", "revoke",
        "right", "schema", "select", "set", "table", "then", "trigger", "true",
        "union", "unique", "update", "user", "values", "view", "when", "where",
    }
)

_API_RESERVED = frozenset(
    {
        "auth",
        "users",
        "health",
        "docs",
        "openapi",
        "config",
        "me",
        "app_auth_users",
    }
)

_FIELD_SYSTEM_RESERVED = frozenset({"id", "created_at", "updated_at"})
_ALL_RESERVED = _PYTHON_RESERVED | _SQL_RESERVED | _API_RESERVED


MAX_EXPORT_TABLES = 50
MAX_EXPORT_FIELDS_PER_TABLE = 100
MAX_EXPORT_PAGES = 50
MAX_EXPORT_SECTIONS_PER_PAGE = 200
MAX_EXPORT_ZIP_BYTES = 20 * 1024 * 1024


class ExportInvalidNamesError(Exception):
    """Levée avant toute écriture disque lorsque des noms de tables/champs sont invalides."""

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


class ExportTooLargeError(Exception):
    """Levée lorsqu'un projet dépasse les limites de taille d'export."""

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(detail)


def safe_identifier(name: str, kind: str) -> str:
    """Valide et retourne un identifiant sûr pour le code Python/SQL généré.

    kind doit valoir 'table', 'field', 'class' ou 'file'.
    Lève ValueError avec un message explicite si le nom est invalide.
    """
    if kind not in {"table", "field", "class", "file"}:
        raise ValueError(f"Type d'identifiant inconnu : {kind!r}")
    if not isinstance(name, str) or not name:
        raise ValueError(f"Nom de {kind} vide ou invalide : {name!r}")
    if len(name) > _MAX_IDENTIFIER_LEN:
        raise ValueError(
            f"Nom de {kind} '{name}' trop long ({len(name)} caractères, maximum {_MAX_IDENTIFIER_LEN})"
        )
    if not _IDENTIFIER_RE.match(name):
        raise ValueError(
            f"Nom de {kind} '{name}' invalide : doit respecter ^[a-z][a-z0-9_]*$"
        )
    if name in _ALL_RESERVED:
        raise ValueError(f"Nom de {kind} '{name}' réservé (Python/SQL/API)")
    if kind == "field" and name in _FIELD_SYSTEM_RESERVED:
        raise ValueError(
            f"Nom de champ '{name}' interdit (réservé aux colonnes système id/created_at/updated_at)"
        )
    if kind == "class":
        return "".join(part.capitalize() for part in name.split("_") if part)
    return name


class GeneratorEngine:
    """Moteur de génération du code backend et frontend"""

    TYPE_MAP = {
        "text": ("String", "str"),
        "number": ("Float", "float"),
        "date": ("Date", "date"),
        "datetime": ("DateTime", "datetime"),
        "email": ("String", "str"),
        "url": ("String", "str"),
        "boolean": ("Boolean", "bool"),
        "json": ("JSON", "Any"),
    }

    def __init__(self, db: AsyncSession, project_id: UUID):
        self.db = db
        self.project_id = project_id
        self.schema_repo = SchemaRepository(db)
        self.table_repo = TableSchemaRepository(db)
        self.field_repo = FieldRepository(db)
        self.rel_repo = RelationRepository(db)
        self.wf_repo = WorkflowRepository(db)
        self.warnings: list[str] = []

    async def _validate_schema_names(self, tables: list) -> dict[UUID, list]:
        """Valide tous les noms de tables/champs avant d'écrire quoi que ce soit."""
        errors: list[str] = []
        fields_by_table: dict[UUID, list] = {}
        seen_tables: dict[str, str] = {}

        for table in tables:
            raw_tname = table.name if isinstance(table.name, str) else str(table.name)
            norm_tname = raw_tname.strip().lower()
            if norm_tname in seen_tables:
                errors.append(
                    f"Collision de nom de table après normalisation : '{raw_tname}' et '{seen_tables[norm_tname]}'"
                )
            else:
                seen_tables[norm_tname] = raw_tname

            try:
                safe_identifier(raw_tname, "table")
            except ValueError as exc:
                errors.append(f"Table '{raw_tname}': {exc}")

            fields = await self.field_repo.get_all_by_table(table.tracking_id)
            fields_by_table[table.tracking_id] = fields
            if not fields:
                errors.append(f"Table '{raw_tname}': aucun champ défini")
                continue

            seen_fields: dict[str, str] = {}
            for field in fields:
                raw_fname = field.name if isinstance(field.name, str) else str(field.name)
                norm_fname = raw_fname.strip().lower()
                if norm_fname in seen_fields:
                    errors.append(
                        f"Table '{raw_tname}': collision de nom de champ entre '{raw_fname}' et '{seen_fields[norm_fname]}'"
                    )
                else:
                    seen_fields[norm_fname] = raw_fname

                try:
                    safe_identifier(raw_fname, "field")
                except ValueError as exc:
                    errors.append(f"Table '{raw_tname}', champ '{raw_fname}': {exc}")

        if errors:
            raise ExportInvalidNamesError(errors)

        return fields_by_table

    @staticmethod
    def _build_fk_map(tables: list, relations: list) -> dict[tuple[str, str], tuple[str, str]]:
        """Construit {(table_enfant, col_fk): (table_parent, col_parent)} depuis les relations."""
        table_by_id = {t.tracking_id: safe_identifier(t.name, "table") for t in tables}
        fk_map: dict[tuple[str, str], tuple[str, str]] = {}
        for rel in relations:
            src_tbl = table_by_id.get(rel.source_table_id)
            tgt_tbl = table_by_id.get(rel.target_table_id)
            if not src_tbl or not tgt_tbl:
                continue
            rel_type = rel.type.value if hasattr(rel.type, "value") else str(rel.type)
            src_key = (rel.source_key or "id").strip()
            tgt_key = (rel.target_key or "id").strip()
            if rel_type == "many_to_one":
                fk_col = safe_identifier(src_key, "field")
                parent_col = "id" if tgt_key == "id" else safe_identifier(tgt_key, "field")
                fk_map[(src_tbl, fk_col)] = (tgt_tbl, parent_col)
            elif rel_type == "one_to_many":
                fk_col = safe_identifier(tgt_key, "field")
                parent_col = "id" if src_key == "id" else safe_identifier(src_key, "field")
                fk_map[(tgt_tbl, fk_col)] = (src_tbl, parent_col)
        return fk_map

    @staticmethod
    def _neutralize_markdown(raw: str) -> str:
        """Neutralise tout HTML ou syntaxe Markdown active dans le nom de projet."""
        cleaned = re.sub(r"<[^>]*>", "", raw or "")
        cleaned = re.sub(r"[#*_`\[\]<>\\]+", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or "Application"

    async def generate(self, generation_id: UUID | None = None) -> str:
        """Génère le backend + frontend + packaging racine dans /data/exports et retourne le chemin du ZIP."""
        self.warnings = []

        # Récupère et valide le schéma + limites AVANT toute écriture
        schemas = await self.schema_repo.get_by_project_id(self.project_id)
        if not schemas:
            raise Exception("Aucun schéma trouvé")

        schema = schemas[0] if isinstance(schemas, list) else schemas
        tables = await self.table_repo.get_all_by_schema(schema.tracking_id)
        if len(tables) > MAX_EXPORT_TABLES:
            raise ExportTooLargeError(
                f"Trop de tables ({len(tables)} > limite {MAX_EXPORT_TABLES})."
            )

        fields_by_table = await self._validate_schema_names(tables)
        for tbl in tables:
            fcount = len(fields_by_table.get(tbl.tracking_id, []))
            if fcount > MAX_EXPORT_FIELDS_PER_TABLE:
                raise ExportTooLargeError(
                    f"La table '{tbl.name}' contient trop de champs ({fcount} > limite {MAX_EXPORT_FIELDS_PER_TABLE})."
                )

        relations = await self.rel_repo.get_all_by_schema(schema.tracking_id)
        fk_map = self._build_fk_map(tables, relations)

        interface_repo = InterfaceRepository(self.db)
        page_repo = PageRepository(self.db)
        comp_repo = ComposantRepository(self.db)
        section_repo = SectionRepository(self.db)
        interface = await interface_repo.get_by_project_id(self.project_id)
        pages = await page_repo.get_by_interface_id(interface.tracking_id) if interface else []
        if len(pages) > MAX_EXPORT_PAGES:
            raise ExportTooLargeError(
                f"Trop de pages ({len(pages)} > limite {MAX_EXPORT_PAGES})."
            )
        for pg in pages:
            secs = await section_repo.get_by_page_id(pg.tracking_id)
            if len(secs) > MAX_EXPORT_SECTIONS_PER_PAGE:
                raise ExportTooLargeError(
                    f"La page '{pg.nom}' contient trop de sections ({len(secs)} > limite {MAX_EXPORT_SECTIONS_PER_PAGE})."
                )

        workflows = await self.wf_repo.get_active_by_project(self.project_id)
        workflows_count = len(workflows)

        exports_root = get_exports_dir()
        staging_dir = exports_root / ".staging" / str(uuid4())
        staging_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = str(staging_dir)

        try:
            # Génère la structure backend
            backend_dir = f"{temp_dir}/backend"
            self._create_backend_structure(backend_dir)
            await self._generate_core(backend_dir)
            await self._generate_database(backend_dir)
            await self._generate_auth(backend_dir)
            await self._generate_models(backend_dir, tables, fields_by_table, fk_map)
            await self._generate_schemas(backend_dir, tables, fields_by_table, fk_map)
            await self._generate_routes(backend_dir, tables)
            await self._generate_main(backend_dir, tables)
            self._generate_env(backend_dir)
            self._generate_dockerfile(backend_dir)
            self._generate_dockerignore(backend_dir)
            self._generate_requirements(backend_dir)

            # Génère le frontend
            has_frontend = False
            if pages:
                await self._generate_frontend(temp_dir, pages, comp_repo, section_repo, tables, fields_by_table, fk_map)
                has_frontend = True

            # Workflows non exportés en V1 -> warning dédié
            if workflows_count > 0:
                self.warnings.append(f"workflows: {workflows_count} défini(s), non exporté(s)")

            # Génère les fichiers racine (docker-compose.yml, .env.example, .gitignore, README.md, frontend Dockerfile)
            await self._generate_packaging(temp_dir, has_frontend=has_frontend, workflows_count=workflows_count)

            # Compresse dans le volume persistant /data/exports/{project_id}/{generation_id}.zip
            proj_export_dir = exports_root / str(self.project_id)
            proj_export_dir.mkdir(parents=True, exist_ok=True)
            archive_stem = str(generation_id) if generation_id else str(uuid4())
            zip_target = proj_export_dir / f"{archive_stem}.zip"
            zip_path = await self._create_zip(temp_dir, str(zip_target))

            if os.path.getsize(zip_path) > MAX_EXPORT_ZIP_BYTES:
                try:
                    os.unlink(zip_path)
                except OSError:
                    pass
                raise ExportTooLargeError(
                    f"Archive ZIP trop volumineuse (> {MAX_EXPORT_ZIP_BYTES // (1024 * 1024)} Mo)."
                )

            prune_project_exports(self.project_id, keep=20)
            return zip_path

        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _create_backend_structure(self, base: str):
        """Crée la structure de dossiers pour le backend"""
        for folder in ["core", "auth", "models", "schemas", "routes", "workflows"]:
            os.makedirs(f"{base}/{folder}", exist_ok=True)
            self._write_file(f"{base}/{folder}/__init__.py", "")

    def _write_file(self, path: str, content: str):
        """Écrit du contenu UTF-8 (LF) dans un fichier"""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)

    # ─────────────────────────────────────────────────
    # BACKEND GENERATION
    # ─────────────────────────────────────────────────

    async def _generate_core(self, base: str):
        config = '''from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str
    SECRET_KEY: str
    ACCESS_TOKEN_MINUTES: int = 60
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("DATABASE_URL est obligatoire et ne peut pas être vide.")
        return value.strip()

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, value: str) -> str:
        if not value or len(value.strip()) < 32:
            raise ValueError("SECRET_KEY est obligatoire et doit contenir au moins 32 caractères.")
        return value.strip()

    @field_validator("ACCESS_TOKEN_MINUTES")
    @classmethod
    def validate_token_minutes(cls, value: int) -> int:
        if value < 1:
            raise ValueError("ACCESS_TOKEN_MINUTES doit être >= 1.")
        return value

    def get_cors_origins(self) -> list[str]:
        origins = [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]
        if any(o == "*" for o in origins):
            raise ValueError("CORS_ORIGINS ne peut pas contenir de wildcard avec allow_credentials=True.")
        return origins


settings = Settings()
'''
        self._write_file(f"{base}/core/config.py", config)

        security = '''from datetime import datetime, timedelta, timezone
from uuid import UUID
import bcrypt
import jwt
from jwt import InvalidTokenError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from core.config import settings
from database import get_db
from auth.models import User

_ALGORITHM = "HS256"
_http_bearer = HTTPBearer(auto_error=False)
_DUMMY_PASSWORD_HASH = bcrypt.hashpw(
    b"dummy-password-for-timing-equalization",
    bcrypt.gensalt(),
).decode("ascii")


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    if len(raw) > 72:
        raise ValueError("Le mot de passe ne peut pas dépasser 72 octets UTF-8.")
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    raw = password.encode("utf-8")
    if len(raw) > 72:
        bcrypt.checkpw(b"invalid-length-dummy", _DUMMY_PASSWORD_HASH.encode("ascii"))
        return False
    try:
        return bcrypt.checkpw(raw, hashed.encode("ascii"))
    except ValueError:
        return False


def verify_dummy_password(password: str) -> None:
    """Exécute un hachage bcrypt factice pour égaliser le temps en cas d'email inconnu."""
    raw = password.encode("utf-8")[:72]
    bcrypt.checkpw(raw, _DUMMY_PASSWORD_HASH.encode("ascii"))


def create_access_token(user_id: str) -> tuple[str, int]:
    expires_seconds = settings.ACCESS_TOKEN_MINUTES * 60
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_seconds)).timestamp()),
    }
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=_ALGORITHM)
    return token, expires_seconds


def decode_access_token(token: str) -> UUID:
    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton invalide")

    if header.get("alg") != _ALGORITHM:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Algorithme JWT non autorisé")

    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        sub = payload.get("sub")
        if not sub:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton invalide")
        return UUID(str(sub))
    except (InvalidTokenError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton invalide ou expiré")


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or (credentials.scheme or "").lower() != "bearer" or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentification requise")

    user_id = decode_access_token(credentials.credentials)
    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Utilisateur introuvable ou inactif")
    return user
'''
        self._write_file(f"{base}/core/security.py", security)

        errors_py = '''from uuid import UUID
from fastapi import HTTPException, status


class HasChildrenError(Exception):
    """Levée lors de la tentative de suppression d'un parent ayant des enfants liés."""

    def __init__(self, detail: str = "Impossible de supprimer : des enregistrements liés existent"):
        self.detail = detail
        super().__init__(detail)


def parse_uuid_or_404(raw_id: str) -> UUID:
    try:
        return UUID(raw_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ressource introuvable")
'''
        self._write_file(f"{base}/core/errors.py", errors_py)

    async def _generate_database(self, base: str):
        database = '''import logging
import time
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import declarative_base, sessionmaker

from core.config import settings

logger = logging.getLogger(__name__)

engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def init_db(max_wait_seconds: int = 30) -> None:
    deadline = time.monotonic() + max_wait_seconds
    attempt = 0
    while True:
        attempt += 1
        try:
            Base.metadata.create_all(bind=engine)
            return
        except OperationalError as exc:
            if time.monotonic() >= deadline:
                logger.error("Impossible de joindre la base après %ss (%s)", max_wait_seconds, type(exc).__name__)
                raise
            logger.warning("Base indisponible (tentative %s), nouvelle tentative dans 1s...", attempt)
            time.sleep(1.0)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
'''
        self._write_file(f"{base}/database.py", database)

    async def _generate_auth(self, base: str):
        models = '''from datetime import datetime
import uuid
from sqlalchemy import Boolean, Column, DateTime, String
from sqlalchemy.dialects.postgresql import UUID

from database import Base


class User(Base):
    __tablename__ = "app_auth_users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
'''
        self._write_file(f"{base}/auth/models.py", models)

        schemas = '''from uuid import UUID
from pydantic import BaseModel, ConfigDict, EmailStr, field_validator


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value) < 8:
            raise ValueError("Le mot de passe doit contenir au moins 8 caractères.")
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Le mot de passe ne doit pas dépasser 72 octets UTF-8.")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def validate_non_empty(cls, value: str) -> str:
        if not value:
            raise ValueError("Le mot de passe est obligatoire.")
        return value


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
'''
        self._write_file(f"{base}/auth/schemas.py", schemas)

        service = '''from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from auth.models import User
from auth.schemas import LoginRequest, RegisterRequest
from core.security import (
    create_access_token,
    hash_password,
    verify_dummy_password,
    verify_password,
)


class AuthService:
    def __init__(self, db: Session):
        self.db = db

    def register(self, data: RegisterRequest) -> User:
        normalized_email = str(data.email).strip().lower()
        exists = (
            self.db.query(User)
            .filter(func.lower(User.email) == normalized_email)
            .first()
        )
        if exists is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cet email est déjà utilisé",
            )

        user = User(
            email=normalized_email,
            password_hash=hash_password(data.password),
        )
        self.db.add(user)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cet email est déjà utilisé",
            )
        self.db.refresh(user)
        return user

    def login(self, data: LoginRequest) -> dict:
        normalized_email = str(data.email).strip().lower()
        user = (
            self.db.query(User)
            .filter(func.lower(User.email) == normalized_email, User.is_active.is_(True))
            .first()
        )
        if user is None:
            verify_dummy_password(data.password)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Identifiants invalides",
            )

        if not verify_password(data.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Identifiants invalides",
            )

        token, expires_in = create_access_token(str(user.id))
        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_in": expires_in,
        }
'''
        self._write_file(f"{base}/auth/service.py", service)

        router = '''"""Routes d'authentification de l'application exportée.

Note d'architecture : tous les utilisateurs authentifiés de l'application
partagent les mêmes données (modèle mono-organisation).
"""
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from auth.models import User
from auth.schemas import LoginRequest, RegisterRequest, TokenResponse, UserResponse
from auth.service import AuthService
from core.security import get_current_user
from database import get_db

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    return AuthService(db).register(data)


@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest, db: Session = Depends(get_db)):
    return AuthService(db).login(data)


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return current_user
'''
        self._write_file(f"{base}/auth/router.py", router)

    async def _generate_models(self, base: str, tables, fields_by_table: dict, fk_map: dict):
        for table in tables:
            tname = safe_identifier(table.name, "table")
            class_name = safe_identifier(table.name, "class")
            file_stem = safe_identifier(table.name, "file")
            fields = fields_by_table[table.tracking_id]

            lines = [
                "from datetime import datetime",
                "import uuid",
                "from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, JSON, String",
                "from sqlalchemy.dialects.postgresql import UUID",
                "from database import Base",
                "",
                "",
                f"class {class_name}(Base):",
                f'    __tablename__ = "{tname}"',
                "",
                "    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)",
                "    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)",
                "    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)",
            ]

            for field in fields:
                fname = safe_identifier(field.name, "field")
                nullable = "False" if field.required else "True"
                unique_arg = ", unique=True" if getattr(field, "unique", False) else ""
                fk_target = fk_map.get((tname, fname))
                if fk_target is not None:
                    parent_tbl, parent_col = fk_target
                    lines.append(
                        f'    {fname} = Column(UUID(as_uuid=True), ForeignKey("{parent_tbl}.{parent_col}", ondelete="RESTRICT"), nullable={nullable}{unique_arg})'
                    )
                else:
                    ftype = field.type.value if hasattr(field.type, "value") else str(field.type)
                    sql_type = self.TYPE_MAP.get(ftype, ("String", "str"))[0]
                    lines.append(f"    {fname} = Column({sql_type}, nullable={nullable}{unique_arg})")

            self._write_file(f"{base}/models/{file_stem}.py", "\n".join(lines) + "\n")

    async def _generate_schemas(self, base: str, tables, fields_by_table: dict, fk_map: dict):
        for table in tables:
            tname = safe_identifier(table.name, "table")
            class_name = safe_identifier(table.name, "class")
            file_stem = safe_identifier(table.name, "file")
            fields = fields_by_table[table.tracking_id]

            lines = [
                "from datetime import date, datetime",
                "from typing import Any, Optional",
                "from uuid import UUID",
                "from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator",
                "",
                "",
                f"class {class_name}Create(BaseModel):",
                '    model_config = ConfigDict(extra="forbid")',
                "",
            ]

            number_fields: list[str] = []
            required_fields: list[str] = []

            for field in fields:
                fname = safe_identifier(field.name, "field")
                ftype = field.type.value if hasattr(field.type, "value") else str(field.type)
                is_fk = (tname, fname) in fk_map
                if field.required:
                    required_fields.append(fname)
                if not is_fk and ftype == "number":
                    number_fields.append(fname)

                if is_fk:
                    ann = "UUID" if field.required else "Optional[UUID] = None"
                elif ftype in ("text", "url"):
                    ann = "str = Field(..., max_length=10000)" if field.required else "Optional[str] = Field(default=None, max_length=10000)"
                elif ftype == "email":
                    ann = "EmailStr" if field.required else "Optional[EmailStr] = None"
                elif ftype == "number":
                    ann = "float = Field(..., allow_inf_nan=False)" if field.required else "Optional[float] = Field(default=None, allow_inf_nan=False)"
                elif ftype == "boolean":
                    ann = "bool" if field.required else "Optional[bool] = None"
                elif ftype == "date":
                    ann = "date" if field.required else "Optional[date] = None"
                elif ftype == "datetime":
                    ann = "datetime" if field.required else "Optional[datetime] = None"
                elif ftype == "json":
                    ann = "Any" if field.required else "Optional[Any] = None"
                else:
                    ann = "str = Field(..., max_length=10000)" if field.required else "Optional[str] = Field(default=None, max_length=10000)"
                lines.append(f"    {fname}: {ann}")

            if number_fields:
                args_str = ", ".join(f'"{nf}"' for nf in number_fields)
                lines += [
                    "",
                    f'    @field_validator({args_str}, mode="before")',
                    "    @classmethod",
                    "    def reject_bool_for_number(cls, value):",
                    "        if isinstance(value, bool):",
                    '            raise ValueError("Un nombre fini est attendu")',
                    "        return value",
                ]

            lines += [
                "",
                "",
                f"class {class_name}Update(BaseModel):",
                '    model_config = ConfigDict(extra="forbid")',
                "",
            ]
            for field in fields:
                fname = safe_identifier(field.name, "field")
                ftype = field.type.value if hasattr(field.type, "value") else str(field.type)
                is_fk = (tname, fname) in fk_map
                if is_fk:
                    ann = "Optional[UUID] = None"
                elif ftype in ("text", "url"):
                    ann = "Optional[str] = Field(default=None, max_length=10000)"
                elif ftype == "email":
                    ann = "Optional[EmailStr] = None"
                elif ftype == "number":
                    ann = "Optional[float] = Field(default=None, allow_inf_nan=False)"
                elif ftype == "boolean":
                    ann = "Optional[bool] = None"
                elif ftype == "date":
                    ann = "Optional[date] = None"
                elif ftype == "datetime":
                    ann = "Optional[datetime] = None"
                elif ftype == "json":
                    ann = "Optional[Any] = None"
                else:
                    ann = "Optional[str] = Field(default=None, max_length=10000)"
                lines.append(f"    {fname}: {ann}")

            if number_fields:
                args_str = ", ".join(f'"{nf}"' for nf in number_fields)
                lines += [
                    "",
                    f'    @field_validator({args_str}, mode="before")',
                    "    @classmethod",
                    "    def reject_bool_for_number(cls, value):",
                    "        if isinstance(value, bool):",
                    '            raise ValueError("Un nombre fini est attendu")',
                    "        return value",
                ]

            if required_fields:
                req_tuple = ", ".join(f'"{rf}"' for rf in required_fields)
                lines += [
                    "",
                    '    @model_validator(mode="after")',
                    "    def reject_null_on_required(self):",
                    f"        for fname in ({req_tuple},):",
                    "            if fname in self.model_fields_set and getattr(self, fname) is None:",
                    '                raise ValueError(f"Le champ obligatoire {fname} ne peut pas être null")',
                    "        return self",
                ]

            lines += [
                "",
                "",
                f"class {class_name}Response(BaseModel):",
                "    model_config = ConfigDict(from_attributes=True)",
                "",
                "    id: UUID",
                "    created_at: datetime",
                "    updated_at: datetime",
            ]
            for field in fields:
                fname = safe_identifier(field.name, "field")
                ftype = field.type.value if hasattr(field.type, "value") else str(field.type)
                is_fk = (tname, fname) in fk_map
                if is_fk:
                    py_type = "UUID"
                else:
                    py_type = self.TYPE_MAP.get(ftype, ("String", "str"))[1]
                lines.append(f"    {fname}: Optional[{py_type}] = None")

            lines += [
                "",
                "",
                f"class {class_name}ListResponse(BaseModel):",
                f"    items: list[{class_name}Response]",
                "    total: int",
            ]

            self._write_file(f"{base}/schemas/{file_stem}.py", "\n".join(lines) + "\n")

    async def _generate_routes(self, base: str, tables):
        for table in tables:
            tname = safe_identifier(table.name, "table")
            class_name = safe_identifier(table.name, "class")
            file_stem = safe_identifier(table.name, "file")

            content = f'''"""Routes CRUD pour {tname}.

Note d'architecture : tous les utilisateurs authentifiés de l'application
partagent les mêmes données (une seule organisation).
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from auth.models import User
from core.errors import HasChildrenError, parse_uuid_or_404
from core.security import get_current_user
from database import get_db
from models.{file_stem} import {class_name}
from schemas.{file_stem} import (
    {class_name}Create,
    {class_name}ListResponse,
    {class_name}Response,
    {class_name}Update,
)

router = APIRouter(prefix="/{tname}", tags=["{class_name}"])


@router.post("", response_model={class_name}Response, status_code=status.HTTP_201_CREATED)
def create_item(
    data: {class_name}Create,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = {class_name}(**data.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("", response_model={class_name}ListResponse)
def list_items(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    total = db.query({class_name}).count()
    items = (
        db.query({class_name})
        .order_by({class_name}.created_at.asc(), {class_name}.id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {{"items": items, "total": total}}


@router.get("/{{item_id}}", response_model={class_name}Response)
def get_item(
    item_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    uid = parse_uuid_or_404(item_id)
    item = db.query({class_name}).filter({class_name}.id == uid).first()
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ressource introuvable")
    return item


@router.put("/{{item_id}}", response_model={class_name}Response)
def update_item(
    item_id: str,
    data: {class_name}Update,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    uid = parse_uuid_or_404(item_id)
    item = db.query({class_name}).filter({class_name}.id == uid).first()
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ressource introuvable")

    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(item, key, value)

    db.commit()
    db.refresh(item)
    return item


@router.delete("/{{item_id}}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(
    item_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    uid = parse_uuid_or_404(item_id)
    item = db.query({class_name}).filter({class_name}.id == uid).first()
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ressource introuvable")

    try:
        db.delete(item)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        pgcode = getattr(getattr(exc, "orig", None), "pgcode", None)
        if pgcode == "23503":
            raise HasChildrenError()
        raise
    return Response(status_code=status.HTTP_204_NO_CONTENT)
'''
            self._write_file(f"{base}/routes/{file_stem}.py", content)

    async def _generate_main(self, base: str, tables):
        safe_files = [safe_identifier(table.name, "file") for table in tables]
        routes_import = "\n".join([f"from routes.{fname} import router as {fname}_router" for fname in safe_files])
        routes_include = "\n".join([f'app.include_router({fname}_router, prefix="/api")' for fname in safe_files])

        main = f'''from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError, SQLAlchemyError

from auth.router import router as auth_router
from core.config import settings
from core.errors import HasChildrenError
from database import init_db
{routes_import}

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db(max_wait_seconds=30)
    yield


app = FastAPI(title="Application Générée", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(HasChildrenError)
async def has_children_handler(_request: Request, exc: HasChildrenError):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={{"detail": exc.detail, "code": "HAS_CHILDREN"}},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    safe_errors = [
        {{"loc": list(err.get("loc", [])), "msg": str(err.get("msg", "")), "type": str(err.get("type", ""))}}
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={{"detail": safe_errors}},
    )


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_request: Request, exc: IntegrityError):
    pgcode = getattr(getattr(exc, "orig", None), "pgcode", None)
    if pgcode == "23505":
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={{"detail": "Conflit de contrainte d\'unicité"}},
        )
    if pgcode == "23503":
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={{"detail": "Référence étrangère inexistante"}},
        )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={{"detail": "Contrainte d\'intégrité non respectée"}},
    )


@app.exception_handler(DataError)
async def data_error_handler(_request: Request, _exc: DataError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={{"detail": "Données invalides"}},
    )


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_error_handler(_request: Request, exc: SQLAlchemyError):
    logger.warning("Erreur SQLAlchemy traitée: %s", type(exc).__name__)
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={{"detail": "Erreur de données"}},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception):
    logger.exception("Erreur interne non gérée: %s", type(exc).__name__)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={{"detail": "Erreur interne"}},
    )


app.include_router(auth_router, prefix="/api")
{routes_include}


@app.get("/health")
def health():
    return {{"status": "ok"}}
'''
        self._write_file(f"{base}/main.py", main)

    def _generate_env(self, base: str):
        env = '''# Variables obligatoires (aucune valeur par défaut en production)
DATABASE_URL=
SECRET_KEY=
ACCESS_TOKEN_MINUTES=60
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
'''
        self._write_file(f"{base}/.env.example", env)

    def _generate_dockerfile(self, base: str):
        dockerfile = '''FROM python:3.12-slim
WORKDIR /app
RUN adduser --disabled-password --gecos "" appuser
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN chown -R appuser:appuser /app
USER appuser
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
'''
        self._write_file(f"{base}/Dockerfile", dockerfile)

    def _generate_dockerignore(self, base: str):
        dockerignore = '''__pycache__
**/__pycache__
*.pyc
.venv
.env
.git
'''
        self._write_file(f"{base}/.dockerignore", dockerignore)

    def _generate_requirements(self, base: str):
        requirements = '''fastapi==0.162.5
uvicorn==0.54.0
sqlalchemy==2.0.57
psycopg2-binary==2.9.13
pydantic==2.14.3
pydantic-settings==2.16.2
email-validator==2.3.0
PyJWT==2.15.1
bcrypt==5.0.0
'''
        self._write_file(f"{base}/requirements.txt", requirements)


    # ─────────────────────────────────────────────────
    # FRONTEND GENERATION
    # ─────────────────────────────────────────────────

    @staticmethod
    def _sanitize_npm_name(slug: str) -> str:
        cleaned = re.sub(r"[^a-z0-9._-]+", "-", (slug or "").strip().lower())
        cleaned = cleaned.strip(".-_")
        cleaned = re.sub(r"-{2,}", "-", cleaned)[:100]
        if not cleaned or not re.match(r"^[a-z0-9]", cleaned):
            return "generated-web-app"
        return cleaned

    @staticmethod
    def _sanitize_component_name(page_name: str, index: int, used: set[str]) -> str:
        normalized = unicodedata.normalize("NFKD", page_name or "").encode("ascii", "ignore").decode("ascii")
        tokens = re.findall(r"[A-Za-z0-9]+", normalized)
        candidate = "".join(tok[0].upper() + tok[1:] for tok in tokens if tok)
        if not candidate or not candidate[0].isalpha():
            candidate = f"Page{index + 1}"
        base_name = candidate
        suffix = 2
        while candidate in used:
            candidate = f"{base_name}{suffix}"
            suffix += 1
        used.add(candidate)
        return candidate

    async def _generate_frontend(
        self,
        base: str,
        pages: list,
        comp_repo,
        section_repo,
        tables: list,
        fields_by_table: dict | None = None,
        fk_map: dict | None = None,
    ):
        front_dir = Path(base) / "frontend"
        shutil.copytree(
            WEB_RUNTIME_DIR,
            front_dir,
            ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", "*.pyc"),
        )

        # Supprimer les pages d'exemple du runtime
        pages_dir = front_dir / "src" / "pages"
        if pages_dir.exists():
            for existing in pages_dir.iterdir():
                if existing.is_file() and existing.suffix in {".jsx", ".js"}:
                    existing.unlink()
        else:
            pages_dir.mkdir(parents=True, exist_ok=True)

        # Écrire public/config.json (modifiable sans rebuild)
        public_dir = front_dir / "public"
        public_dir.mkdir(parents=True, exist_ok=True)
        (public_dir / "config.json").write_text(
            json.dumps({"apiUrl": "http://localhost:8000"}, indent=2) + "\n",
            encoding="utf-8",
        )

        # Charger les métadonnées du projet
        project = await ProjectRepository(self.db).get_by_tracking_id(self.project_id)
        project_name = project.name if project and getattr(project, "name", None) else "Application Web"
        project_slug = project.slug if project and getattr(project, "slug", None) else ""
        project_theme = {}
        if project and isinstance(getattr(project, "theme", None), dict):
            project_theme = project.theme

        # Mettre à jour package.json (nom de paquet npm sanitisé)
        pkg_path = front_dir / "package.json"
        pkg_data = json.loads(pkg_path.read_text(encoding="utf-8"))
        pkg_data["name"] = self._sanitize_npm_name(project_slug)
        pkg_path.write_text(json.dumps(pkg_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        # Construire l'index des tables et de leurs champs réels depuis le schéma
        fk_map = fk_map or {}
        schema_by_table: dict[str, list[dict]] = {}
        for table in tables:
            tname = safe_identifier(table.name, "table")
            raw_fields = (
                fields_by_table[table.tracking_id]
                if fields_by_table and table.tracking_id in fields_by_table
                else await self.field_repo.get_all_by_table(table.tracking_id)
            )
            serialized_fields: list[dict] = []
            for fld in raw_fields:
                fname = safe_identifier(fld.name, "field")
                ftype = fld.type.value if hasattr(fld.type, "value") else str(fld.type)
                is_fk = (tname, fname) in fk_map
                serialized_fields.append(
                    {
                        "name": fname,
                        "label": fld.display_name or fname.replace("_", " ").title(),
                        "type": "uuid" if is_fk else ftype,
                        "required": bool(fld.required),
                    }
                )
            schema_by_table[tname] = serialized_fields

        sorted_pages = sorted(pages, key=lambda item: getattr(item, "ordre", 0) or 0)
        site_pages: list[dict] = []
        page_entries: list[tuple[int, str]] = []
        used_names: set[str] = set()
        unsupported_seen: list[str] = []
        extra_warnings: list[str] = []
        reserved_paths = {"/login", "/register", "/logout"}

        for idx, page in enumerate(sorted_pages):
            raw_sections = await section_repo.get_by_page_id(page.tracking_id)
            sorted_sections = sorted(raw_sections, key=lambda sec: getattr(sec, "ordre", 0) or 0)
            serialized_sections: list[dict] = []

            for section in sorted_sections:
                sec_type = section.type.value if hasattr(section.type, "value") else str(section.type)
                if sec_type not in SUPPORTED_WEB_SECTIONS and sec_type not in unsupported_seen:
                    unsupported_seen.append(sec_type)

                sec_config = dict(section.config) if isinstance(section.config, dict) else {}
                sec_label = section.title or sec_config.get("title") or sec_type

                # Résolution de la table connectée
                raw_table = section.connecte_a or sec_config.get("table")
                connected_obj = None
                if isinstance(raw_table, str) and raw_table.strip():
                    t_key = raw_table.strip()
                    if t_key in schema_by_table:
                        connected_obj = {
                            "table": t_key,
                            "fields": schema_by_table[t_key],
                        }
                    else:
                        connected_obj = {
                            "table": t_key,
                            "missing": True,
                            "fields": [],
                        }
                        extra_warnings.append(f"section '{sec_label}' : table '{t_key}' introuvable")

                # 1.3 data-table : nouveau format columns [{"field", "label"}] vs ancien format [str]
                if sec_type == "data-table":
                    raw_cols = sec_config.get("columns")
                    if isinstance(raw_cols, list) and len(raw_cols) > 0:
                        if all(isinstance(c, str) for c in raw_cols):
                            sec_config["columns"] = []
                            sec_config["legacy_columns_ignored"] = True
                            extra_warnings.append(
                                f"section '{sec_label}' : format de colonnes obsolète (liste de chaînes), colonnes du schéma utilisées"
                            )
                        else:
                            valid_names = {f["name"] for f in (connected_obj["fields"] if connected_obj else [])}
                            normalized_cols = []
                            for c in raw_cols:
                                if isinstance(c, dict) and isinstance(c.get("field"), str):
                                    cf = c["field"].strip()
                                    if not valid_names or cf in valid_names:
                                        normalized_cols.append(
                                            {"field": cf, "label": str(c.get("label") or cf)}
                                        )
                                    else:
                                        extra_warnings.append(
                                            f"section '{sec_label}' : colonne '{cf}' introuvable dans la table (ignorée)"
                                        )
                            sec_config["columns"] = normalized_cols

                # 1.4 form : validation de form.fields contre les champs réels de la table
                if sec_type == "form" and connected_obj and not connected_obj.get("missing"):
                    table_fields = connected_obj["fields"]
                    field_by_name = {f["name"]: f for f in table_fields}
                    raw_fields = sec_config.get("fields")
                    valid_form_fields: list[dict] = []
                    if isinstance(raw_fields, list):
                        for fitem in raw_fields:
                            if isinstance(fitem, dict) and isinstance(fitem.get("name"), str):
                                fn = fitem["name"].strip()
                                if fn in field_by_name:
                                    schema_f = field_by_name[fn]
                                    valid_form_fields.append(
                                        {
                                            "name": fn,
                                            "label": str(fitem.get("label") or schema_f["label"]),
                                            "type": schema_f["type"],
                                            "required": bool(schema_f["required"]),
                                            "placeholder": str(fitem.get("placeholder") or ""),
                                        }
                                    )
                                else:
                                    extra_warnings.append(
                                        f"section '{sec_label}' : champ de formulaire '{fn}' inconnu dans la table '{connected_obj['table']}' (omis)"
                                    )
                    if not valid_form_fields:
                        ordered = sorted(table_fields, key=lambda x: (not x["required"], x["name"]))
                        valid_form_fields = [
                            {
                                "name": f["name"],
                                "label": f["label"],
                                "type": f["type"],
                                "required": bool(f["required"]),
                                "placeholder": "",
                            }
                            for f in ordered
                        ]
                    sec_config["fields"] = valid_form_fields

                # Partie 4 stats-row : validation des métriques
                if sec_type == "stats-row" and isinstance(sec_config.get("stats"), list):
                    valid_stats = []
                    for st in sec_config["stats"]:
                        if not isinstance(st, dict):
                            valid_stats.append(st)
                            continue
                        metric = st.get("metric")
                        if metric is not None and metric != "count":
                            extra_warnings.append(
                                f"section '{sec_label}' : métrique '{metric}' inconnue (ignorée)"
                            )
                            continue
                        if metric == "count":
                            st_table = st.get("table")
                            if not isinstance(st_table, str) or st_table not in schema_by_table:
                                extra_warnings.append(
                                    f"section '{sec_label}' : table '{st_table}' introuvable"
                                )
                                continue
                        valid_stats.append(st)
                    sec_config["stats"] = valid_stats

                serialized_sections.append(
                    {
                        "type": sec_type,
                        "title": section.title,
                        "config": sec_config,
                        "styles": section.styles if isinstance(getattr(section, "styles", None), dict) else {},
                        "connected_to": connected_obj,
                    }
                )

            page_path = (page.chemin or "").strip() or ("/" if idx == 0 else f"/page-{idx + 1}")
            if page_path.lower() in reserved_paths:
                prefixed = f"/app{page_path.lower()}"
                extra_warnings.append(
                    f"page '{page.nom or page_path}' : chemin réservé '{page_path}' préfixé en '{prefixed}'"
                )
                page_path = prefixed

            site_pages.append(
                {
                    "name": page.nom or f"Page {idx + 1}",
                    "path": page_path,
                    "is_home": bool(getattr(page, "est_accueil", False)),
                    "sections": serialized_sections,
                }
            )

            comp_name = self._sanitize_component_name(page.nom or "", idx, used_names)
            stub_code = (
                "import React from 'react';\n"
                "import PageRenderer from '../runtime/PageRenderer';\n"
                "import siteConfig from '../site.config.json';\n\n"
                f"export default function {comp_name}() {{\n"
                f"  return <PageRenderer page={{siteConfig.pages[{idx}]}} />;\n"
                "}\n"
            )
            (pages_dir / f"{comp_name}.jsx").write_text(stub_code, encoding="utf-8")
            page_entries.append((idx, comp_name))

        # Écrire src/pages/index.js sans aucune chaîne utilisateur dans le JS
        index_lines = ["import siteConfig from '../site.config.json';"]
        for _, comp_name in page_entries:
            index_lines.append(f"import {comp_name} from './{comp_name}';")
        index_lines.append("")
        index_lines.append("export const pages = [")
        for idx, comp_name in page_entries:
            index_lines.append(f"  {{ path: siteConfig.pages[{idx}].path, Component: {comp_name} }},")
        index_lines.append("];")
        (pages_dir / "index.js").write_text("\n".join(index_lines) + "\n", encoding="utf-8")

        # Écrire src/site.config.json via json.dumps
        site_config = {
            "name": project_name,
            "slug": self._sanitize_npm_name(project_slug),
            "theme": project_theme,
            "pages": site_pages,
        }
        (front_dir / "src" / "site.config.json").write_text(
            json.dumps(site_config, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        # Avertissements (sections non supportées + tables/colonnes/champs/chemins/métriques)
        self.warnings = [f"web: section '{sec_type}' non rendue" for sec_type in unsupported_seen] + extra_warnings
        if self.warnings:
            notes_lines = [
                "# Notes d'export web",
                "",
                "Avertissements détectés lors de la génération de l'export web :",
                "",
            ] + [f"- {w}" for w in self.warnings]
            (front_dir / "EXPORT_NOTES.md").write_text("\n".join(notes_lines) + "\n", encoding="utf-8")

    async def _generate_packaging(self, base: str, *, has_frontend: bool, workflows_count: int) -> None:
        """Génère README.md, docker-compose.yml, .env.example, .gitignore et le packaging web Nginx."""
        project = await ProjectRepository(self.db).get_by_tracking_id(self.project_id)
        safe_title = self._neutralize_markdown(
            project.name if project and getattr(project, "name", None) else "Application Générée"
        )

        web_service = ""
        if has_frontend:
            web_service = """
  web:
    build:
      context: ./frontend
    restart: unless-stopped
    depends_on:
      api:
        condition: service_healthy
    environment:
      API_PUBLIC_URL: ${API_PUBLIC_URL:-http://localhost:8100}
    ports:
      - "${WEB_PORT:-8180}:8080"
"""
            front_dockerfile = """FROM node:22.11.0-alpine AS builder
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27.3-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html
COPY docker-entrypoint.sh /docker-entrypoint.sh
USER root
RUN chmod +x /docker-entrypoint.sh && chown -R 101:101 /usr/share/nginx/html
USER 101
EXPOSE 8080
ENTRYPOINT ["/docker-entrypoint.sh"]
"""
            front_entrypoint = """#!/bin/sh
set -eu
API_URL="${API_PUBLIC_URL:-http://localhost:8100}"
ESCAPED_URL="$(printf '%s' "$API_URL" | sed 's/\\/\\\\/g; s/"/\\"/g')"
printf '{\n  "apiUrl": "%s"\n}\n' "$ESCAPED_URL" > /usr/share/nginx/html/config.json
exec nginx -g "daemon off;"
"""
            front_nginx = """server {
    listen 8080;
    server_name _;
    root /usr/share/nginx/html;
    index index.html;

    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;

    location = /config.json {
        add_header Cache-Control "no-store";
        try_files $uri =404;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
"""
            front_dockerignore = """node_modules
dist
.git
.env
"""
            self._write_file(f"{base}/frontend/Dockerfile", front_dockerfile)
            self._write_file(f"{base}/frontend/docker-entrypoint.sh", front_entrypoint)
            self._write_file(f"{base}/frontend/nginx.conf", front_nginx)
            self._write_file(f"{base}/frontend/.dockerignore", front_dockerignore)

        compose_yml = f"""services:
  db:
    image: postgres:15.10-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: ${{POSTGRES_USER:-appuser}}
      POSTGRES_PASSWORD: ${{POSTGRES_PASSWORD:?POSTGRES_PASSWORD doit etre defini dans .env}}
      POSTGRES_DB: ${{POSTGRES_DB:-app_db}}
    volumes:
      - pg_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $${{POSTGRES_USER:-appuser}} -d $${{POSTGRES_DB:-app_db}}"]
      interval: 5s
      timeout: 5s
      retries: 10

  api:
    build:
      context: ./backend
    restart: unless-stopped
    depends_on:
      db:
        condition: service_healthy
    environment:
      DATABASE_URL: postgresql://${{POSTGRES_USER:-appuser}}:${{POSTGRES_PASSWORD:?POSTGRES_PASSWORD doit etre defini dans .env}}@db:5432/${{POSTGRES_DB:-app_db}}
      SECRET_KEY: ${{SECRET_KEY:?SECRET_KEY doit etre defini dans .env (32 caracteres minimum)}}
      ACCESS_TOKEN_MINUTES: ${{ACCESS_TOKEN_MINUTES:-60}}
      CORS_ORIGINS: http://localhost:${{WEB_PORT:-8180}},http://127.0.0.1:${{WEB_PORT:-8180}}
    ports:
      - "${{API_PORT:-8100}}:8000"
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
      interval: 5s
      timeout: 3s
      retries: 12
      start_period: 5s
{web_service}
volumes:
  pg_data:
"""
        self._write_file(f"{base}/docker-compose.yml", compose_yml)

        env_example = """# Copiez ce fichier vers .env puis renseignez les secrets obligatoires.
# Generer un secret aleatoire : openssl rand -hex 32
POSTGRES_USER=appuser
POSTGRES_PASSWORD=
POSTGRES_DB=app_db
SECRET_KEY=
ACCESS_TOKEN_MINUTES=60
API_PORT=8100
WEB_PORT=8180
API_PUBLIC_URL=http://localhost:8100
"""
        self._write_file(f"{base}/.env.example", env_example)

        gitignore = """.env
node_modules/
dist/
__pycache__/
*.pyc
.venv/
"""
        self._write_file(f"{base}/.gitignore", gitignore)

        limits_items = [f"- {w}" for w in self.warnings]
        if workflows_count == 0:
            limits_items.append("- workflows non exportés en V1.")
        limits_block = "\n".join(limits_items)

        readme = f"""# {safe_title}

Application web exportée (FastAPI + PostgreSQL + React/Vite).

## Prérequis

- Docker et Docker Compose v2 (recommandé), ou Python 3.12+ et Node.js 18+ avec PostgreSQL 15+ en local.

## Démarrage avec Docker

```bash
cp .env.example .env
# Editez .env pour definir POSTGRES_PASSWORD et SECRET_KEY (32 caracteres minimum)
docker compose up -d --build
```

- API : `http://localhost:8100/health`
- Interface web : `http://localhost:8180`

## Démarrage sans Docker

### Backend
```bash
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8100
```

### Frontend
```bash
cd frontend
npm ci
npm run dev
```

## Variables

| Variable | Obligatoire | Description |
| --- | --- | --- |
| `POSTGRES_USER` | Non | Utilisateur PostgreSQL (défaut `appuser`) |
| `POSTGRES_PASSWORD` | Oui | Mot de passe PostgreSQL (sans valeur par défaut) |
| `POSTGRES_DB` | Non | Nom de la base PostgreSQL (défaut `app_db`) |
| `SECRET_KEY` | Oui | Clé secrète JWT de 32 caractères minimum |
| `ACCESS_TOKEN_MINUTES` | Non | Durée de validité du jeton en minutes (défaut `60`) |
| `API_PORT` | Non | Port exposé pour l'API (défaut `8100`) |
| `WEB_PORT` | Non | Port exposé pour le frontend (défaut `8180`) |
| `API_PUBLIC_URL` | Non | URL publique de l'API écrite dans `config.json` (défaut `http://localhost:8100`) |

## Première connexion

1. Ouvrez `http://localhost:8180/#/register` pour inscrire un premier utilisateur (email valide + mot de passe de 8 caractères minimum).
2. Connectez-vous sur `http://localhost:8180/#/login`.
3. Tous les utilisateurs authentifiés de l'application partagent les mêmes données (modèle mono-organisation).

## Sauvegarde et restauration de la base

```bash
docker compose exec -T db pg_dump -U appuser app_db > backup.sql
docker compose exec -T db psql -U appuser app_db < backup.sql
```

## Dépannage

- **Port occupé** : modifiez `API_PORT` ou `WEB_PORT` dans `.env` puis relancez `docker compose up -d`.
- **CORS** : vérifiez que `WEB_PORT` correspond bien au port utilisé dans le navigateur et que `API_PUBLIC_URL` pointe sur l'API.
- **Base indisponible** : l'API attend automatiquement PostgreSQL jusqu'à 30 secondes au démarrage ; vérifiez `docker compose logs db`.
- **Token expiré** : reconnectez-vous sur `#/login` (la durée est réglable via `ACCESS_TOKEN_MINUTES`).

## Limites connues

{limits_block}
"""
        self._write_file(f"{base}/README.md", readme)

    async def _create_zip(self, source_dir: str, zip_path: str) -> str:
        """Crée un ZIP déterministe du répertoire généré (sans fichiers interdits)."""
        forbidden_dirs = {"node_modules", "dist", "__pycache__", ".git", ".venv"}
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for root, dirs, files in os.walk(source_dir):
                dirs[:] = sorted(d for d in dirs if d not in forbidden_dirs)
                for file in sorted(files):
                    if file == ".env" or file.endswith(".pyc"):
                        continue
                    file_path = os.path.join(root, file)
                    arcname = os.path.relpath(file_path, source_dir).replace("\\", "/")
                    zipf.write(file_path, arcname)
        return zip_path

    def _capitalize(self, text: str) -> str:
        """Capitalise une chaîne en CamelCase"""
        return "".join(word.capitalize() for word in text.split("_"))
