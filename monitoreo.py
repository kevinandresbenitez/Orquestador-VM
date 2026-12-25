import logging
import os

from dotenv import load_dotenv
from proxmoxer.core import ResourceException
from requests.exceptions import RequestException

logger = logging.getLogger(__name__)


def obtener_metricas_instancias(proxmox, nodo, prefijo="Instancia-"):
    """
    Consulta el uso de CPU de las VMs activas cuyo nombre inicia con el prefijo por defecto (Instancia-).
    El prefijo se usa para separar las VMs instancias de las que no lo son.
    Devuelve una tupla: (metricas_validas, vms_excluidas)
    Las metricas validas son de las MVs activas y encendidas mientras que las exluidas son de las MVs apagadas.
    """
    metricas = {}
    excluidas = []

    try:
        vms = proxmox.nodes(nodo).qemu.get()
    except (ResourceException, RequestException) as e:
        logger.error("Error al listar las VMs del nodo %s: %s", nodo, e)
        return metricas, excluidas

    for vm in vms:
        nombre = vm.get("name", "")
        vmid = vm.get("vmid")

        if not nombre.startswith(prefijo):
            continue

        if vm.get("status") != "running":
            logger.warning(
                "VM %s (%s) omitida (estado: %s)", vmid, nombre, vm.get("status")
            )
            excluidas.append(vmid)
            continue

        cpu_porcentaje = round(vm.get("cpu", 0.0) * 100, 2)
        metricas[vmid] = cpu_porcentaje

    return metricas, excluidas


def calcular_promedio_cpu(metricas):
    """
    Calcula el promedio de CPU a partir de las métricas.
    Devuelve None si no hay instancias válidas en este ciclo.
    """
    if not metricas:
        return None
    return round(sum(metricas.values()) / len(metricas), 2)


if __name__ == "__main__":
    from proxmox_api import obtener_instancia_proxmox

    load_dotenv()
    nodo = os.getenv("PROXMOX_NODE", "pve")

    proxmox = obtener_instancia_proxmox()

    metricas, excluidas = obtener_metricas_instancias(proxmox, nodo)
    promedio = calcular_promedio_cpu(metricas)

    print("Métricas (ID:CPU %):", metricas)
    print("Excluidas:", excluidas)
    print("Promedio CPU: %s", promedio,"%")
