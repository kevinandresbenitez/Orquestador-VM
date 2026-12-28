import os

from dotenv import load_dotenv

from monitoreo import calcular_promedio_cpu, obtener_metricas_vms
from proxmox_api import obtener_instancia_proxmox

load_dotenv()

# Acá cargamos las variables de entorno principales para la ejecución del orquestador
nodo = os.getenv("PROXMOX_NODE", "pve")
vms_objetivo_crudo = os.getenv("VMS_OBJETIVO", "")

# Acá obtenemos la lista de VMs objetivo a partir del archivo de configuración
vms = [int(x) for x in vms_objetivo_crudo.split(",") if x.strip()]

proxmox = obtener_instancia_proxmox()

# Acá recolectamos las métricas y calculamos el promedio de carga actual
metricas, excluidas = obtener_metricas_vms(proxmox, nodo, vms)
promedio = calcular_promedio_cpu(metricas)

print("Métricas:", metricas)
print("Excluidas:", excluidas)
print("Promedio CPU:", promedio)
