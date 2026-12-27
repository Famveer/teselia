"""CLI de Teselia (python3 -m teselia ...).

  hardware                                        CPU, RAM, GPUs, driver y CUDA de esta máquina
  catalog                                         componentes disponibles y sus opciones
  models <componente>                             modelos elegibles, con su memoria y si entran aquí
  list                                            despliegues creados
  plan <nombre> <componentes...> [--set c.o=v]    qué se levantaría y cuánta memoria usaría (sin desplegar)
  deploy <nombre> <componentes...> [--set c.o=v] [--build]
                                                  crea o actualiza un despliegue (agrega las dependencias);
                                                  --build reconstruye las imágenes propias
  status <nombre>                                 estado de los contenedores
  outputs <nombre>                                ficha de conexión (URLs y claves)
  destroy <nombre> [--purge]                      baja el despliegue; --purge borra también los datos y su carpeta
"""
import argparse
import subprocess
import sys

from teselia.budget import Budget
from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.drivers.docker import DockerDriver
from teselia.hardware import Hardware


class CLI:

    def __init__(self, settings: Settings):
        self.settings = settings
        self.catalog = Catalog(settings.catalog_dir)

    def hardware(self, _args) -> None:
        host = Hardware.detect()
        print(f"CPU:   {host.cpu} ({host.cpus} hilos)")
        print(f"RAM:   {host.ram_total_gb:.1f} GB ({host.ram_free_gb:.1f} libres)")
        if not host.gpus:
            print("GPU:   no se detecta (nvidia-smi): todo corre en CPU")
        for g in host.gpus:
            print(f"GPU {g.index}: {g.name} · {g.vram_total_gb:.1f} GB de VRAM ({g.vram_free_gb:.1f} libres) · "
                  f"compute capability {g.compute_cap[:-1]}.{g.compute_cap[-1]}")
        if host.gpus:
            print(f"Driver NVIDIA {host.driver} · CUDA {host.cuda or '?'}")

    def models(self, args) -> None:
        """Modelos de un componente por opción de la variante y dispositivo posible aquí, con su memoria (con las
        opciones por defecto) y si entran en lo libre de la GPU 0 o la RAM. * = el de por defecto."""
        c = self.catalog.get(args.component)
        host = Hardware.detect()
        options = list(c.variant.get("options", {})) or [None]
        if not any(c.profile(o)["models"] for o in options):
            raise ValueError(f"{c.name} no tiene lista de modelos")
        for option in options:
            profile = c.profile(option)
            devices = [d for d in profile["device"].get("images", {}) if d == "cpu" or host.gpus]
            title = c.variant["options"][option].get("title", option) if option else c.title
            if not devices:
                print(f"{title}: necesita GPU (no se detecta)\n")
                continue
            for device in devices:
                params = {k: s["default"] for k, s in c.params.items()}
                params.update(profile["params"])
                params = {k: (v.get(device) if isinstance(v, dict) else v) for k, v in params.items()}
                free = host.gpus[0].vram_free_gb if device == "gpu" else host.ram_free_gb
                usage = (f"contexto {params['context']}, {params.get('slots', 1)} a la vez; " if "context" in params
                         else "")
                print(f"{title} · {device} ({usage}libres: {free:.1f} GB)")
                for model, spec in profile["models"].items():
                    if device not in spec:
                        continue
                    est = Budget.estimate(c, {"params": {**params, "model": model},
                                              "runtime": {"device": device, "variant": option}})
                    need = est["vram_gb"] if device == "gpu" else est["ram_gb"]
                    print(f"  {'*' if model == params.get('model') else ' '} {'✓' if need <= free else '✗'} "
                          f"{model:48} ~{need:5.1f} GB {'VRAM' if device == 'gpu' else 'RAM'}  "
                          f"{spec.get('description', '')}")
                print()

    def catalog_list(self, _args) -> None:
        for c in self.catalog.components.values():
            deps = "".join(f" ({label}: {', '.join(names)})" for label, names in
                           (("necesita", c.depends_on), ("usa si están", c.optional_depends_on)) if names)
            print(f"{c.name:12} {c.title}{deps}\n{'':12} {c.description}")
            for param, spec in c.params.items():
                choices = f" ({' | '.join(spec['choices'])})" if spec.get("choices") else ""
                default = spec["default"]
                if isinstance(default, dict):
                    default = " · ".join(f"{device}: {value}" for device, value in default.items())
                print(f"{'':12} --set {c.name}.{param}=…  {spec.get('description', '')}{choices} "
                      f"(por defecto: {default})")

    def deployments(self, _args) -> None:
        folder = self.settings.deployments_dir
        for state in sorted(folder.glob("*/deployment.yaml")) if folder.is_dir() else []:
            d = Deployment(state.parent.name, self.settings)
            print(f"{d.name:20} {', '.join(d.components)}")

    def plan(self, args) -> Deployment:
        """Planea sin guardar ni levantar: qué corre dónde, con qué imagen y modelo, y la memoria (aprox.)."""
        deployment = Deployment(args.name, self.settings)
        sets = dict(self._split(s) for s in args.set)
        components = self.catalog.resolve(args.components)
        extra = [c.name for c in components if c.name not in args.components]
        print(f"▶ {args.name}: {', '.join(c.name for c in components)}"
              + (f" (dependencias agregadas: {', '.join(extra)})" if extra else ""))
        deployment.plan(components, sets)
        for note in deployment.notes:
            print(f"· {note}")
        rows, warnings = Budget(self.catalog, Hardware.detect()).report(deployment.components)
        for name, where, est in rows:
            state = deployment.components.get(name, {})
            runtime, params = state.get("runtime", {}), state.get("params", {})
            variant = runtime.get("variant")
            details = [where, variant and self.catalog.get(name).variant["options"][variant].get("title", variant),
                       runtime.get("image"), params.get("model") and f"modelo {params['model']}"]
            memory = ("memoria ?" if est is None else
                      " + ".join(f"{est[k]:.1f} GB {label}" for k, label in (("vram_gb", "VRAM"), ("ram_gb", "RAM"))
                                 if est[k]) or "-")
            print(f"  {name:12} ~{memory:28} {' · '.join(d for d in details if d)}")
        for warning in warnings:
            print(f"⚠ {warning}")
        return deployment

    def deploy(self, args) -> None:
        deployment = self.plan(args)
        deployment.save(self.catalog)
        DockerDriver().deploy(deployment, build=args.build)
        print(f"✔ Listo. Ficha de conexión ({deployment.dir / 'connection.env'}):")
        self._print_outputs(deployment)

    def status(self, args) -> None:
        DockerDriver().status(self._existing(args.name))

    def outputs(self, args) -> None:
        self._print_outputs(self._existing(args.name))

    def destroy(self, args) -> None:
        deployment = self._existing(args.name)
        DockerDriver().destroy(deployment, purge=args.purge)
        if args.purge:
            deployment.delete()
        print(f"✔ {args.name}: " + ("borrado con sus datos" if args.purge else
                                     "detenido (datos conservados; --purge para borrarlos)"))

    def _existing(self, name: str) -> Deployment:
        deployment = Deployment(name, self.settings)
        if not deployment.exists():
            raise ValueError(f"No existe el despliegue {name}")
        return deployment

    def _print_outputs(self, deployment: Deployment) -> None:
        for key, value in deployment.outputs(self.catalog).items():
            print(f"  {key}={value}")

    @staticmethod
    def _split(item: str):
        key, sep, value = item.partition("=")
        if not sep:
            raise ValueError(f"--set {item}: use componente.opción=valor")
        return key, value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="teselia", description="Infraestructura de IA a demanda")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("hardware", help="CPU, RAM, GPUs, driver y CUDA")
    sub.add_parser("catalog", help="componentes disponibles")
    sub.add_parser("models", help="modelos elegibles de un componente").add_argument("component")
    sub.add_parser("list", help="despliegues creados")
    for command, text in (("plan", "qué se levantaría y cuánta memoria usaría"), ("deploy", "crea o actualiza")):
        p = sub.add_parser(command, help=text)
        p.add_argument("name")
        p.add_argument("components", nargs="+")
        p.add_argument("--set", action="append", default=[], metavar="COMPONENTE.OPCION=VALOR")
    p.add_argument("--build", action="store_true", help="reconstruye las imágenes propias (tras cambiar su código)")
    for command in ("status", "outputs"):
        sub.add_parser(command).add_argument("name")
    p = sub.add_parser("destroy", help="baja un despliegue")
    p.add_argument("name")
    p.add_argument("--purge", action="store_true", help="borra también los datos y la carpeta del despliegue")
    args = parser.parse_args(argv)

    cli = CLI(Settings())
    handlers = {"hardware": cli.hardware, "catalog": cli.catalog_list, "models": cli.models, "list": cli.deployments,
                "plan": cli.plan, "deploy": cli.deploy, "status": cli.status, "outputs": cli.outputs,
                "destroy": cli.destroy}
    try:
        handlers[args.command](args)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(f"Error: docker compose terminó con código {e.returncode}", file=sys.stderr)
        return e.returncode
    return 0
