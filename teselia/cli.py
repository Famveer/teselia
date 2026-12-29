"""CLI de Teselia (python3 -m teselia ...).

  serve                                           API y UI en http://TESELIA_API_BIND:TESELIA_API_PORT
  hardware                                        CPU, RAM, GPUs, driver y CUDA de esta máquina
  catalog                                         componentes disponibles y sus opciones
  models <componente>                             modelos elegibles, con su memoria y si entran aquí
  list                                            despliegues creados
  plan <nombre> <componentes...> [--set c.o=v]    qué se levantaría y cuánta memoria usaría (sin desplegar)
  deploy <nombre> <componentes...> [--set c.o=v] [--build]
                                                  crea o actualiza un despliegue (agrega las dependencias);
                                                  --build reconstruye las imágenes propias
  status [<nombre>] [--user <u>]                  tabla de contenedores (todos, los de un usuario o uno): estado,
                                                  puertos y URL
  outputs <nombre>                                ficha de conexión (URLs y claves; > connection.env para guardarla)
  destroy <nombre> [--purge]                      baja el despliegue; --purge borra también los datos y su carpeta
  users [list | add <n> [--admin] | token <n> | remove <n>]
                                                  usuarios de la API (add y token muestran el token una vez)
  clean [--user <u>] [-y]                         borra todo de un usuario (despliegues, datos y el usuario) o, sin
                                                  --user, todo Teselia para empezar de cero (pregunta antes)

La CLI actúa como administrador: ve todos los despliegues y crea los suyos sin dueño.
"""
import argparse
import shutil
import subprocess
import sys

from teselia import __version__
from teselia.budget import Budget
from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.drivers.docker import GATEWAY, DockerDriver
from teselia.hardware import Hardware
from teselia.i18n import _, use
from teselia.state import StateStore
from teselia.monitor import Monitor
from teselia.table import FAIL, ICON_COLOR, OK, RESET, STOP, WAIT, YELLOW, cut, print_table


