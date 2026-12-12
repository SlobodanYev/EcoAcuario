"""ServicioEcoAcuario: coordina adquisición, registro, control de salidas y alertas.

Un candado evita que una orden manual y la evaluación periódica usen estados distintos.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from nucleo import (KIT, MAXIMOS_KIT, PERIODO_S, RANGOS, UNIDADES, Configuracion, Controlador, Medicion,
                    amoniaco_libre, nivel_y_distancia)

NOMBRES = {'ph': 'pH', 'temperatura': 'Temperatura', 'nivel': 'Nivel', 'caudal': 'Caudal', 'luz': 'Luz',
           'amonio': 'Amonio', 'nitrito': 'Nitrito', 'nitrato': 'Nitrato', 'amoniaco_libre': 'Amoníaco libre'}
VIGILANCIA_S = 60      # con la bomba encendida, el caudal se revisa cada minuto
ACCIONES = {
    'caudal: sin circulación': 'Revisar la bomba, la manguera y la rejilla de entrada; luego volver a encender la bomba.',
    'amonio: sobre el máximo': 'Reducir la alimentación, hacer un recambio parcial de agua y revisar el biofiltro.',
    'nitrito: sobre el máximo': 'Reducir la alimentación, hacer un recambio parcial de agua y revisar el biofiltro.',
    'nitrato: sobre el máximo': 'Hacer un recambio parcial de agua o aumentar las plantas del cultivo.',
    'nivel: fuera del intervalo': 'Revisar fugas, el retorno del agua y el montaje del sensor.',
    'nivel: dato no válido o vencido': 'Revisar el sensor ultrasónico y su cable.',
    'temperatura: fuera del intervalo': 'Revisar el calefactor y la temperatura del recipiente.',
    'temperatura: dato no válido o vencido': 'Revisar el sensor DHT11 y su cable (D3).',
    'ph: fuera del intervalo': 'Revisar el agua manualmente; el sistema no dosifica pH.',
    'ph: dato no válido o vencido': 'Revisar la sonda de pH, el módulo en A1 y la calibración.',
}


def ahora():
    return datetime.now(timezone.utc)


def numero(valor):
    return f'{valor:g}'.replace('.', ',')


class ServicioEcoAcuario:
    def __init__(self, banco, repositorio, periodo_s=PERIODO_S, reloj=ahora):
        self.banco, self.repo, self.periodo_s, self.reloj = banco, repositorio, periodo_s, reloj
        self.temperatura_en_agua = getattr(banco, 'temperatura_en_agua', False)
        self.vigilancia_s = VIGILANCIA_S
        self.candado = threading.RLock()
        self.controlador = Controlador(repositorio.cargar_configuracion() or Configuracion())
        self.lecturas = repositorio.ultimas()
        self.control_listo = False                  # Las lecturas guardadas solo se muestran al iniciar.
        self._referencia_nivel = None
        self.aplicado = None
        self.falla_registro = None
        self._parar, self._hilo = threading.Event(), None
        self.evaluar('inicio')
        self._registrar(self.repo.evento, self.reloj(), 'inicio',
                        'Servicio iniciado con las salidas apagadas. El control espera una lectura nueva.')

    def _para_control(self):
        """Lecturas que pueden decidir las salidas: ninguna hasta la primera adquisición tras iniciar."""
        return self.lecturas if self.control_listo else {}

    def _registrar(self, funcion, *args):
        """Registra en SQLite y comunica los fallos de escritura (CU-01, flujo 6a)."""
        try:
            funcion(*args)
        except sqlite3.Error as error:
            self.falla_registro = {'instante': self.reloj().isoformat(), 'motivo': str(error)}

    # ---------- CU-01: registrar mediciones ----------
    def medir(self, origen='temporizador'):
        with self.candado:
            instante = self.reloj()
            self.falla_registro = None
            self._referencia_nivel = None
            nivel = self._leer('nivel', instante, self._nivel)
            inicio = time.perf_counter()
            deteccion = self.reloj()
            if self.controlador.bloqueo_nivel(nivel.valor if nivel.vigente(deteccion) else None):
                # El nivel basta para cortar ambas salidas, aun si los otros sensores tardan.
                estado = self.controlador.evaluar({'nivel': nivel}, deteccion)
                self._aplicar_salidas(estado, origen, inicio)
            nuevas = {'nivel': nivel,
                      'temperatura': self._leer('temperatura', instante, self.banco.temperatura),
                      'ph': self._leer('ph', instante, self.banco.ph)}
            for variable, funcion in self._opcionales().items():      # luz y caudal, si están conectados
                nuevas[variable] = self._leer(variable, self.reloj(), funcion)
            self.lecturas.update(nuevas)
            self.control_listo = True
            estado = self.evaluar(origen)
            self._registrar(self.repo.guardar_mediciones, nuevas.values())
            if origen != 'temporizador':
                self._registrar(self.repo.evento, instante, 'medición', f'Lectura solicitada ({origen})')
            return estado

    def _opcionales(self):
        return getattr(self.banco, 'opcionales', dict)()

    def vigilar_caudal(self):
        """Con la bomba encendida, comprueba cada minuto que el agua circule (RF-14)."""
        funcion = self._opcionales().get('caudal')
        with self.candado:
            if funcion is None or not (self.aplicado and self.aplicado[0]):
                return None
            m = self._leer('caudal', self.reloj(), funcion)
            self.lecturas['caudal'] = m
            estado = self.evaluar('caudal')
            self._registrar(self.repo.guardar, m)
            return estado

    def registrar_calidad(self, datos):
        """Registra una prueba de amonio, nitrito y nitrato hecha con el kit y calcula el amoníaco libre (RF-13)."""
        extra = set(datos) - set(KIT) - {'temperatura_agua'}
        if extra:
            raise ValueError('Campos no reconocidos: ' + ', '.join(sorted(extra)))
        with self.candado:
            instante = self.reloj()
            nuevas = {}
            for variable in KIT:
                if variable not in datos:
                    raise ValueError('Falta el valor de ' + NOMBRES[variable].lower())
                m = Medicion.recibir(variable, datos[variable], instante)
                if not m.valida:
                    raise ValueError(NOMBRES[variable] + ' fuera del rango del kit')
                nuevas[variable] = m
            t_agua = datos.get('temperatura_agua')
            if t_agua is not None:
                t = Medicion.recibir('temperatura', t_agua, instante)
                if not t.valida:
                    raise ValueError('Temperatura del agua no válida')
                temperatura, origen = t.valor, 'termómetro en el agua'
            else:
                m = self._para_control().get('temperatura') if self.temperatura_en_agua else None
                temperatura = m.valor if m and m.vigente(instante) else None
                origen = 'sensor de temperatura' if temperatura is not None else None
            ph = self.lecturas.get('ph')
            resultado = {'temperatura': temperatura, 'origen_temperatura': origen,
                         'ph': ph.valor if ph and ph.vigente(instante) else None}
            if resultado['ph'] is not None and temperatura is not None:
                nh3, fraccion = amoniaco_libre(nuevas['amonio'].valor, resultado['ph'], temperatura)
                nuevas['amoniaco_libre'] = Medicion.recibir('amoniaco_libre', nh3, instante)
                resultado.update(amoniaco_libre=round(nh3, 3), fraccion_toxica=round(fraccion, 4))
            else:
                nuevas['amoniaco_libre'] = Medicion.error(
                    'amoniaco_libre', instante, 'Se necesitan pH vigente y temperatura del agua para calcular el amoníaco libre')
            self.lecturas.update(nuevas)
            self._registrar(self.repo.guardar_mediciones, nuevas.values())
            self._registrar(self.repo.evento, instante, 'calidad',
                            'Prueba del kit: amonio {}, nitrito {} y nitrato {} mg/L'.format(
                                *(numero(nuevas[v].valor) for v in KIT)))
            self.evaluar('calidad')
            return resultado

    def _nivel(self):
        altura = self.controlador.config.altura_sensor
        nivel, distancia = nivel_y_distancia(self.banco.distancias(), altura)
        self._referencia_nivel = {'distancia_cm': distancia, 'altura_ref_cm': altura}
        return nivel

    @staticmethod
    def _leer(variable, instante, funcion):
        try:
            return Medicion.recibir(variable, funcion(), instante)
        except Exception as error:               # la lectura fallida se registra con su motivo
            return Medicion.error(variable, instante, str(error) or type(error).__name__)

    # ---------- CU-06 y CU-05: evaluar, aplicar salidas y actualizar alertas ----------
    def evaluar(self, origen='temporizador'):
        with self.candado:
            inicio, instante = time.perf_counter(), self.reloj()
            estado = self.controlador.evaluar(self._para_control(), instante)
            self._aplicar_salidas(estado, origen, inicio)
            if origen != 'inicio':                  # al iniciar aún no hay lecturas nuevas
                self._registrar(self._actualizar_alertas, estado.alertas, instante)
            return estado

    def _aplicar_salidas(self, estado, origen, inicio):
        salidas = (estado.bomba, estado.calefactor)
        if salidas == self.aplicado:
            return
        bomba_antes = bool(self.aplicado and self.aplicado[0])
        self.aplicado = None  # Si falla una escritura, la próxima evaluación debe reintentarla.
        self.banco.salidas(*salidas)
        self.aplicado = salidas
        if salidas[0] and not bomba_antes:         # desde aquí se cuenta el arranque para el caudal
            self.controlador.bomba_desde = self.reloj()
        elif not salidas[0]:
            self.controlador.bomba_desde = None
        ms = (time.perf_counter() - inicio) * 1000
        self._registrar(self.repo.evento, self.reloj(), 'salidas',
                        f'Bomba {"encendida" if estado.bomba else "apagada"}, '
                        f'calefactor {"encendido" if estado.calefactor else "apagado"} '
                        f'({origen}; aplicado en {ms:.0f} ms)')

    def _actualizar_alertas(self, causas, instante):
        activas = self.repo.alertas_activas()
        for clave in causas:
            anterior = activas.get(clave)
            detalle = self._detalle(clave)
            # Antes de los dos puntos se distingue «bajo el mínimo» de «sobre el máximo».
            if anterior is None or anterior.detalle.partition(':')[0] != detalle.partition(':')[0]:
                self.repo.abrir_alerta(clave, detalle, instante, anterior)
        for clave, alerta in activas.items():
            if clave not in causas:
                self.repo.cerrar_alerta(alerta, instante)

    def _detalle(self, clave):
        variable, cfg = clave.split(':')[0], self.controlador.config
        m = self.lecturas.get(variable)
        if clave == 'caudal: sin circulación':
            valor = numero(m.valor) if m and m.valida else 'sin lectura'
            return f'Bomba sin circulación: {valor} L/min (mínimo {numero(cfg.caudal_min)} L/min)'
        if variable in KIT:
            texto = f'{NOMBRES[variable]} sobre el máximo: {numero(m.valor)} mg/L (máximo {numero(MAXIMOS_KIT[variable])} mg/L)'
            libre = self.lecturas.get('amoniaco_libre')
            if variable == 'amonio' and libre is not None and libre.valida:
                texto += f'; amoníaco libre {numero(libre.valor)} mg/L'
            return texto
        if 'vencido' in clave:
            return f'{NOMBRES[variable]} sin dato vigente: ' + (m.motivo if m and m.motivo else 'sin lectura reciente')
        bajo, alto = {'nivel': (cfg.nivel_min, cfg.nivel_max), 'ph': (cfg.ph_min, cfg.ph_max),
                      'temperatura': (cfg.temp_min, cfg.temp_max)}[variable]
        lado = 'bajo el mínimo' if m.valor < bajo else 'sobre el máximo'
        unidad = (' ' + UNIDADES[variable]) if UNIDADES[variable] else ''
        return f'{NOMBRES[variable]} {lado}: {numero(m.valor)}{unidad} (intervalo {numero(bajo)}–{numero(alto)}{unidad})'

    # ---------- CU-04: configurar límites ----------
    def configurar(self, datos):
        with self.candado:
            instante = self.reloj()
            try:
                actual = asdict(self.controlador.config)
                extra = set(datos) - set(actual)
                if extra:
                    raise ValueError('Campos no reconocidos: ' + ', '.join(sorted(extra)))
                nueva = Configuracion(**dict(actual, **datos)).validar()
                self.repo.guardar_configuracion(nueva, instante)
            except (TypeError, ValueError, sqlite3.Error) as error:
                self._registrar(self.repo.evento, instante, 'configuración', f'Rechazada: {error}')
                return False, str(error)
            if nueva.altura_sensor != self.controlador.config.altura_sensor:
                self._referencia_nivel = None
                self.lecturas['nivel'] = Medicion.error('nivel', instante, 'Altura H modificada. Solicite una lectura nueva.')
            self.controlador.configurar(nueva)
            self.evaluar('configuración')
            return True, 'Configuración guardada y aplicada'

    # ---------- CU-06: órdenes del usuario ----------
    def ordenar(self, salida, encender):
        with self.candado:
            instante = self.reloj()
            aceptada, motivo = self.controlador.ordenar(salida, encender, self._para_control(), instante)
            self.evaluar('orden')
            self._registrar(self.repo.evento, instante, 'orden', f'{salida} {"encender" if encender else "apagar"}: {motivo}')
            return aceptada, motivo

    def cambiar_modo(self, automatico):
        with self.candado:
            instante = self.reloj()
            self.controlador.cambiar_modo(automatico, self._para_control(), instante)
            self.evaluar('modo')
            self._registrar(self.repo.evento, instante, 'modo', 'Calefactor en modo ' + ('automático' if automatico else 'manual'))

    # ---------- CU-02, CU-03 y CU-05: consultas ----------
    def estado(self):
        with self.candado:
            instante, est, c = self.reloj(), self.controlador.estado, self.controlador
            lecturas = {}
            for variable in RANGOS:
                m = self.lecturas.get(variable)
                lecturas[variable] = None if m is None else {
                    'valor': m.valor, 'instante': m.instante.isoformat(), 'valida': m.valida,
                    'vigente': m.vigente(instante), 'motivo': m.motivo, 'unidad': UNIDADES[variable]}
            nivel = lecturas['nivel']
            if nivel and nivel['vigente'] and self._referencia_nivel is not None:
                nivel.update(self._referencia_nivel)
                if c.config.altura_lleno is not None:
                    nivel['llenado_pct'] = 100 * nivel['valor'] / c.config.altura_lleno
            temperatura = lecturas['temperatura']
            if temperatura is not None and self.control_listo:
                temperatura['medio'] = 'agua' if self.temperatura_en_agua else 'aire'
            try:
                alertas = [self._alerta(a) for a in self.repo.alertas_activas().values()]
            except sqlite3.Error as error:
                alertas, self.falla_registro = [], {'instante': instante.isoformat(), 'motivo': str(error)}
            return {'servidor': instante.isoformat(), 'periodo_s': self.periodo_s, 'lecturas': lecturas,
                    'salidas': {'bomba': est.bomba, 'calefactor': est.calefactor, 'automatico': c.automatico,
                                'bloqueo_bomba': est.bloqueo_bomba, 'bloqueo_calefactor': est.bloqueo_calefactor},
                    'alertas': alertas, 'falla_registro': self.falla_registro,
                    'sensores_agregados': sorted(self._opcionales()), 'maximos_kit': MAXIMOS_KIT,
                    'configuracion': asdict(c.config)}

    def historial(self, variable, horas=24):
        if variable not in RANGOS:
            raise ValueError('Variable no reconocida')
        if isinstance(horas, bool) or not isinstance(horas, (int, float)) or not 0 < horas <= 744:
            raise ValueError('Período no válido')
        desde = self.reloj() - timedelta(hours=horas)
        return {'variable': variable, 'unidad': UNIDADES[variable], 'horas': horas,
                'registros': self.repo.historial(variable, desde), 'eventos': self.repo.eventos(15)}

    def alertas(self):
        return {'activas': [self._alerta(a) for a in self.repo.alertas_activas().values()],
                'recientes': [self._alerta(a) for a in self.repo.alertas_recientes()],
                'eventos': self.repo.eventos(20)}

    @staticmethod
    def _alerta(a):
        return {'clave': a.clave, 'variable': a.variable, 'detalle': a.detalle, 'accion': ACCIONES.get(a.clave, ''),
                'inicio': a.inicio.isoformat(), 'fin': a.fin.isoformat() if a.fin else None, 'activa': a.activa}

    # ---------- temporizador: lectura y control cada período ----------
    def iniciar(self):
        def ciclo():
            while not self._parar.is_set():
                siguiente = time.monotonic() + self.periodo_s
                try:
                    self.medir('temporizador')
                except Exception as error:          # una falla no detiene el ciclo de 15 min
                    try:
                        self.repo.evento(self.reloj(), 'error', f'Ciclo de lectura: {error}')
                    except Exception:
                        pass
                while not self._parar.is_set():     # entre ciclos, vigilancia del caudal cada minuto
                    restante = siguiente - time.monotonic()
                    if restante <= 0:
                        break
                    self._parar.wait(min(restante, self.vigilancia_s))
                    if not self._parar.is_set() and time.monotonic() < siguiente:
                        try:
                            self.vigilar_caudal()
                        except Exception:
                            pass
        self._hilo = threading.Thread(target=ciclo, name='ciclo-ecoacuario', daemon=True)
        self._hilo.start()

    def detener(self):
        self._parar.set()
        if self._hilo:
            self._hilo.join(timeout=10)
        with self.candado:
            self.banco.salidas(False, False)
            self.aplicado = (False, False)
            self._registrar(self.repo.evento, self.reloj(), 'fin', 'Servicio detenido con las salidas apagadas')
