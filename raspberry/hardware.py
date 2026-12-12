"""Acceso a los sensores y salidas del banco a través del GrovePi+.

Ultrasónico en D8, DHT11 en D3, módulo de pH (PH-4502C) en A1, luz en A0, caudal (YF-S201) en D7,
relé de la bomba en D2 y LED del calefactor en D4.
BancoReal se usa en la Raspberry Pi; BancoSimulado permite probar en un computador.
El GrovePi+ se controla por I2C con los comandos publicados por Dexter Industries.
"""
from __future__ import annotations

import math
import random
import struct
import time
from pathlib import Path
from statistics import mean


class GrovePi:
    """Comandos del microcontrolador del GrovePi+ (dirección I2C 0x04, firmware 1.3 o superior)."""
    DIRECCION = 0x04
    ESCRIBIR, ANALOGICO, MODO, ULTRASONICO, VERSION, DHT = 2, 3, 5, 7, 8, 40
    INTERRUPCION, PULSOS = 6, 10     # conteo de pulsos en D2-D8 (firmware 1.4)

    def __init__(self, bus):
        self.bus = bus
        self.version = tuple(self._consultar(self.VERSION, 0, 3, espera=0.1, verificar=False))
        if self.version < (1, 3, 0):
            raise OSError('Firmware {} no compatible; se requiere 1.3 o superior'.format(self.version))

    def _enviar(self, comando, puerto=0, a=0, b=0):
        for _ in range(3):
            try:
                self.bus.write_i2c_block_data(self.DIRECCION, comando, [puerto, a, b])
                time.sleep(0.002)  # Tiempo de procesamiento entre órdenes consecutivas del GrovePi+.
                return
            except OSError:
                time.sleep(0.05)
        raise OSError('El GrovePi+ no recibe órdenes (revisar I2C, dirección 0x04)')

    def _leer_bytes(self, n):
        from smbus2 import i2c_msg
        mensaje = i2c_msg.read(self.DIRECCION, n)
        self.bus.i2c_rdwr(mensaje)
        return list(mensaje)

    def _consultar(self, comando, puerto, n, espera=0.05, verificar=True, a=0):
        """Envía el comando y lee n bytes; el primer byte de la respuesta repite el comando.
        Un primer byte 23 indica que el dato aún no está listo y 255, que el bus no respondió."""
        self._enviar(comando, puerto, a)
        time.sleep(espera)
        for _ in range(20):
            try:
                datos = self._leer_bytes(n + 1)
                if datos[0] == comando or (not verificar and datos[0] not in (23, 255)):
                    return datos[1:]
            except OSError:
                pass
            time.sleep(0.05)
        raise OSError('El GrovePi+ no respondió al comando {}'.format(comando))

    def salida(self, puerto):
        self._enviar(self.MODO, puerto, 1)

    def escribir(self, puerto, encendido):
        self._enviar(self.ESCRIBIR, puerto, 1 if encendido else 0)

    def analogico(self, puerto):
        """Cuenta del convertidor de 10 bits del GrovePi+ (0 a 1023)."""
        alto, bajo = self._consultar(self.ANALOGICO, puerto, 2)
        return alto * 256 + bajo

    def distancia_cm(self, puerto):
        alto, bajo = self._consultar(self.ULTRASONICO, puerto, 2, espera=0.06)
        return alto * 256 + bajo

    def contar_pulsos(self, puerto, periodo_ms=2000):
        """Activa el conteo de flancos de subida en un puerto digital, por períodos de periodo_ms."""
        parametros = (puerto & 0x0f) + (0 << 4) + (3 << 6)       # contar cambios, flanco de subida
        self._enviar(self.INTERRUPCION, parametros, periodo_ms >> 8, periodo_ms & 0xff)
        time.sleep(0.05)
        try:
            self._leer_bytes(1)                                   # confirmación del microcontrolador
        except OSError:
            pass

    def pulsos(self, puerto):
        """Pulsos contados en el último período (cuatro bytes, el menos significativo primero)."""
        b = self._consultar(self.PULSOS, puerto, 4)
        return b[0] + (b[1] << 8) + (b[2] << 16) + (b[3] << 24)

    def dht(self, puerto, tipo=0):
        """Temperatura (°C) y humedad (%) de un DHT11 (tipo 0) o DHT22 (tipo 1)."""
        datos = bytes(self._consultar(self.DHT, puerto, 8, espera=0.6, a=tipo))
        temperatura, humedad = struct.unpack('<ff', datos)
        if not (math.isfinite(temperatura) and math.isfinite(humedad) and 0 < humedad <= 100):
            raise ValueError('El DHT11 entregó una lectura no válida')
        return round(temperatura, 1), round(humedad, 1)


