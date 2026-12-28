import logging
import os
import socket
import time

import requests
from dotenv import load_dotenv
from proxmoxer.core import ResourceException
from requests.exceptions import RequestException

logger = logging.getLogger(__name__)


# ----- Utilidades -----


def obtener_instancias_existentes(proxmox, nodo, prefijo="Instancia-"):
    """
    Lista las VMs cuyo nombre inicia con `prefijo`.
    Devuelve una lista de diccionarios ordenada por vmid ascendente.
    """
    try:
        vms = proxmox.nodes(nodo).qemu.get()
    except (ResourceException, RequestException) as e:
        logger.error("Error al listar las VMs del nodo %s: %s", nodo, e)
        return []

    instancias = [
        {
            "vmid": vm["vmid"],
            "name": vm.get("name", ""),
            "status": vm.get("status", "unknown"),
        }
        for vm in vms
        if vm.get("name", "").startswith(prefijo)
    ]
    return sorted(instancias, key=lambda x: x["vmid"])


def obtener_siguiente_vmid(proxmox, nodo, base=101):
    """
    Devuelve el próximo vmid libre mayor al nodo base.
    """
    try:
        vms = proxmox.nodes(nodo).qemu.get()
        ids_usados = {vm["vmid"] for vm in vms}
    except (ResourceException, RequestException) as e:
        logger.error("Error al obtener VMIDs en uso en %s: %s", nodo, e)
        return None

    candidato = base
    while candidato in ids_usados:
        candidato += 1
    return candidato


def calcular_ip_instancia(numero, net_prefix, ip_base_octeto):
    """
    Calcula la IP estática según el número de instancia.
    """
    ultimo_octeto = ip_base_octeto + numero
    ip_calculada = f"{net_prefix}{ultimo_octeto}"
    return ip_calculada


def esperar_tarea_proxmox(proxmox, nodo, upid, timeout=120, intervalo=2):
    """
    Espera a que una tarea asíncrona (UPID) en Proxmox VE finalice.
    """
    inicio = time.time()
    while time.time() - inicio < timeout:
        try:
            estado = proxmox.nodes(nodo).tasks(upid).status.get()
            tarea_detenida = estado.get("status") == "stopped"

            if tarea_detenida:
                exit_status = estado.get("exitstatus")
                tarea_exitosa = exit_status == "OK"

                if tarea_exitosa:
                    return True

                logger.error("Tarea %s falló con estado: %s", upid, exit_status)
                return False

        except (ResourceException, RequestException) as e:
            logger.warning("Error consultando tarea %s: %s", upid, e)

        time.sleep(intervalo)

    logger.error("Timeout esperando la tarea %s (%s s)", upid, timeout)
    return False


# ----- Integración con HAProxy -----


def enviar_comando_haproxy(comando, socket_path):
    """
    Envía un comando al socket administrativo Unix de HAProxy y devuelve la respuesta.
    """
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            sock.connect(socket_path)
            sock.sendall(f"{comando}\n".encode())
            respuesta_bytes = sock.recv(4096)
            respuesta_decodificada = respuesta_bytes.decode(
                "utf-8", errors="ignore"
            ).strip()
            return respuesta_decodificada

    except OSError as e:
        logger.error("Error comunicando con socket HAProxy %s: %s", socket_path, e)
        return None


def registrar_en_haproxy(nombre_srv, ip, backend, socket_path, cfg_path):
    """
    Actualiza el servidor en memoria vía socket y agrega/actualiza la línea en disco.
    """
    srv = nombre_srv.lower()

    comando_add = f"add server {backend}/{srv} {ip}:80 check"
    resp_add = enviar_comando_haproxy(comando_add, socket_path)
    logger.info("HAProxy socket (add %s -> %s): %s", srv, ip, resp_add)

    comando_enable = f"enable server {backend}/{srv}"
    resp_enable = enviar_comando_haproxy(comando_enable, socket_path)
    logger.info("HAProxy socket (enable %s): %s", srv, resp_enable)

    _actualizar_cfg_disco(srv, ip, backend, activo=True, cfg_path=cfg_path)
    return True


