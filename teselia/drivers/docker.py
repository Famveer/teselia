"""Driver del Docker local: un proyecto de compose por despliegue (teselia-<nombre>), con su propia red y volúmenes.

En la fase 4 se suma un driver de Kubernetes con los mismos métodos: deploy, status y destroy.
"""
import subprocess

from teselia.deployment import Deployment


class DockerDriver:

    def __init__(self):
        works = subprocess.run(["docker", "info"], capture_output=True).returncode == 0
        self.docker = ["docker"] if works else ["sudo", "docker"]

    def deploy(self, deployment: Deployment, build: bool = False) -> None:
        """Levanta los componentes y espera a que todos estén sanos (healthcheck); baja los que ya no se eligieron.
        Las imágenes propias (build en su compose.yaml) se construyen si faltan; con build, siempre."""
        self._compose(deployment, "up", "-d", "--wait", "--remove-orphans", *(["--build"] if build else []))

    def status(self, deployment: Deployment) -> None:
        self._compose(deployment, "ps", "-a")

    def destroy(self, deployment: Deployment, purge: bool = False) -> None:
        """Baja contenedores y red; con purge también borra los volúmenes (los datos)."""
        self._compose(deployment, "down", "--remove-orphans", *(["-v"] if purge else []))

    def _compose(self, deployment: Deployment, *args: str) -> None:
        files = [arg for path in deployment.compose_files() for arg in ("-f", path)]
        subprocess.run([*self.docker, "compose", "-p", deployment.project, "--project-directory", str(deployment.dir),
                        "--env-file", str(deployment.dir / ".env"), *files, *args], check=True)
