import os
from dotenv import load_dotenv

from proxmox_api import obtener_cliente_proxmox
from monitoreo import obtener_metricas_vms, calcular_promedio_cpu

load_dotenv()

nodo = os.getenv("PROXMOX_NODE", "pve")
vms = [int(x) for x in os.getenv("VMS_OBJETIVO", "").split(",") if x.strip()]

proxmox = obtener_cliente_proxmox()

metricas, excluidas = obtener_metricas_vms(proxmox, nodo, vms)
promedio = calcular_promedio_cpu(metricas)

print("Métricas:", metricas)
print("Excluidas:", excluidas)
print("Promedio CPU:", promedio)