def desregistrar_en_haproxy(nombre_srv, backend, socket_path, cfg_path):
    """
    Pone el servidor en mantenimiento vía socket y lo deshabilita en disco.
    """
    srv = nombre_srv.lower()

    comando_disable = f"disable server {backend}/{srv}"
    resp = enviar_comando_haproxy(comando_disable, socket_path)
    logger.info("HAProxy socket (disable %s): %s", srv, resp)

    _actualizar_cfg_disco(
        srv, ip=None, backend=backend, activo=False, cfg_path=cfg_path
    )
    return True


def eliminar_servidor_haproxy_socket(nombre_srv, backend, socket_path):
    """
    Elimina definitivamente el servidor del backend de HAProxy a través del socket.
    """
    srv = nombre_srv.lower()
    comando_del = f"del server {backend}/{srv}"
    resp = enviar_comando_haproxy(comando_del, socket_path)
    logger.info("HAProxy socket (del %s): %s", srv, resp)
    return True


def _actualizar_cfg_disco(nombre_srv, ip, backend, activo, cfg_path):
    """
    Persiste los cambios de configuración del servidor en el archivo haproxy.cfg.
    """
    archivo_existe = os.path.exists(cfg_path)
    if not archivo_existe:
        logger.warning("No se encontró %s para persistir en disco", cfg_path)
        return False

    try:
        with open(cfg_path, encoding="utf-8") as f:
            lineas = f.readlines()

        if activo:
            nueva_linea = (
                f"    server {nombre_srv} {ip}:80 check inter 2000ms fall 2 rise 2\n"
            )
            servidor_existe = any(f"server {nombre_srv} " in linea for linea in lineas)

            if servidor_existe:
                nuevas_lineas = [
                    nueva_linea if f"server {nombre_srv} " in linea else linea
                    for linea in lineas
                ]
            else:
                nuevas_lineas = []
                en_backend = False
                insertado = False
                for linea in lineas:
                    limpia = linea.strip()
                    es_encabezado_backend = limpia == f"backend {backend}"

                    if es_encabezado_backend:
                        en_backend = True
                        nuevas_lineas.append(linea)
                        continue

                    es_otro_bloque = en_backend and limpia.startswith(
                        ("frontend ", "backend ", "listen ")
                    )
                    if es_otro_bloque:
                        nuevas_lineas.append(nueva_linea)
                        insertado = True
                        en_backend = False

                    nuevas_lineas.append(linea)

                if en_backend and not insertado:
                    nuevas_lineas.append(nueva_linea)
        else:
            nuevas_lineas = [
                linea for linea in lineas if f"server {nombre_srv} " not in linea
            ]

        with open(cfg_path, "w", encoding="utf-8") as f:
            f.writelines(nuevas_lineas)

        logger.info("Archivo %s actualizado en disco para %s", cfg_path, nombre_srv)
        return True

    except OSError as e:
        logger.error("Error actualizando %s: %s", cfg_path, e)
        return False


# ----- Aprovisionamiento y Escalado en Proxmox Ve -----


def clonar_y_configurar_vm(proxmox, nodo, template_id, nuevo_vmid, nombre, ip, gateway):
    """
    Clona la plantilla base, configura red vía Cloud-Init y enciende la VM.
    """
    try:
        logger.info(
            "Clonando plantilla %s -> VM %s (%s)", template_id, nuevo_vmid, nombre
        )
        upid_clone = (
            proxmox.nodes(nodo)
            .qemu(template_id)
            .clone.post(
                newid=nuevo_vmid,
                name=nombre,
                full=1,
            )
        )
        clonacion_exitosa = esperar_tarea_proxmox(
            proxmox, nodo, upid_clone, timeout=180
        )
        if not clonacion_exitosa:
            return False

        logger.info("Configurando Cloud-Init para VM %s (IP: %s/24)", nuevo_vmid, ip)
        proxmox.nodes(nodo).qemu(nuevo_vmid).config.post(
            ipconfig0=f"ip={ip}/24,gw={gateway}",
        )

        logger.info("Encendiendo VM %s (%s)", nuevo_vmid, nombre)
        upid_start = proxmox.nodes(nodo).qemu(nuevo_vmid).status.start.post()
        inicio_exitoso = esperar_tarea_proxmox(proxmox, nodo, upid_start, timeout=60)

        return inicio_exitoso

    except (ResourceException, RequestException) as e:
        logger.error("Error al clonar/configurar VM %s: %s", nuevo_vmid, e)
        return False


