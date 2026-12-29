"""API del plano de control y UI (teselia serve): lo mismo que la CLI, por HTTP (Authorization: Bearer <token>). La UI
está en / (teselia/ui/).

Tokens: el de administrador (TESELIA_API_KEY o <TESELIA_STATE_DIR>/api.key) y uno por usuario (teselia users add).
Un usuario ve y maneja solo sus despliegues; uno con admin, todos, y también los usuarios. Los despliegues de un
usuario se llaman <usuario>-<nombre> (demo → ana-demo; se acepta cualquiera de las dos formas), así cada uno puede
tener su demo; los del token de administrador, sin prefijo.

  GET    /api/me                             el usuario del token

  GET    /api/hardware                       CPU, RAM, GPUs, driver y CUDA (lo libre, al momento)
  GET    /api/catalog                        componentes con sus opciones, modelos y memoria
  POST   /api/plan                           qué se levantaría y cuánta memoria usaría, sin guardar ni desplegar
  GET    /api/deployments                    despliegues con su estado
  POST   /api/deployments                    crea o actualiza: 202 y sigue en segundo plano (deploying → running | error)
  GET    /api/deployments/{nombre}           estado, componentes (sin claves) y contenedores
  GET    /api/deployments/{nombre}/events    progreso en vivo (Server-Sent Events: log y status) desde ?after=<id>
  GET    /api/deployments/{nombre}/outputs   ficha de conexión (JSON o ?format=env)
  GET    /api/deployments/{nombre}/metrics   uso de ahora por servicio (CPU, RAM/límite, VRAM, reinicios) y avisos
  DELETE /api/deployments/{nombre}           lo baja (?purge=true: también los datos y el despliegue)
  GET    /api/users                          (admin) usuarios con cuántos despliegues tienen
  POST   /api/users                          (admin) crea uno: devuelve su token, que no se vuelve a mostrar
  POST   /api/users/{nombre}/token           (admin) token nuevo (el anterior deja de servir)
  DELETE /api/users/{nombre}                 (admin) lo borra (solo sin despliegues)

Un despliegue hace una operación a la vez (409 si ya está desplegando o bajando). Las operaciones corren en un hilo
y guardan cada línea de compose como evento. Si la API se reinicia a mitad de una, el despliegue queda en error.
"""
import contextvars
import json
import secrets
import subprocess
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Dict, Iterator, List

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from teselia.budget import Budget
from teselia.catalog import Catalog, Component
from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.hardware import Hardware
from teselia.monitor import Monitor
from teselia.i18n import _, localize, use
from teselia.state import Exists, StateStore

BUSY = ("deploying", "destroying")
# UI (React, código en ui/ del repositorio): construida en teselia/ui/ (make ui; el paquete de PyPI ya la trae). La
# sirve la API en / (pide el token y lo usa en cada llamada)
UI_DIR = Path(__file__).resolve().parent / "ui"
NO_UI = ("<!DOCTYPE html><title>Teselia</title><p>UI not built: <code>make ui</code> (needs Node). The API and the "
         "CLI work without it.</p>")


class PlanRequest(BaseModel):
    name: str
    components: List[str] = Field(min_length=1)
    sets: Dict[str, str] = Field(default={}, description="componente.opción: valor")


class DeployRequest(PlanRequest):
    build: bool = Field(default=False, description="Reconstruye las imágenes propias")


class UserRequest(BaseModel):
    name: str
    admin: bool = False


class Language:
    """Idioma de cada petición (Accept-Language; sin ella, TESELIA_LANG o el del sistema): lo usan los mensajes y
    errores de la API (teselia.i18n)."""

    def __init__(self, app, default: str = ""):
        self.app, self.default = app, default

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            use(dict(scope["headers"]).get(b"accept-language", b"").decode() or self.default)
        await self.app(scope, receive, send)