class CLI:

    def __init__(self, settings: Settings):
        self.settings = settings
        self.catalog = Catalog(settings.catalog_dir)
        self.store = StateStore(settings)

    def serve(self, _args) -> None:
        from teselia.api import serve  # FastAPI solo hace falta para la API
        serve(self.settings)

    def hardware(self, _args) -> None:
        host = Hardware.detect()
        print(_("CPU:   {cpu} ({threads} hilos)", cpu=host.cpu, threads=host.cpus))
        print(_("RAM:   {total:.1f} GB ({free:.1f} libres)", total=host.ram_total_gb, free=host.ram_free_gb))
        if not host.gpus:
            print(_("GPU:   no se detecta (nvidia-smi): todo corre en CPU"))
        for g in host.gpus:
            print(_("GPU {index}: {name} · {total:.1f} GB de VRAM ({free:.1f} libres) · compute capability {cap}",
                    index=g.index, name=g.name, total=g.vram_total_gb, free=g.vram_free_gb,
                    cap=f"{g.compute_cap[:-1]}.{g.compute_cap[-1]}"))
        if host.gpus:
            print(f"Driver NVIDIA {host.driver} · CUDA {host.cuda or '?'}")

    def models(self, args) -> None:
        """Modelos de un componente por opción de la variante y dispositivo posible aquí, con su memoria (con las
        opciones por defecto) y si entran en lo libre de la GPU 0 o la RAM. * = el de por defecto."""
        c = self.catalog.get(args.component)
        host = Hardware.detect()
        options = list(c.variant.get("options", {})) or [None]
        if not any(c.profile(o)["models"] for o in options):
            raise ValueError(_("{name} no tiene lista de modelos", name=c.name))
        for option in options:
            profile = c.profile(option)
            devices = [d for d in profile["device"].get("images", {}) if d == "cpu" or host.gpus]
            title = _(c.variant["options"][option].get("title", option) if option else c.title)
            if not devices:
                print(_("{title}: necesita GPU (no se detecta)", title=title) + "\n")
                continue
            for device in devices:
                params = {k: s["default"] for k, s in c.params.items()}
                params.update(profile["params"])
                params = {k: (v.get(device) if isinstance(v, dict) else v) for k, v in params.items()}
                free = host.gpus[0].vram_free_gb if device == "gpu" else host.ram_free_gb
                usage = (_("contexto {context}, {slots} a la vez; ", context=params["context"], slots=params.get("slots", 1))
                         if "context" in params else "")
                print(_("{title} · {device} ({usage}libres: {free:.1f} GB)", title=title, device=device, usage=usage,
                        free=free))
                for model, spec in profile["models"].items():
                    if device not in spec:
                        continue
                    est = Budget.estimate(c, {"params": {**params, "model": model},
                                              "runtime": {"device": device, "variant": option}})
                    need = est["vram_gb"] if device == "gpu" else est["ram_gb"]
                    print(f"  {'*' if model == params.get('model') else ' '} {'✓' if need <= free else '✗'} "
                          f"{model:48} ~{need:5.1f} GB {'VRAM' if device == 'gpu' else 'RAM'}  "
                          f"{_(spec.get('description', ''))}")
                print()

    def catalog_list(self, _args) -> None:
        for c in self.catalog.components.values():
            deps = "".join(f" ({label}: {', '.join(names)})" for label, names in
                           ((_("necesita"), c.depends_on), (_("usa si están"), c.optional_depends_on)) if names)
            print(f"{c.name:12} {_(c.title)}{deps}\n{'':12} {_(c.description)}")
            for param, spec in c.params.items():
                choices = f" ({' | '.join(spec['choices'])})" if spec.get("choices") else ""
                default = spec["default"]
                if isinstance(default, dict):
                    default = " · ".join(f"{device}: {value}" for device, value in default.items())
                print(f"{'':12} --set {c.name}.{param}=…  {_(spec.get('description', ''))}{choices} "
                      + _("(por defecto: {default})", default=default))

    def deployments(self, _args) -> None:
        for d in self.store.list():
            print(f"{d['name']:20} {d['owner'] or 'admin':12} {d['status']:11} {', '.join(d['components'])}"
                  + (f"  ({d['message']})" if d["message"] else ""))

    def users(self, args) -> None:
        if args.action == "list":
            for u in self.store.users():
                print(f"{u['name']:20} {'admin' if u['admin'] else _('usuario'):8} "
                      + _("{n} despliegue(s)", n=u["deployments"]))
            return
        if not args.name:
            raise ValueError(_("users {action} necesita el nombre del usuario", action=args.action))
        try:
            if args.action == "remove":
                self.store.delete_user(args.name)
                print(_("Usuario {name} borrado", name=args.name))
                return
            token = (self.store.add_user(args.name, args.admin) if args.action == "add"
                     else self.store.new_token(args.name))
        except LookupError as e:
            raise ValueError(str(e)) from None
        print(_("Token de {name} (guárdalo: no se vuelve a mostrar):", name=args.name) + f"\n{token}")

    def plan(self, args) -> Deployment:
        """Planea sin guardar ni levantar: qué corre dónde, con qué imagen y modelo, y la memoria (aprox.)."""
        deployment = Deployment(args.name, self.settings, self.store)
        sets = dict(self._split(s) for s in args.set)
        components = self.catalog.resolve(args.components)
        extra = [c.name for c in components if c.name not in args.components]
        print(f"▶ {args.name}: {', '.join(c.name for c in components)}"
              + (_(" (dependencias agregadas: {list})", list=", ".join(extra)) if extra else ""))
        deployment.plan(components, sets)
        for note in deployment.notes:
            print(f"· {note}")
        rows, warnings = Budget(self.catalog, Hardware.detect()).describe(deployment.components)
        for row in rows:
            est = row["memory"]
            limit = " · ".join(x for x in (row["mem_limit_gb"] and f"{row['mem_limit_gb']:.1f} GB",
                                           row["cpus"] and f"{row['cpus']:g} CPU") if x)
            details = [row["where"], limit and _("límite {limit}", limit=limit), row["variant"], row["image"],
                       row["model"] and _("modelo {model}", model=row["model"])]
            memory = (_("memoria ?") if est is None else
                      " + ".join(f"{est[k]:.1f} GB {label}" for k, label in (("vram_gb", "VRAM"), ("ram_gb", "RAM"))
                                 if est[k]) or "-")
            print(f"  {row['name']:12} ~{memory:28} {' · '.join(d for d in details if d)}")
        for warning in warnings:
            print(f"⚠ {warning}")
        return deployment

    def deploy(self, args) -> None:
        deployment = self.plan(args)
        deployment.save(self.catalog)
        self.store.set_status(args.name, "deploying")
        try:
            DockerDriver().deploy(deployment, build=args.build)
        except BaseException as e:
            self.store.set_status(args.name, "error", f"{type(e).__name__}: {e}"[:500])
            raise
        self.store.set_status(args.name, "running")
        print(_("✔ Listo. Ficha de conexión (teselia outputs {name} > connection.env para guardarla):", name=args.name))
        self._print_outputs(deployment)

    def status(self, args) -> None:
        """Tabla de los contenedores: el gateway y los despliegues (todos, los de un usuario o uno), con su estado, uso
        (CPU, RAM/límite, VRAM, reinicios), puertos y URL, y los avisos del monitoreo. Sin nombre ni usuario también
        lista los proyectos teselia-* que no están en el estado."""
        listed = [d for d in self.store.list(owner=args.user) if not args.name or d["name"] == args.name]
        if args.name and not listed:
            raise ValueError(_("No existe el despliegue {name} de {user}", name=args.name, user=args.user) if args.user
                             else _("No existe el despliegue {name}", name=args.name))
        driver, everything = DockerDriver(), not args.name and not args.user
        projects, metrics, monitor = driver.projects(), driver.metrics(), Monitor(self.catalog, self.settings)
        groups = [("gateway", "—", "", "", projects.pop(GATEWAY, []), None)] if everything else []
        for d in listed:
            groups.append((d["name"], d["owner"] or "admin", d["status"], d["message"], projects.pop(f"teselia-{d['name']}", []),
                           Deployment(d["name"], self.settings, self.store)))
        if everything:  # sin registro: p. ej. restos de un e2e cortado (make clean los borra)
            groups += [(p[len("teselia-"):], _("(sin registro)"), "", "", c, None) for p, c in sorted(projects.items())]
        rows, colors, count, warnings = [], [], {}, []
        for name, owner, status, message, containers, deployment in groups:
            rows.append(None) if rows else None
            if deployment:
                warnings += [f"{name} · {w}" for w in monitor.usage(deployment, metrics)["warnings"]]
            if not containers:
                icon, text = {"stopped": (STOP, _("detenido (datos conservados)")), "deploying": (WAIT, _("desplegando")),
                              "error": (FAIL, f"error: {cut(message, 60)}")}.get(status, (FAIL, _("no levantado")))
                containers = [{"service": "—", "ports": "", "icon": icon, "text": text}]
            for c in sorted(containers, key=lambda c: c["service"]):
                icon, text = (c["icon"], c["text"]) if "icon" in c else self._state(c)
                count[icon] = count.get(icon, 0) + 1
                ports = ", ".join(p for p in c["ports"].split(", ") if "→" in p) or "—"
                # URL solo si el gateway tiene su ruta (un despliegue anterior al gateway no la tiene: deploy otra vez)
                routed = deployment and (self.settings.gateway_dir / f"{name}.yaml").is_file()
                component = routed and c["service"] in deployment.components and self.catalog.get(c["service"])
                url = (deployment.url(component) if component and component.gateway else
                       f"{deployment.host(component)}:{self.settings.gateway_port}"
                       if component and deployment.routed(component) else
                       f"http://{self.settings.gateway_bind}:{self.settings.gateway_port}" if name == "gateway" else "—")
                rows.append([name, owner, c["service"], icon, text,
                             *self._usage(metrics.get((f"teselia-{name}", c["service"]))), ports, url])
                colors.append({3: ICON_COLOR[icon], 4: ICON_COLOR[icon]})
        if not rows:
            print(_("No hay despliegues de {user}", user=args.user) if args.user else _("No hay despliegues"))
            return
        print_table([_("DESPLIEGUE"), _("USUARIO"), _("SERVICIO"), "", _("ESTADO"), "CPU", "RAM", "VRAM", _("REINICIOS"),
                     _("PUERTOS"), "URL"], rows, colors)
        labels = ((OK, _("correctos")), (FAIL, _("con problemas")), (WAIT, _("iniciando")), (STOP, _("detenidos")))
        print("\n" + "   ".join(f"{ICON_COLOR[i]}{i} {count.get(i, 0)} {t}{RESET}" for i, t in labels
                                if count.get(i) or i in (OK, FAIL)))
        for warning in warnings:
            print(f"{YELLOW}⚠ {warning}{RESET}")

    @staticmethod
    def _usage(m) -> list:
        """CPU, RAM (usada/límite), VRAM y reinicios de un contenedor, para la tabla ("—" si no corre)."""
        if not m or m["cpu"] is None:
            return ["—", "—", "—", str(m["restarts"]) + (" (OOM)" if m["oom"] else "") if m else "—"]
        size = lambda gb: f"{gb * 1024:.0f} MB" if gb < 1 else f"{gb:.1f} GB"
        ram = size(m["ram_gb"]) + (f" / {size(m['limit_gb'])}" if m["limit_gb"] else "")
        return [f"{m['cpu']:.0f}%", ram, size(m["vram_gb"]) if m["vram_gb"] else "—",
                str(m["restarts"]) + (" (OOM)" if m["oom"] else "")]

    @staticmethod
    def _state(c: dict):
        """(icono, texto) según el estado y la salud del contenedor."""
        if c["state"] == "running":
            if "(unhealthy)" in c["status"]:
                return FAIL, _("en marcha") + " (unhealthy)"
            if "health: starting" in c["status"]:
                return WAIT, _("iniciando")
            return OK, _("en marcha") + (" (healthy)" if "(healthy)" in c["status"] else "")
        if c["state"] == "restarting":
            return FAIL, _("reiniciándose (¿pasó su límite de RAM?)")
        if c["state"] == "exited":
            return (OK, _("completado") + " (exit 0)") if "Exited (0)" in c["status"] else (FAIL, c["status"].lower())
        return FAIL, c["state"]

    def clean(self, args) -> None:
        """Con --user: borra los despliegues del usuario con sus datos, y el usuario. Sin él: todo (contenedores,
        volúmenes y redes teselia-*, el gateway, el estado, los usuarios y las carpetas) para empezar de cero. Quedan
        las imágenes y los modelos descargados (TESELIA_HF_CACHE)."""
        s = self.settings
        if args.user:
            listed = self.store.list(owner=args.user)
            if not listed and args.user not in {u["name"] for u in self.store.users()}:
                raise ValueError(_("No existe el usuario {name}", name=args.user))
            what = (_("el usuario {name} y sus {n} despliegue(s) con sus datos", name=args.user, n=len(listed))
                    + (f" ({', '.join(d['name'] for d in listed)})" if listed else ""))
        else:
            what = _("TODO: despliegues con sus datos, gateway, usuarios y tokens, y las carpetas {state}/, "
                     "{deployments}/ y {gateway}/ (quedan las imágenes y los modelos)", state=s.state_dir.name,
                     deployments=s.deployments_dir.name, gateway=s.gateway_dir.name)
        answer = "y" if args.yes else input(_("Se borrará {what}. ¿Seguro? [s/N] ", what=what)).strip().lower()
        if answer not in ("s", "si", "sí", "sim", "y", "yes"):
            print(_("Cancelado"))
            return
        driver = DockerDriver()
        if not args.user:
            driver.purge()
            for folder in (s.state_dir, s.deployments_dir, s.gateway_dir):
                shutil.rmtree(folder, ignore_errors=True)
            print(_("✔ Todo borrado: Teselia empieza de cero (el token de admin y los usuarios se crean de nuevo)"))
            return
        for d in listed:
            deployment = Deployment(d["name"], s, self.store)
            driver.destroy(deployment, purge=True)
            deployment.delete()
            print(_("✔ {name}: borrado con sus datos", name=d["name"]))
        try:
            self.store.delete_user(args.user)
        except LookupError:
            pass  # despliegues con dueño que ya no está como usuario
        print("✔ " + _("Usuario {name} borrado", name=args.user))

    def outputs(self, args) -> None:
        self._print_outputs(self._existing(args.name))

    def destroy(self, args) -> None:
        deployment = self._existing(args.name)
        DockerDriver().destroy(deployment, purge=args.purge)
        if args.purge:
            deployment.delete()
        else:
            self.store.set_status(args.name, "stopped")
        print(_("✔ {name}: borrado con sus datos", name=args.name) if args.purge else
              _("✔ {name}: detenido (datos conservados; --purge para borrarlos)", name=args.name))

    def _existing(self, name: str) -> Deployment:
        deployment = Deployment(name, self.settings, self.store)
        if not deployment.exists():
            raise ValueError(_("No existe el despliegue {name}", name=name))
        return deployment

    def _print_outputs(self, deployment: Deployment) -> None:
        for key, value in deployment.outputs(self.catalog).items():
            print(f"  {key}={value}")

    @staticmethod
    def _split(item: str):
        key, sep, value = item.partition("=")
        if not sep:
            raise ValueError(_("--set {item}: use componente.opción=valor", item=item))
        return key, value