def esperar_servicio_web(ip, puerto=80, ruta="/health", timeout=60, intervalo=2):
    """
    Espera a que la nueva instancia responda HTTP 200 OK en el endpoint de salud.
    """
    url = f"http://{ip}:{puerto}{ruta}"
    inicio = time.time()

    while time.time() - inicio < timeout:
        try:
            resp = requests.get(url, timeout=3)
            servicio_listo = resp.status_code == 200
            if servicio_listo:
                logger.info("Servicio web listo en %s", url)
                return True
        except RequestException:
            pass

        time.sleep(intervalo)

    logger.error("Timeout esperando servicio web en %s", url)
    return False


def escalar_arriba(
    proxmox,
    nodo,
    template_id,
    net_prefix,
    ip_base_octeto,
    gateway,
    haproxy_backend,
    haproxy_socket,
    haproxy_cfg,
    prefijo="Instancia-",
):
    """
    Orquesta el alta completa: reserva VMID, calcula IP, clona, espera /health y registra en HAProxy.
    """
    nuevo_vmid = obtener_siguiente_vmid(proxmox, nodo, base=101)
    if nuevo_vmid is None:
        logger.error("No se pudo determinar el siguiente VMID libre")
        return None

    numero = nuevo_vmid - 100
    nombre = f"{prefijo}{numero}"
    nueva_ip = calcular_ip_instancia(numero, net_prefix, ip_base_octeto)

    vm_lista = clonar_y_configurar_vm(
        proxmox, nodo, template_id, nuevo_vmid, nombre, nueva_ip, gateway
    )
    if not vm_lista:
        return None

    servicio_ok = esperar_servicio_web(nueva_ip)
    if not servicio_ok:
        logger.warning("VM %s arrancó pero /health no respondió a tiempo", nombre)
        return None

    registrar_en_haproxy(nombre, nueva_ip, haproxy_backend, haproxy_socket, haproxy_cfg)
    return {"vmid": nuevo_vmid, "name": nombre, "ip": nueva_ip}


# ----- Desaprovisionamiento y Liberación en Proxmox Ve -----


def seleccionar_vm_a_eliminar(proxmox, nodo, prefijo="Instancia-", vmid_protegido=101):
    """
    Política LIFO: elige la instancia con el vmid más alto, excluyendo `vmid_protegido`.
    """
    instancias = obtener_instancias_existentes(proxmox, nodo, prefijo)
    candidatas = [vm for vm in instancias if vm["vmid"] != vmid_protegido]

    sin_candidatas = not candidatas
    if sin_candidatas:
        return None

    vm_seleccionada = candidatas[-1]
    return vm_seleccionada


def apagar_y_eliminar_vm(proxmox, nodo, vmid):
    """
    Apaga la VM (si está encendida) y la elimina en Proxmox VE.
    """
    try:
        estado_actual = proxmox.nodes(nodo).qemu(vmid).status.current.get()
        estado_vm = estado_actual.get("status")
        esta_corriendo = estado_vm == "running"

        if esta_corriendo:
            logger.info("Apagando VM %s...", vmid)
            upid_stop = proxmox.nodes(nodo).qemu(vmid).status.stop.post()
            apagado_exitoso = esperar_tarea_proxmox(
                proxmox, nodo, upid_stop, timeout=60
            )
            if not apagado_exitoso:
                return False

        logger.info("Eliminando VM %s...", vmid)
        upid_del = proxmox.nodes(nodo).qemu(vmid).delete()
        eliminacion_exitosa = esperar_tarea_proxmox(proxmox, nodo, upid_del, timeout=60)

        return eliminacion_exitosa

    except (ResourceException, RequestException) as e:
        logger.error("Error al apagar/eliminar VM %s: %s", vmid, e)
        return False