class ControlPlane:

    def __init__(self, settings: Settings, driver=None):
        """driver: DockerDriver (por defecto); las pruebas pasan uno simulado."""
        self.settings = settings
        self.catalog = Catalog(settings.catalog_dir)
        self.store = StateStore(settings)
        if driver is None:
            from teselia.drivers.docker import DockerDriver
            driver = DockerDriver()
        self.driver = driver
        self.token = settings.api_key or self._token_file()
        self.lock = threading.Lock()
        for d in self.store.list():
            if d["status"] in BUSY:
                self.store.set_status(d["name"], "error", f"Interrumpido ({d['status']}): se reinició la API")

    def _token_file(self) -> str:
        path = self.settings.state_dir / "api.key"
        if not path.is_file():
            path.write_text(secrets.token_urlsafe(32))
            path.chmod(0o600)
        return path.read_text().strip()

    def create(self) -> FastAPI:
        app = FastAPI(title="Teselia", redoc_url=None)
        app.add_middleware(Language, default=self.settings.lang)
        auth = [Depends(self.require_token)]
        routes = [("/api/hardware", self.hardware, "GET", 200), ("/api/catalog", self.catalog_list, "GET", 200),
                  ("/api/plan", self.plan, "POST", 200), ("/api/deployments", self.deployments, "GET", 200),
                  ("/api/deployments", self.deploy, "POST", 202),
                  ("/api/deployments/{name}", self.deployment, "GET", 200),
                  ("/api/deployments/{name}/events", self.events, "GET", 200),
                  ("/api/deployments/{name}/outputs", self.outputs, "GET", 200),
                  ("/api/deployments/{name}/metrics", self.metrics, "GET", 200),
                  ("/api/deployments/{name}", self.destroy, "DELETE", 202),
                  ("/api/me", self.me, "GET", 200), ("/api/users", self.users, "GET", 200),
                  ("/api/users", self.add_user, "POST", 201), ("/api/users/{name}/token", self.new_token, "POST", 200),
                  ("/api/users/{name}", self.delete_user, "DELETE", 204)]
        for path, handler, method, code in routes:
            app.add_api_route(path, handler, methods=[method], dependencies=auth, status_code=code)
        app.add_exception_handler(ValueError, self.invalid)
        if (UI_DIR / "index.html").is_file():
            app.mount("/", StaticFiles(directory=UI_DIR, html=True), name="ui")
        else:
            app.add_api_route("/", lambda: HTMLResponse(NO_UI), methods=["GET"], include_in_schema=False)
        return app

    def require_token(self, request: Request,
                      credentials: HTTPAuthorizationCredentials = Depends(HTTPBearer(auto_error=False))):
        """Deja en request.state.user {"name", "admin"}: el administrador (name admin) o un usuario."""
        token = credentials.credentials if credentials else ""
        if secrets.compare_digest(token.encode(), self.token.encode()):
            user = {"name": "admin", "admin": True}
        else:
            user = self.store.user_by_token(token) if token else None
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_("Token no válido"),
                                headers={"WWW-Authenticate": "Bearer"})
        request.state.user = user

    @staticmethod
    def _name(name: str, user: dict) -> str:
        """Nombre completo del despliegue: <usuario>-<nombre> (si aún no lo lleva); el administrador, sin prefijo."""
        prefix = f"{user['name']}-"
        return name if user["name"] == "admin" or name.startswith(prefix) else prefix + name

    def _allowed(self, name: str, user: dict, create: bool = False) -> None:
        """Que el usuario pueda usar el despliegue: 404 si no existe o es de otro (no se revela); al crear o
        actualizar, si es de otro, 409 (el nombre es de toda la máquina)."""
        current = self.store.status(name)
        if current is None:
            if not create:
                raise HTTPException(status_code=404, detail=_("No existe el despliegue {name}", name=name))
            return
        if not user["admin"] and current["owner"] != user["name"]:
            if create:
                raise HTTPException(status_code=409, detail=_("El nombre {name} ya está en uso: elige otro", name=name))
            raise HTTPException(status_code=404, detail=_("No existe el despliegue {name}", name=name))

    @staticmethod
    def _admin(request: Request) -> None:
        if not request.state.user["admin"]:
            raise HTTPException(status_code=403, detail=_("Solo para administradores"))

    @staticmethod
    def invalid(_request: Request, error: ValueError):
        """Nombre, componente u opción no válidos, o algo que no puede correr aquí."""
        return JSONResponse(status_code=400, content={"detail": str(error)})

    # ===================== Máquina y catálogo =====================
    @staticmethod
    def hardware():
        Hardware.detect.cache_clear()
        return asdict(Hardware.detect())

    def catalog_list(self):
        return [self._component(c) for c in self.catalog.components.values()]

    @staticmethod
    def _component(c: Component) -> dict:
        options = c.variant.get("options", {})
        return localize({"name": c.name, "title": c.title, "description": c.description, "depends_on": c.depends_on,
                "optional_depends_on": c.optional_depends_on, "params": c.params, "outputs": list(c.outputs),
                "resources": c.resources, "models": c.models,
                # null sin variante (un {} vacío cuenta como verdadero en JavaScript)
                "variant": {"param": c.variant["param"], "options": {
                    o: {"title": spec.get("title", o), "models": spec.get("models", {}),
                        "devices": list(spec.get("device", {}).get("images", {}))} for o, spec in options.items()}}
                if c.variant else None})

    # ===================== Plan y despliegue =====================
    def _plan(self, body: PlanRequest, user: dict) -> Deployment:
        deployment = Deployment(self._name(body.name, user), self.settings, self.store)
        self._allowed(deployment.name, user, create=True)
        deployment.plan(self.catalog.resolve(body.components), body.sets)
        return deployment

    def plan(self, body: PlanRequest, request: Request):
        deployment = self._plan(body, request.state.user)
        Hardware.detect.cache_clear()
        rows, warnings = Budget(self.catalog, Hardware.detect()).describe(deployment.components)
        return {"name": deployment.name, "components": list(deployment.components),
                "added": [c for c in deployment.components if c not in body.components],
                "notes": deployment.notes, "rows": rows, "warnings": warnings}

    def deploy(self, body: DeployRequest, request: Request):
        user = request.state.user
        with self.lock:
            deployment = self._plan(body, user)
            name = deployment.name
            self._idle(name)
            # El token de administrador crea despliegues sin dueño (como la CLI)
            deployment.save(self.catalog, owner=None if user["name"] == "admin" else user["name"])
            self.store.set_status(name, "deploying")
        self.store.add_event(name, f"▶ {', '.join(deployment.components)}")
        for note in deployment.notes:
            self.store.add_event(name, f"· {note}")
        self._background(name, lambda log: self.driver.deploy(deployment, build=body.build, log=log),
                         lambda: self.store.set_status(name, "running"))
        return {"name": name, "status": "deploying", "notes": deployment.notes}

    def destroy(self, name: str, request: Request, purge: bool = False):
        with self.lock:
            deployment = self._existing(name, request.state.user)
            name = deployment.name
            self._idle(name)
            self.store.set_status(name, "destroying")
        self.store.add_event(name, "▶ " + (_("Bajando y borrando los datos") if purge else _("Bajando")))
        done = deployment.delete if purge else (lambda: self.store.set_status(name, "stopped"))
        self._background(name, lambda log: self.driver.destroy(deployment, purge=purge, log=log), done)
        return {"name": name, "status": "destroying"}

    def _idle(self, name: str) -> None:
        current = self.store.status(name)
        if current and current["status"] in BUSY:
            raise HTTPException(status_code=409, detail=_("{name} está {status}: espera a que termine", name=name,
                                                          status=current["status"]))

    def _background(self, name: str, action: Callable, done: Callable) -> None:
        def run():
            log = lambda line: self.store.add_event(name, line)
            try:
                action(log)
            except Exception as e:
                message = (_("docker compose terminó con código {code}", code=e.returncode)
                           if isinstance(e, subprocess.CalledProcessError) else f"{type(e).__name__}: {e}")[:500]
                self.store.set_status(name, "error", message)
                log(f"✗ {message}")
                return
            log("✔ " + _("Listo"))
            done()
        # Con el contexto de la petición: los mensajes del hilo salen en su idioma
        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(run,), daemon=True, name=f"teselia-{name}").start()

    # ===================== Despliegues =====================
    def deployments(self, request: Request):
        user = request.state.user
        return self.store.list(None if user["admin"] else user["name"])

    def _existing(self, name: str, user: dict) -> Deployment:
        deployment = Deployment(self._name(name, user), self.settings, self.store)
        self._allowed(deployment.name, user)
        return deployment

    def deployment(self, name: str, request: Request):
        deployment = self._existing(name, request.state.user)
        saved = self.store.get(deployment.name)
        try:
            containers = self.driver.containers(deployment)
        except Exception:
            containers = None
        return {**{k: v for k, v in saved.items() if k != "components"}, "containers": containers,
                "components": {c: {k: v for k, v in state.items() if k != "secrets"}
                               for c, state in saved["components"].items()}}

    def outputs(self, name: str, request: Request, format: str = "json"):
        outputs = self._existing(name, request.state.user).outputs(self.catalog)
        if format == "env":
            return PlainTextResponse("".join(f"{k}={v}\n" for k, v in outputs.items()))
        return outputs

    def metrics(self, name: str, request: Request):
        deployment = self._existing(name, request.state.user)
        return Monitor(self.catalog, self.settings).usage(deployment, self.driver.metrics(deployment.project))

    def events(self, name: str, request: Request, after: int = 0):
        """Eventos desde after y el estado cada vez que cambia; termina cuando el despliegue no está ocupado."""
        name = self._existing(name, request.state.user).name
        return StreamingResponse(self._stream(name, after), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    def _stream(self, name: str, after: int) -> Iterator[str]:
        last_status = None
        while True:
            for event in self.store.events(name, after):
                after = event["id"]
                yield self._sse("log", event)
            current = self.store.status(name) or {"status": "deleted", "message": ""}
            if current != last_status:
                last_status = current
                yield self._sse("status", current)
            if current["status"] not in BUSY:
                return
            time.sleep(0.5)

    @staticmethod
    def _sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    # ===================== Usuarios =====================
    @staticmethod
    def me(request: Request):
        return request.state.user

    def users(self, request: Request):
        self._admin(request)
        return self.store.users()

    def add_user(self, body: UserRequest, request: Request):
        self._admin(request)
        try:
            return {"name": body.name, "admin": body.admin, "token": self.store.add_user(body.name, body.admin)}
        except ValueError as e:
            raise HTTPException(status_code=409 if isinstance(e, Exists) else 400, detail=str(e))

    def new_token(self, name: str, request: Request):
        self._admin(request)
        try:
            return {"name": name, "token": self.store.new_token(name)}
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))

    def delete_user(self, name: str, request: Request):
        self._admin(request)
        try:
            self.store.delete_user(name)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))


