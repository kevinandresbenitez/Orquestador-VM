import logging
import os

from dotenv import load_dotenv
from proxmoxer.core import ResourceException
from requests.exceptions import RequestException

logger = logging.getLogger(__name__)


# ----- Recolección de Métricas -----

def obtener_metricas_vms(proxmox, nodo, vms_objetivo=None, prefijo="Instancia-"):
    """
    Consulta el uso de CPU de las VMs activas.
    Si se especifica `vms_objetivo`, filtra por esa lista de VMIDs.
    Si no se especifica `vms_objetivo`, filtra por aquellas cuyo nombre inicia con `prefijo`.
    Devuelve una tupla: (metricas_validas, vms_excluidas).
    """
    metricas = {}
    excluidas = []

    # Acá obtenemos la lista de todas las VMs del nodo especificado en Proxmox
    try:
        vms = proxmox.nodes(nodo).qemu.get()
    except (ResourceException, RequestException) as e:
        logger.error("Error al listar las VMs del nodo %s: %s", nodo, e)
        return metricas, excluidas

    # Acá filtramos y procesamos las métricas de las instancias correspondientes
    for vm in vms:
        nombre = vm.get("name", "")
        vmid = vm.get("vmid")

        if vms_objetivo:
            corresponde_evaluar = vmid in vms_objetivo
        else:
            corresponde_evaluar = nombre.startswith(prefijo)

        if not corresponde_evaluar:
            continue

        esta_ejecutando = vm.get("status") == "running"
        if not esta_ejecutando:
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
    Calcula el promedio de uso de CPU a partir del diccionario de métricas.
    Devuelve None si no hay métricas válidas.
    """
    sin_metricas = not metricas
    if sin_metricas:
        return None

    suma_cpu = sum(metricas.values())
    cantidad_vms = len(metricas)
    promedio = suma_cpu / cantidad_vms

    return round(promedio, 2)


if __name__ == "__main__":
    from proxmox_api import obtener_instancia_proxmox

    load_dotenv()
    nodo = os.getenv("PROXMOX_NODE", "pve")

    proxmox = obtener_instancia_proxmox()

    metricas, excluidas = obtener_metricas_vms(proxmox, nodo)
    promedio = calcular_promedio_cpu(metricas)

    print("Métricas (ID:CPU %):", metricas)
    print("Excluidas:", excluidas)
    print(f"Promedio CPU: {promedio}%")