def escalar_abajo(
    proxmox,
    nodo,
    haproxy_backend,
    haproxy_socket,
    haproxy_cfg,
    prefijo="Instancia-",
    tiempo_drenado=5,
):
    """
    Orquesta la baja completa: elige LIFO, saca de HAProxy, drena y elimina en Proxmox.
    """
    candidata = seleccionar_vm_a_eliminar(proxmox, nodo, prefijo)
    sin_candidata = candidata is None
    if sin_candidata:
        logger.info("No hay instancias candidatas para eliminar.")
        return False

    nombre_vm = candidata["name"]
    vmid_vm = candidata["vmid"]

    desregistrar_en_haproxy(nombre_vm, haproxy_backend, haproxy_socket, haproxy_cfg)

    logger.info("Esperando %s s para drenado de conexiones...", tiempo_drenado)
    time.sleep(tiempo_drenado)

    eliminar_servidor_haproxy_socket(nombre_vm, haproxy_backend, haproxy_socket)
    baja_exitosa = apagar_y_eliminar_vm(proxmox, nodo, vmid_vm)

    return baja_exitosa


if __name__ == "__main__":
    from proxmox_api import obtener_instancia_proxmox

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    load_dotenv()

    nodo = os.getenv("PROXMOX_NODE", "debian")
    template_id = int(os.getenv("TEMPLATE_ID", "9000"))
    net_prefix = os.getenv("NET_PREFIX", "10.10.10.")
    ip_base_octeto = int(os.getenv("IP_BASE_OCTETO", "10"))
    gateway = os.getenv("NET_GATEWAY", "10.10.10.1")
    haproxy_backend = os.getenv("HAPROXY_BACKEND", "backend_web")
    haproxy_socket = os.getenv("HAPROXY_SOCKET", "/run/haproxy/admin.sock")
    haproxy_cfg = os.getenv("HAPROXY_CFG", "/etc/haproxy/haproxy.cfg")

    proxmox = obtener_instancia_proxmox()

    instancias = obtener_instancias_existentes(proxmox, nodo)
    siguiente_vmid = obtener_siguiente_vmid(proxmox, nodo)

    siguiente_ip = None
    if siguiente_vmid is not None:
        siguiente_ip = calcular_ip_instancia(
            siguiente_vmid - 100, net_prefix, ip_base_octeto
        )

    print("--- Testeo de lectura ---")
    print("Instancias existentes:", instancias)
    print(f"Siguiente VMID libre: {siguiente_vmid}")
    print(f"IP calculada para esa VM: {siguiente_ip}")
    print("Candidata LIFO a eliminar:", seleccionar_vm_a_eliminar(proxmox, nodo))
    print(
        "Acceso al socket HAProxy:",
        bool(enviar_comando_haproxy("show info", haproxy_socket)),
    )

    print("\n--- Crear y registrar MV ---")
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
    print("Resultado :", resultado)

    if resultado:
        vmid = resultado["vmid"]
        ip = resultado["ip"]

        print("\n--- Evaluar estado ---")
        estado_actual = proxmox.nodes(nodo).qemu(vmid).status.current.get()
        estado_vm = (
            estado_actual.get("status")
            if isinstance(estado_actual, dict)
            else "unknown"
        )
        print(f"Estado en Proxmox (VM {vmid}): {estado_vm}")

        try:
            resp = requests.get(f"http://{ip}:80/health", timeout=5)
            print(
                f"Check /health ({ip}): HTTP {resp.status_code} - {resp.text.strip()}"
            )
        except requests.RequestException as e:
            print(f"Check /health ({ip}): error ({e})")

        print("Candidata LIFO:", seleccionar_vm_a_eliminar(proxmox, nodo))
        estado_haproxy = enviar_comando_haproxy(
            f"show servers state {haproxy_backend}", haproxy_socket
        )
        print("Estado en HAProxy:\n", estado_haproxy)

        input("\nPresiona Enter para continuar y eliminar la instancia de prueba...")

        print("\n--- Eliminar MV ---")
        eliminado = escalar_abajo(
            proxmox=proxmox,
            nodo=nodo,
            haproxy_backend=haproxy_backend,
            haproxy_socket=haproxy_socket,
            haproxy_cfg=haproxy_cfg,
        )
        print("Eliminado:", eliminado)
