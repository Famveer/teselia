"""CLI de Teselia (python3 -m teselia ...).

  catalog                                         componentes disponibles y sus opciones
  list                                            despliegues creados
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

from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.drivers.docker import DockerDriver


class CLI:

    def __init__(self, settings: Settings):
        self.settings = settings
        self.catalog = Catalog(settings.catalog_dir)

    def catalog_list(self, _args) -> None:
        for c in self.catalog.components.values():
            deps = f" (necesita: {', '.join(c.depends_on)})" if c.depends_on else ""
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

    def deploy(self, args) -> None:
        deployment = Deployment(args.name, self.settings)
        sets = dict(self._split(s) for s in args.set)
        components = self.catalog.resolve(args.components)
        extra = [c.name for c in components if c.name not in args.components]
        print(f"▶ {args.name}: {', '.join(c.name for c in components)}"
              + (f" (dependencias agregadas: {', '.join(extra)})" if extra else ""))
        deployment.plan(components, sets)
        for note in deployment.notes:
            print(f"· {note}")
        for name, state in deployment.components.items():
            if state["runtime"]:
                print(f"· {name}: {state['runtime']['device']} ({state['runtime']['image']})")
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
    sub.add_parser("catalog", help="componentes disponibles")
    sub.add_parser("list", help="despliegues creados")
    p = sub.add_parser("deploy", help="crea o actualiza un despliegue")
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
    handlers = {"catalog": cli.catalog_list, "list": cli.deployments, "deploy": cli.deploy, "status": cli.status,
                "outputs": cli.outputs, "destroy": cli.destroy}
    try:
        handlers[args.command](args)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(f"Error: docker compose terminó con código {e.returncode}", file=sys.stderr)
        return e.returncode
    return 0