def serve(settings: Settings) -> None:
    """La API y la UI en TESELIA_API_BIND y, con el gateway, también por teselia.<dominio>: levanta el gateway y
    escucha además en la IP del puente de Docker, por donde llega el gateway (solo desde esta máquina y sus
    contenedores; igual piden el token)."""
    import socket
    import uvicorn
    plane = ControlPlane(settings)
    hosts = [settings.api_bind]
    if settings.gateway:
        try:
            plane.driver.gateway(settings)
            bridge = plane.driver.bridge_ip()
            if bridge and settings.api_bind not in ("0.0.0.0", bridge):
                hosts.append(bridge)
        except Exception as e:
            print(_("Sin gateway ({error}): la UI solo en esta máquina", error=e))
    source = "TESELIA_API_KEY" if settings.api_key else settings.state_dir / "api.key"
    print(_("Teselia en http://{host}:{port} (token: {source})", host=settings.api_bind, port=settings.api_port,
            source=source))
    if len(hosts) > 1:
        print(_("Por el gateway: {url}", url=settings.gateway_url(settings.api_host)))
    sockets = [socket.create_server((host, settings.api_port)) for host in hosts]
    uvicorn.Server(uvicorn.Config(plane.create(), host=settings.api_bind, port=settings.api_port)).run(sockets=sockets)