def voltaje_adc(cuenta, referencia=5.0):
    """Convierte la cuenta de 10 bits del GrovePi+ en voltios."""
    return cuenta * referencia / 1023


def luz_porcentaje(cuenta):
    """Luz relativa del Grove Light Sensor: 0 % oscuridad, 100 % máxima lectura del ADC."""
    return cuenta * 100 / 1023


def caudal_lmin(pulsos, periodo_s=2.0, hz_por_lmin=7.5):
    """YF-S201: la frecuencia en Hz es 7,5 veces el caudal en L/min (450 pulsos por litro)."""
    return pulsos / periodo_s / hz_por_lmin


def ph_desde_voltaje(v, v_ph7, v_ph4, ref7=7.0, ref4=4.0):
    """Recta de calibración por dos puntos: solución neutra (pH 7 o 6,86) y ácida (pH 4)."""
    if v_ph7 is None or v_ph4 is None or round(abs(v_ph7 - v_ph4), 9) < 0.05:
        raise ValueError('pH sin calibrar')
    return ref7 + (v - v_ph7) * (ref7 - ref4) / (v_ph7 - v_ph4)


def leer_ds18b20(carpeta='/sys/bus/w1/devices'):
    """Sonda sumergible DS18B20 por 1-Wire; opcional si se incorpora más adelante."""
    sondas = sorted(Path(carpeta).glob('28-*'))
    if not sondas:
        raise OSError('No se encontró la sonda DS18B20 (revisar 1-Wire y GPIO4)')
    archivo = sondas[0] / 'temperature'
    if archivo.exists():
        return int(archivo.read_text().strip()) / 1000
    lineas = (sondas[0] / 'w1_slave').read_text().splitlines()
    if len(lineas) < 2 or not lineas[0].strip().endswith('YES'):
        raise OSError('Lectura de la DS18B20 con error de CRC')
    return int(lineas[1].split('t=')[1]) / 1000


