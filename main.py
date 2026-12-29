import logging
import os
import time

from dotenv import load_dotenv

from actuador import escalar_abajo, escalar_arriba
from decision import ESCALAR_ABAJO, ESCALAR_ARRIBA, EvaluadorEscalado
from monitoreo import calcular_promedio_cpu, obtener_metricas_vms
from proxmox_api import obtener_instancia_proxmox

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main():
    load_dotenv()

    nodo = os.getenv("PROXMOX_NODE", "debian")
    intervalo_muestreo = int(os.getenv("INTERVALO_MUESTREO", "10"))

    template_id = int(os.getenv("TEMPLATE_ID", "9000"))
    net_prefix = os.getenv("NET_PREFIX", "10.10.10.")
    ip_base_octeto = int(os.getenv("IP_BASE_OCTETO", "10"))
    gateway = os.getenv("NET_GATEWAY", "10.10.10.1")

    haproxy_backend = os.getenv("HAPROXY_BACKEND", "instancias_web")
    haproxy_socket = os.getenv("HAPROXY_SOCKET", "/run/haproxy/admin.sock")
    haproxy_cfg = os.getenv("HAPROXY_CFG", "/etc/haproxy/haproxy.cfg")

    evaluador = EvaluadorEscalado(
        umbral_superior=float(os.getenv("UMBRAL_SUPERIOR", "70")),
        umbral_inferior=float(os.getenv("UMBRAL_INFERIOR", "30")),
        min_instancias=int(os.getenv("MIN_INSTANCIAS", "1")),
        max_instancias=int(os.getenv("MAX_INSTANCIAS", "4")),
        cooldown_segundos=int(os.getenv("COOLDOWN_SEGUNDOS", "60")),
        ciclos_confirmacion=int(os.getenv("CICLOS_CONFIRMACION", "2")),
    )

    proxmox = obtener_instancia_proxmox()
    logger.info(
        "Orquestador iniciado (nodo=%s, intervalo=%ss, min=%s, max=%s)",
        nodo,
        intervalo_muestreo,
        evaluador.min_instancias,
        evaluador.max_instancias,
    )

    try:
        while True:
            metricas, excluidas = obtener_metricas_vms(proxmox, nodo)
            promedio = calcular_promedio_cpu(metricas)
            cantidad_activas = len(metricas)

            logger.info(
                "Métricas: %s | Excluidas: %s | Promedio CPU: %s%% | Activas: %s",
                metricas,
                excluidas,
                promedio,
                cantidad_activas,
            )

            accion = evaluador.evaluar(promedio, cantidad_activas)

            if accion == ESCALAR_ARRIBA:
                logger.info("Decisión: %s", accion)
                resultado = escalar_arriba(
                    proxmox=proxmox,
                    nodo=nodo,
                    template_id=template_id,
                    net_prefix=net_prefix,
                    ip_base_octeto=ip_base_octeto,
                    gateway=gateway,
                    haproxy_backend=haproxy_backend,
                    haproxy_socket=haproxy_socket,
                    haproxy_cfg=haproxy_cfg,
                )
                if resultado:
                    evaluador.registrar_accion()

            elif accion == ESCALAR_ABAJO:
                logger.info("Decisión: %s", accion)
                eliminado = escalar_abajo(
                    proxmox=proxmox,
                    nodo=nodo,
                    haproxy_backend=haproxy_backend,
                    haproxy_socket=haproxy_socket,
                    haproxy_cfg=haproxy_cfg,
                )
                if eliminado:
                    evaluador.registrar_accion()

            time.sleep(intervalo_muestreo)

    except KeyboardInterrupt:
        logger.info("Orquestador detenido manualmente.")


if __name__ == "__main__":
    main()
