"""Base de estado de Teselia (SQLite, TESELIA_STATE_DIR/teselia.db): la usan la CLI y la API.

  deployments  un despliegue por fila: estado (deploying | running | stopped | error | destroying), componentes con sus
               opciones, puertos y dispositivo, y sus claves cifradas (Fernet, TESELIA_SECRET_KEY)
  events       lo que pasó en cada despliegue (salida de compose, errores), para el progreso en vivo de la UI
  users        usuarios de la API con su token (guardado como hash SHA-256: el token se muestra una sola vez);
               owner del despliegue = el usuario que lo creó (vacío = del administrador, p. ej. desde la CLI)

Sin TESELIA_SECRET_KEY, la clave se genera una vez en TESELIA_STATE_DIR/secret.key (solo legible por el dueño).
ponytail: la clave junto a la base solo protege una copia suelta de la base; en la nube, la clave va en un gestor de
secretos y la base en Postgres.
"""
import hashlib
import json
import re
import secrets as tokens
import sqlite3
import threading
from typing import Dict, List, Optional

from cryptography.fernet import Fernet

from teselia.config import Settings
from teselia.i18n import _

SCHEMA = """
CREATE TABLE IF NOT EXISTS deployments (
    name TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'stopped',
    message TEXT NOT NULL DEFAULT '',
    components TEXT NOT NULL,
    secrets BLOB NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deployment TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_events_deployment ON events (deployment, id);
CREATE TABLE IF NOT EXISTS users (
    name TEXT PRIMARY KEY,
    admin INTEGER NOT NULL DEFAULT 0,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

# admin es el token de administrador (TESELIA_API_KEY o api.key)
USER_NAME = re.compile(r"^(?!admin$)[a-z][a-z0-9-]{0,30}$")


class Exists(ValueError):
    """Ya existe (p. ej. un usuario con ese nombre): la API responde 409."""


class StateStore:

    def __init__(self, settings: Settings):
        settings.state_dir.mkdir(parents=True, exist_ok=True)
        settings.state_dir.chmod(0o700)
        path = settings.state_dir / "teselia.db"
        # Una conexión compartida por los hilos de la API (con candado); autocommit
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            # Bases creadas antes de los usuarios
            if "owner" not in {r["name"] for r in self.db.execute("PRAGMA table_info(deployments)")}:
                self.db.execute("ALTER TABLE deployments ADD COLUMN owner TEXT")
        path.chmod(0o600)
        self.fernet = Fernet(self._key(settings))

    @staticmethod
    def _key(settings: Settings) -> bytes:
        if settings.secret_key:
            return settings.secret_key.encode()
        path = settings.state_dir / "secret.key"
        if not path.is_file():
            path.write_bytes(Fernet.generate_key())
            path.chmod(0o600)
        return path.read_bytes().strip()

    def _query(self, sql: str, params=()) -> List[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, params).fetchall()

    # ===================== Despliegues =====================
    def get(self, name: str) -> Optional[Dict]:
        """El despliegue con las claves descifradas en components[<c>]["secrets"]."""
        rows = self._query("SELECT * FROM deployments WHERE name = ?", (name,))
        if not rows:
            return None
        row = dict(rows[0])
        components, secrets = json.loads(row["components"]), json.loads(self.fernet.decrypt(row.pop("secrets")))
        for component, state in components.items():
            state["secrets"] = secrets.get(component, {})
        return {**row, "components": components}

    def list(self, owner: Optional[str] = None) -> List[Dict]:
        """Despliegues sin claves (todos, o los de owner): nombre, dueño, estado, mensaje, componentes y fechas."""
        where, params = ("WHERE owner = ?", (owner,)) if owner else ("", ())
        return [{**dict(r), "components": list(json.loads(r["components"]))}
                for r in self._query(f"SELECT name, owner, status, message, components, created_at, updated_at "
                                     f"FROM deployments {where} ORDER BY name", params)]

    def ports(self) -> set:
        """Puertos del host asignados a cualquier despliegue (también a los detenidos, que los recuperan al volver)."""
        return {port for r in self._query("SELECT components FROM deployments")
                for state in json.loads(r["components"]).values() for port in state["ports"].values()}

    def status(self, name: str) -> Optional[Dict]:
        """{"status", "message", "owner"} sin leer las claves; None si no existe."""
        rows = self._query("SELECT status, message, owner FROM deployments WHERE name = ?", (name,))
        return dict(rows[0]) if rows else None

    def save(self, name: str, components: Dict[str, dict], owner: Optional[str] = None) -> None:
        """Guarda los componentes; las claves van cifradas aparte. owner solo cuenta al crearlo."""
        plain = {c: {k: v for k, v in state.items() if k != "secrets"} for c, state in components.items()}
        secrets = self.fernet.encrypt(json.dumps({c: s.get("secrets", {}) for c, s in components.items()}).encode())
        self._query("""INSERT INTO deployments (name, components, secrets, owner) VALUES (?, ?, ?, ?)
                       ON CONFLICT (name) DO UPDATE SET components = excluded.components, secrets = excluded.secrets,
                       updated_at = datetime('now')""", (name, json.dumps(plain), secrets, owner))

    def set_status(self, name: str, status: str, message: str = "") -> None:
        self._query("UPDATE deployments SET status = ?, message = ?, updated_at = datetime('now') WHERE name = ?",
                    (status, message, name))

    def delete(self, name: str) -> None:
        self._query("DELETE FROM deployments WHERE name = ?", (name,))
        self._query("DELETE FROM events WHERE deployment = ?", (name,))

    # ===================== Eventos =====================
    def add_event(self, name: str, message: str) -> None:
        self._query("INSERT INTO events (deployment, message) VALUES (?, ?)", (name, message))

    def events(self, name: str, after: int = 0) -> List[Dict]:
        return [dict(r) for r in self._query("SELECT id, message, created_at FROM events WHERE deployment = ? AND id > ? "
                                             "ORDER BY id", (name, after))]

    # ===================== Usuarios =====================
    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def users(self) -> List[Dict]:
        """Usuarios (sin el hash) con cuántos despliegues tienen."""
        return [dict(r) for r in self._query(
            "SELECT u.name, u.admin, u.created_at, COUNT(d.name) AS deployments FROM users u "
            "LEFT JOIN deployments d ON d.owner = u.name GROUP BY u.name ORDER BY u.name")]

    def add_user(self, name: str, admin: bool = False) -> str:
        """Crea el usuario y devuelve su token (no se guarda: solo su hash)."""
        if not USER_NAME.match(name):
            raise ValueError(_("Nombre de usuario no válido: {name!r} (minúsculas, números y '-' (va delante del nombre "
                               "de sus despliegues); empieza por letra; hasta 31; 'admin' está reservado)", name=name))
        if self._query("SELECT 1 FROM users WHERE name = ?", (name,)):
            raise Exists(_("Ya existe el usuario {name}", name=name))
        token = "tsl_" + tokens.token_urlsafe(32)
        self._query("INSERT INTO users (name, admin, token_hash) VALUES (?, ?, ?)", (name, int(admin), self._hash(token)))
        return token

    def new_token(self, name: str) -> str:
        """Token nuevo para el usuario (el anterior deja de servir)."""
        token = "tsl_" + tokens.token_urlsafe(32)
        with self.lock:
            changed = self.db.execute("UPDATE users SET token_hash = ? WHERE name = ?",
                                      (self._hash(token), name)).rowcount
        if not changed:
            raise LookupError(_("No existe el usuario {name}", name=name))
        return token

    def delete_user(self, name: str) -> None:
        """Solo sin despliegues (primero se borran o se pasan a otro)."""
        if self._query("SELECT 1 FROM deployments WHERE owner = ?", (name,)):
            raise ValueError(_("{name} tiene despliegues: bórralos antes", name=name))
        with self.lock:
            if not self.db.execute("DELETE FROM users WHERE name = ?", (name,)).rowcount:
                raise LookupError(_("No existe el usuario {name}", name=name))

    def user_by_token(self, token: str) -> Optional[Dict]:
        rows = self._query("SELECT name, admin FROM users WHERE token_hash = ?", (self._hash(token),))
        return {"name": rows[0]["name"], "admin": bool(rows[0]["admin"])} if rows else None
