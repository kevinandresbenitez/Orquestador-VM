import os

from dotenv import load_dotenv
from proxmoxer import ProxmoxAPI

load_dotenv()

_instancia_proxmox = None


def obtener_instancia_proxmox():
    """
    Devuelve la instancia singleton del cliente ProxmoxAPI utilizando variables de entorno.
    """
    global _instancia_proxmox

    # Acá inicializamos la conexión con Proxmox si aún no existe
    if _instancia_proxmox is None:
        _instancia_proxmox = ProxmoxAPI(
            os.getenv("PROXMOX_HOST"),
            user=os.getenv("PROXMOX_USER"),
            token_name=os.getenv("PROXMOX_TOKEN_NAME"),
            token_value=os.getenv("PROXMOX_TOKEN_VALUE"),
            verify_ssl=False,
        )

    return _instancia_proxmox


if __name__ == "__main__":
    proxmox = obtener_instancia_proxmox()
    version = proxmox.version.get()
    print("Conexión exitosa. Versión de Proxmox VE:", version)
