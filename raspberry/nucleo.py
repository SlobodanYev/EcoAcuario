"""Reglas de EcoAcuario: mediciones, configuración, control de salidas y alertas.

No accede al hardware; recibe lecturas y devuelve el estado permitido.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from datetime import datetime
from statistics import median

RANGOS = {'ph': (0, 14), 'temperatura': (0, 60), 'nivel': (0, 100), 'caudal': (0, 30), 'luz': (0, 100),
          'amonio': (0, 10), 'nitrito': (0, 10), 'nitrato': (0, 500), 'amoniaco_libre': (0, 10)}
UNIDADES = {'ph': '', 'temperatura': '°C', 'nivel': 'cm', 'caudal': 'L/min', 'luz': '%',
            'amonio': 'mg/L', 'nitrito': 'mg/L', 'nitrato': 'mg/L', 'amoniaco_libre': 'mg/L'}
CONTROL = ('ph', 'temperatura', 'nivel')     # sin dato vigente generan alerta y bloqueos
KIT = ('amonio', 'nitrito', 'nitrato')       # análisis colorimétrico registrado en la app
MAXIMOS_KIT = {'amonio': 1.0, 'nitrito': 1.0, 'nitrato': 150.0}   # FAO: amonio y nitrito < 1 mg/L; nitrato 5-150
PERIODO_S = 900              # 15 min entre lecturas
VIGENCIA_S = 2 * PERIODO_S   # un dato vence tras dos períodos sin lectura nueva
VIGENCIA_KIT_S = 22 * 86400  # vigencia del registro manual en el prototipo
ARRANQUE_BOMBA_S = 10        # el caudal se evalúa desde 10 s después de encender la bomba


def vigencia(variable):
    return VIGENCIA_KIT_S if variable in KIT or variable == 'amoniaco_libre' else VIGENCIA_S


def amoniaco_libre(amonio_total, ph, temperatura_c):
    """Amoníaco no ionizado (NH3), la fracción tóxica del amonio total (Emerson et al., 1975)."""
    pka = 0.09018 + 2729.92 / (temperatura_c + 273.15)
    fraccion = 1 / (10 ** (pka - ph) + 1)
    return amonio_total * fraccion, fraccion


@dataclass(frozen=True)
class Medicion:
    variable: str
    valor: float | None
    instante: datetime
    valida: bool
    motivo: str = ''

    @classmethod
    def recibir(cls, variable, valor, instante):
        if variable not in RANGOS:
            raise ValueError('Variable no reconocida')
        if instante.tzinfo is None:
            raise ValueError('La fecha debe incluir zona horaria')
        minimo, maximo = RANGOS[variable]
        valida = (isinstance(valor, (int, float)) and not isinstance(valor, bool)
                  and math.isfinite(valor) and minimo <= valor <= maximo)
        if valida:
            return cls(variable, round(float(valor), 3 if variable == 'amoniaco_libre' else 2), instante, True)
        return cls(variable, None, instante, False, 'Lectura ausente o fuera del rango de validación')

    @classmethod
    def error(cls, variable, instante, motivo):
        return cls(variable, None, instante, False, motivo)

    def vigente(self, ahora):
        edad = (ahora - self.instante).total_seconds()
        return self.valida and 0 <= edad <= vigencia(self.variable)


def calcular_nivel(distancias_cm, altura_sensor_cm):
    """Devuelve la altura de agua a partir de las distancias del ultrasónico."""
    return nivel_y_distancia(distancias_cm, altura_sensor_cm)[0]


def nivel_y_distancia(distancias_cm, altura_sensor_cm):
    """Devuelve h y la mediana d del mismo ciclo."""
    if not math.isfinite(altura_sensor_cm) or altura_sensor_cm <= 2:
        raise ValueError('Altura de referencia no válida')
    validas = [float(x) for x in distancias_cm
               if isinstance(x, (int, float)) and not isinstance(x, bool)
               and math.isfinite(x) and 2 <= x <= 350]
    if len(validas) < 3:
        raise ValueError('Se requieren al menos tres distancias válidas')
    distancia = median(validas)
    nivel = altura_sensor_cm - distancia
    if not 0 <= nivel <= altura_sensor_cm - 2:
        raise ValueError('La distancia no corresponde al recipiente')
    return round(nivel, 2), distancia


@dataclass(frozen=True)
class Configuracion:
    ph_min: float = 6.5
    ph_max: float = 7.5
    temp_min: float = 22
    temp_max: float = 26
    calefactor_on: float = 23
    calefactor_off: float = 25
    nivel_min: float = 25
    nivel_max: float = 38
    altura_sensor: float = 45
    caudal_min: float = 1.0      # L/min con la bomba encendida
    altura_lleno: float | None = None  # centímetros desde el fondo hasta la marca de lleno

    def validar(self):
        valores = asdict(self)
        if self.altura_lleno is None:
            valores.pop('altura_lleno')
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
               for v in valores.values()):
            raise ValueError('Los límites deben ser números finitos')
        if not 0 <= self.ph_min < self.ph_max <= 14:
            raise ValueError('Intervalo de pH no válido')
        if not 0 <= self.temp_min < self.temp_max <= 60:
            raise ValueError('Intervalo de temperatura no válido')
        if not self.temp_min < self.calefactor_on < self.calefactor_off < self.temp_max:
            raise ValueError('Las consignas del calefactor deben quedar dentro del intervalo de alerta')
        if not 0 <= self.nivel_min < self.nivel_max < self.altura_sensor - 2:
            raise ValueError('Límites de nivel incompatibles con la altura del sensor')
        if self.altura_lleno is not None:
            tope = min(RANGOS['nivel'][1], self.altura_sensor - 2)
            if not 0.1 <= self.altura_lleno <= tope:
                tope_cm = f'{tope:g}'.replace('.', ',')
                raise ValueError(f'La altura al 100 % debe estar entre 0,1 y {tope_cm} cm')
        if not 0 < self.caudal_min <= 30:
            raise ValueError('El caudal mínimo debe estar entre 0 y 30 L/min')
        return self


@dataclass(frozen=True)
class EstadoControl:
    bomba: bool = False
    calefactor: bool = False
    bloqueo_bomba: str = ''
    bloqueo_calefactor: str = ''
    alertas: tuple[str, ...] = ()


@dataclass
class Alerta:
    clave: str                 # por ejemplo, 'nivel: fuera del intervalo'
    detalle: str
    inicio: datetime
    fin: datetime | None = None
    id: int | None = None

    @property
    def variable(self):
        return self.clave.split(':')[0]

    @property
    def activa(self):
        return self.fin is None


class Controlador:
    """Determina las salidas permitidas y las causas de alerta."""

    def __init__(self, configuracion=None):
        self.config = (configuracion or Configuracion()).validar()
        self.estado = EstadoControl()
        self.automatico = True
        self.solicitud_bomba = False
        self.solicitud_calefactor = False
        self.sin_circulacion = False     # la bomba estuvo encendida y el caudal no alcanzó el mínimo
        self.bomba_desde = None          # instante en que el servicio encendió la bomba

    def configurar(self, nueva):
        self.config = nueva.validar()

    def bloqueo_nivel(self, valor):
        if valor is None:
            return 'Nivel no válido o vencido'
        return 'Nivel bajo el mínimo' if valor < self.config.nivel_min else ''

    def evaluar(self, lecturas, ahora):
        cfg, alertas, actual = self.config, [], {}
        for variable in CONTROL:
            m = lecturas.get(variable)
            actual[variable] = m.valor if m and m.vigente(ahora) else None
            if actual[variable] is None:
                alertas.append(variable + ': dato no válido o vencido')
        nivel, temperatura, ph = actual['nivel'], actual['temperatura'], actual['ph']
        bloqueo_nivel = self.bloqueo_nivel(nivel)
        bloqueo_temp = ('Temperatura no válida o vencida' if temperatura is None else
                        'Temperatura en el límite superior' if temperatura >= cfg.temp_max else '')
        # Circulación: con la bomba encendida desde hace ARRANQUE_BOMBA_S, el caudal debe superar el mínimo.
        c = lecturas.get('caudal')
        if (self.estado.bomba and self.bomba_desde is not None and c is not None and c.vigente(ahora)
                and (c.instante - self.bomba_desde).total_seconds() >= ARRANQUE_BOMBA_S):
            self.sin_circulacion = c.valor < cfg.caudal_min
        if self.sin_circulacion:
            alertas.append('caudal: sin circulación')
        if bloqueo_nivel or self.sin_circulacion:
            self.solicitud_bomba = False
        if bloqueo_nivel or bloqueo_temp:
            self.solicitud_calefactor = False
        for variable in KIT:                           # pruebas del kit: amonio, nitrito y nitrato
            m = lecturas.get(variable)
            if m is not None and m.vigente(ahora) and m.valor > MAXIMOS_KIT[variable]:
                alertas.append(variable + ': sobre el máximo')
        if nivel is not None and not cfg.nivel_min <= nivel <= cfg.nivel_max:
            alertas.append('nivel: fuera del intervalo')
        if ph is not None and not cfg.ph_min <= ph <= cfg.ph_max:
            alertas.append('ph: fuera del intervalo')
        if temperatura is not None and not cfg.temp_min <= temperatura <= cfg.temp_max:
            alertas.append('temperatura: fuera del intervalo')
        calefactor = self.estado.calefactor
        if self.automatico and temperatura is not None:
            if temperatura <= cfg.calefactor_on:
                calefactor = True
            elif temperatura >= cfg.calefactor_off:
                calefactor = False
        elif not self.automatico:
            calefactor = self.solicitud_calefactor
        self.estado = EstadoControl(
            bomba=self.solicitud_bomba and not bloqueo_nivel,
            calefactor=calefactor and not (bloqueo_nivel or bloqueo_temp),
            bloqueo_bomba=bloqueo_nivel,
            bloqueo_calefactor=bloqueo_nivel or bloqueo_temp,
            alertas=tuple(alertas))
        return self.estado

    def cambiar_modo(self, automatico, lecturas, ahora):
        if type(automatico) is not bool:
            raise ValueError('Modo no válido')
        self.automatico = automatico
        self.solicitud_calefactor = False
        if not automatico:
            self.estado = EstadoControl(self.estado.bomba, False, self.estado.bloqueo_bomba,
                                        self.estado.bloqueo_calefactor, self.estado.alertas)
        return self.evaluar(lecturas, ahora)

    def ordenar(self, salida, encender, lecturas, ahora):
        if salida not in ('bomba', 'calefactor') or type(encender) is not bool:
            raise ValueError('Orden no válida')
        bloqueo = getattr(self.evaluar(lecturas, ahora), 'bloqueo_' + salida)
        if encender and bloqueo:
            return False, bloqueo
        if salida == 'calefactor' and encender and self.automatico:
            return False, 'Seleccione el modo manual para solicitar el encendido'
        if salida == 'bomba':
            self.solicitud_bomba = encender
            if encender:                   # el usuario revisó la bomba: el caudal se verifica de nuevo
                self.sin_circulacion = False
        else:
            self.automatico = False
            self.solicitud_calefactor = encender
        self.evaluar(lecturas, ahora)
        return True, 'Orden aceptada'