class BancoReal:
    """Sensores y salidas conectados al GrovePi+ de la Raspberry Pi."""

    def __init__(self, config):
        from smbus2 import SMBus
        self.cfg = config
        self.bus = SMBus(1)
        try:
            self.grove = GrovePi(self.bus)
            for puerto in (config['puerto_rele_bomba'], config['puerto_led_calefactor']):
                self.grove.salida(puerto)
                self.grove.escribir(puerto, False)
            if config.get('puerto_caudal') is not None:
                self.grove.contar_pulsos(config['puerto_caudal'], 2000)
        except BaseException:
            self.bus.close()
            raise

    def opcionales(self):
        """Sensores agregados que están conectados según config.json."""
        funciones = {}
        if self.cfg.get('puerto_luz') is not None:
            funciones['luz'] = self.luz
        if self.cfg.get('puerto_caudal') is not None:
            funciones['caudal'] = self.caudal
        return funciones

    def luz(self):
        cuentas = [self.grove.analogico(self.cfg['puerto_luz']) for _ in range(5)]
        return round(luz_porcentaje(mean(cuentas)), 1)

    def caudal(self):
        return round(caudal_lmin(self.grove.pulsos(self.cfg['puerto_caudal']), 2.0,
                                 self.cfg.get('pulsos_hz_por_lmin') or 7.5), 2)

    def distancias(self, intentos=5, pausa=0.25):
        valores = []
        for i in range(intentos):
            try:
                valores.append(self.grove.distancia_cm(self.cfg['puerto_ultrasonico']))
            except OSError:
                pass
            if i < intentos - 1:
                time.sleep(pausa)
        return valores

    @property
    def temperatura_en_agua(self):
        return self.cfg.get('sensor_temperatura') == 'ds18b20'

    def temperatura(self):
        if self.temperatura_en_agua:
            return leer_ds18b20()
        for intento in range(3):
            try:
                return self.grove.dht(self.cfg['puerto_dht'], self.cfg.get('tipo_dht', 0))[0]
            except (OSError, ValueError):
                if intento == 2:
                    raise
                time.sleep(2)  # El DHT11 necesita una pausa entre intentos.

    def voltaje_ph(self, muestras=10):
        valores = []
        for _ in range(muestras):
            valores.append(voltaje_adc(self.grove.analogico(self.cfg['puerto_ph'])))
            time.sleep(0.02)
        return mean(valores)

    def ph(self):
        c = self.cfg
        v7, v4 = c.get('ph_v7'), c.get('ph_v4')
        if v7 is None or v4 is None:
            raise ValueError('pH sin calibrar')
        return ph_desde_voltaje(self.voltaje_ph(), v7, v4,
                                c.get('ph_ref7') or 7.0, c.get('ph_ref4') or 4.0)

    def salidas(self, bomba, calefactor):
        try:
            self.grove.escribir(self.cfg['puerto_rele_bomba'], bomba)
        except OSError:
            self.grove.escribir(self.cfg['puerto_led_calefactor'], False)
            raise
        self.grove.escribir(self.cfg['puerto_led_calefactor'], calefactor)

    def cerrar(self):
        try:
            self.salidas(False, False)
        finally:
            self.bus.close()


class BancoSimulado:
    """Recipiente simulado para probar el software sin Raspberry Pi."""

    temperatura_en_agua = True

    def __init__(self, nivel=31.0, temperatura=23.4, ph=7.0, altura=45.0, ruido=0.0, luz=65.0, caudal=6.0):
        self.valores = {'nivel': nivel, 'temperatura': temperatura, 'ph': ph, 'luz': luz, 'caudal': caudal}
        self.altura, self.ruido = altura, ruido
        self.estado_salidas = (False, False)
        self.fallas = set()          # variables cuyo sensor debe fallar

    def _ruido(self, valor):
        return valor + random.uniform(-self.ruido, self.ruido)

    def distancias(self, intentos=5, pausa=0):
        if 'nivel' in self.fallas:
            return []
        return [round(self._ruido(self.altura - self.valores['nivel']), 1) for _ in range(intentos)]

    def temperatura(self):
        if 'temperatura' in self.fallas:
            raise OSError('Sin respuesta del DHT11 (simulado)')
        return round(self._ruido(self.valores['temperatura']), 2)

    def ph(self):
        if 'ph' in self.fallas:
            raise ValueError('pH sin calibrar (simulado)')
        return round(self._ruido(self.valores['ph']), 2)

    def opcionales(self):
        return {'luz': self.luz, 'caudal': self.caudal}

    def luz(self):
        if 'luz' in self.fallas:
            raise OSError('Sin respuesta del sensor de luz (simulado)')
        return round(self._ruido(self.valores['luz']), 1)

    def caudal(self):
        """Con la bomba apagada no hay caudal; 'caudal' en fallas simula una obstrucción."""
        if not self.estado_salidas[0] or 'caudal' in self.fallas:
            return 0.0
        return round(self._ruido(self.valores['caudal']), 2)

    def salidas(self, bomba, calefactor):
        self.estado_salidas = (bomba, calefactor)

    def cerrar(self):
        self.salidas(False, False)
