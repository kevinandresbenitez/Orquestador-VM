import logging
import time

logger = logging.getLogger(__name__)

MANTENER = "MANTENER"
ESCALAR_ARRIBA = "ESCALAR_ARRIBA"
ESCALAR_ABAJO = "ESCALAR_ABAJO"


class EvaluadorEscalado:
    def __init__(
        self,
        umbral_superior=70.0,
        umbral_inferior=30.0,
        min_instancias=1,
        max_instancias=4,
        cooldown_segundos=60,
        ciclos_confirmacion=2,
    ):
        self.umbral_superior = umbral_superior
        self.umbral_inferior = umbral_inferior
        self.min_instancias = min_instancias
        self.max_instancias = max_instancias
        self.cooldown_segundos = cooldown_segundos
        self.ciclos_confirmacion = ciclos_confirmacion

        self._contador_alto = 0
        self._contador_bajo = 0
        self._ultimo_escalado = 0.0

    def _en_cooldown(self):
        transcurrido = time.time() - self._ultimo_escalado
        return transcurrido < self.cooldown_segundos

    def evaluar(self, promedio_cpu, cantidad_instancias):
        if promedio_cpu is None:
            self._contador_alto = 0
            self._contador_bajo = 0
            return MANTENER

        if self._en_cooldown():
            restante = int(self.cooldown_segundos - (time.time() - self._ultimo_escalado))
            logger.info("En cooldown (%s s restantes). Se mantiene.", restante)
            return MANTENER

        if (
            promedio_cpu >= self.umbral_superior
            and cantidad_instancias < self.max_instancias
        ):
            self._contador_alto += 1
            self._contador_bajo = 0
            logger.info(
                "CPU alta (%.2f%% >= %.2f%%) - ciclo %s/%s",
                promedio_cpu,
                self.umbral_superior,
                self._contador_alto,
                self.ciclos_confirmacion,
            )
            if self._contador_alto >= self.ciclos_confirmacion:
                return ESCALAR_ARRIBA
            return MANTENER

        if (
            promedio_cpu <= self.umbral_inferior
            and cantidad_instancias > self.min_instancias
        ):
            self._contador_bajo += 1
            self._contador_alto = 0
            logger.info(
                "CPU baja (%.2f%% <= %.2f%%) - ciclo %s/%s",
                promedio_cpu,
                self.umbral_inferior,
                self._contador_bajo,
                self.ciclos_confirmacion,
            )
            if self._contador_bajo >= self.ciclos_confirmacion:
                return ESCALAR_ABAJO
            return MANTENER

        self._contador_alto = 0
        self._contador_bajo = 0
        return MANTENER

    def registrar_accion(self):
        self._ultimo_escalado = time.time()
        self._contador_alto = 0
        self._contador_bajo = 0