def main(argv=None) -> int:
    settings = Settings()
    use(settings.lang)  # antes del parser: la ayuda también sale en el idioma
    parser = argparse.ArgumentParser(prog="teselia", description=_("Infraestructura de IA a demanda"))
    parser.add_argument("--version", action="version", version=f"teselia {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help=_("API y UI"))
    sub.add_parser("hardware", help=_("CPU, RAM, GPUs, driver y CUDA"))
    sub.add_parser("catalog", help=_("componentes disponibles"))
    sub.add_parser("models", help=_("modelos elegibles de un componente")).add_argument("component")
    sub.add_parser("list", help=_("despliegues creados"))
    for command, text in (("plan", _("qué se levantaría y cuánta memoria usaría")), ("deploy", _("crea o actualiza"))):
        p = sub.add_parser(command, help=text)
        p.add_argument("name")
        p.add_argument("components", nargs="+")
        p.add_argument("--set", action="append", default=[], metavar=_("COMPONENTE.OPCION=VALOR"))
    p.add_argument("--build", action="store_true", help=_("reconstruye las imágenes propias (tras cambiar su código)"))
    sub.add_parser("outputs", help=_("ficha de conexión (URLs y claves)")).add_argument("name")
    p = sub.add_parser("status", help=_("tabla de contenedores: todos, los de un usuario o un despliegue"))
    p.add_argument("name", nargs="?")
    p.add_argument("--user", help=_("solo los despliegues de este usuario"))
    p = sub.add_parser("clean", help=_("borra todo de un usuario (--user) o todo Teselia, para empezar de cero"))
    p.add_argument("--user")
    p.add_argument("-y", "--yes", action="store_true", help=_("sin preguntar"))
    p = sub.add_parser("destroy", help=_("baja un despliegue"))
    p.add_argument("name")
    p.add_argument("--purge", action="store_true", help=_("borra también los datos y la carpeta del despliegue"))
    p = sub.add_parser("users", help=_("usuarios de la API"))
    p.add_argument("action", nargs="?", default="list", choices=["list", "add", "token", "remove"])
    p.add_argument("name", nargs="?")
    p.add_argument("--admin", action="store_true", help=_("con add: ve y maneja todos los despliegues y los usuarios"))
    args = parser.parse_args(argv)

    cli = CLI(settings)
    handlers = {"serve": cli.serve, "hardware": cli.hardware, "catalog": cli.catalog_list, "models": cli.models, "list": cli.deployments,
                "plan": cli.plan, "deploy": cli.deploy, "status": cli.status, "outputs": cli.outputs,
                "destroy": cli.destroy, "users": cli.users, "clean": cli.clean}
    try:
        handlers[args.command](args)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print("Error: " + _("docker compose terminó con código {code}", code=e.returncode), file=sys.stderr)
        return e.returncode
    return 0
