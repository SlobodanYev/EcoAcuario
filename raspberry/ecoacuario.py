#!/usr/bin/env python3
"""EcoAcuario: monitoreo y control del banco desde el celular.

  python3 ecoacuario.py                servidor con el banco real (Raspberry Pi)
  python3 ecoacuario.py --simulado     servidor con un banco simulado (computador)
  python3 ecoacuario.py prueba         diagnóstico de sensores y salidas
  python3 ecoacuario.py calibrar-ph 7  guarda el voltaje de la solución de pH 7 (o 6.86); luego, pH 4

En Thonny, los argumentos se escriben en Ver > Argumentos del programa.
"""
from __future__ import annotations

import argparse
import json
import socket
import time
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile

CARPETA = Path(__file__).resolve().parent
ARCHIVO_CONFIG = CARPETA / 'config.json'


def cargar_config():
    return json.loads(ARCHIVO_CONFIG.read_text(encoding='utf-8-sig'))    # tolera el BOM del Bloc de notas


def ip_local():
    """Dirección del equipo en la red Wi-Fi (no envía datos)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(('10.255.255.255', 1))
            return s.getsockname()[0]
        except OSError:
            return '127.0.0.1'


def servidor(cfg, simulado):
    from api import crear_app
    from hardware import BancoReal, BancoSimulado
    from repositorio import Repositorio
    from servicio import ServicioEcoAcuario
    ruta = CARPETA / cfg['base_datos']
    if simulado:
        ruta = ruta.with_name(ruta.stem + '_simulado' + ruta.suffix)
    with ExitStack() as recursos:
        repo = Repositorio(ruta)
        recursos.callback(repo.cerrar)
        banco = BancoSimulado() if simulado else BancoReal(cfg)
        recursos.callback(banco.cerrar)
        servicio = ServicioEcoAcuario(banco, repo, cfg['periodo_s'])
        recursos.callback(servicio.detener)
        servicio.iniciar()
        print(f'EcoAcuario en marcha{" (banco simulado)" if simulado else ""}.')
        print(f'Abra en el celular, conectado a la misma red Wi-Fi: http://{ip_local()}:{cfg["puerto_web"]}')
        crear_app(servicio, banco if simulado else None).run(host='0.0.0.0', port=cfg['puerto_web'], threaded=True)


def prueba(cfg):
    """Lee cada sensor, conmuta las salidas y guarda el resultado en resultados/."""
    from hardware import BancoReal
    from nucleo import calcular_nivel
    with ExitStack() as recursos:
        banco = BancoReal(cfg)
        recursos.callback(banco.cerrar)
        datos = {'fecha': datetime.now().astimezone().isoformat(), 'firmware': '.'.join(map(str, banco.grove.version))}
        print('GrovePi+ firmware', datos['firmware'])
        agregados = getattr(banco, 'opcionales', dict)()
        sensores = [('distancias_cm', banco.distancias), ('temperatura_C', banco.temperatura),
                    ('voltaje_ph_V', banco.voltaje_ph), ('ph', banco.ph)]
        if 'luz' in agregados:
            sensores.append(('luz_pct', agregados['luz']))
        if 'caudal' in agregados:            # con la bomba apagada debe marcar 0 L/min
            sensores.append(('caudal_L_min', agregados['caudal']))
        for nombre, funcion in sensores:
            try:
                datos[nombre] = funcion()
            except Exception as error:
                datos[nombre] = f'error: {error}'
            print(f'{nombre}: {datos[nombre]}')
        try:
            altura = input('Altura H del sensor al fondo, en cm (Enter para omitir): ').strip()
            if altura:
                datos['nivel_cm'] = calcular_nivel(datos['distancias_cm'], float(altura.replace(',', '.')))
                print('nivel_cm:', datos['nivel_cm'])
        except (ValueError, TypeError) as error:
            datos['nivel_cm'] = f'error: {error}'
        for nombre, args in (('relé de la bomba', (True, False)), ('LED del calefactor', (False, True))):
            print(f'Encendiendo {nombre} durante 2 s...')
            banco.salidas(*args)
            time.sleep(2)
            banco.salidas(False, False)
    carpeta = CARPETA / 'resultados'
    carpeta.mkdir(exist_ok=True)
    archivo = carpeta / f'prueba_{datetime.now():%Y%m%d_%H%M%S}.json'
    archivo.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Resultado guardado en', archivo)


def calibrar(cfg, valor):
    """Guarda el voltaje de una solución tampón: la neutra (pH 7 o 6,86) o la ácida (pH 4)."""
    from hardware import BancoReal, ph_desde_voltaje
    if valor is None or not (3 <= valor <= 5 or 6 <= valor <= 8):
        raise SystemExit('Indique el pH de la solución: 7 (o 6.86) para la neutra y 4 para la ácida')
    punto = '7' if valor >= 6 else '4'
    banco = BancoReal(cfg)
    try:
        input(f'Enjuague la sonda con agua destilada, sumérjala en la solución de pH {valor:g} y presione Enter...')
        print('Buscando una referencia estable durante un máximo de 120 s.')
        inicio = time.monotonic()
        siguiente = inicio
        lecturas, voltaje = [], None
        for _ in range(25):
            espera = siguiente - time.monotonic()
            if espera > 0:
                time.sleep(espera)
            comienzo = time.monotonic()
            if comienzo - inicio > 120:
                break
            siguiente = comienzo + 5
            lectura = banco.voltaje_ph(20)
            transcurrido = time.monotonic() - inicio
            if transcurrido > 120:
                break
            if not 0 <= lectura <= 5:
                raise SystemExit('Voltaje fuera del intervalo del convertidor. Se conserva la calibración anterior.')
            lecturas.append(lectura)
            ultimas = lecturas[-3:]
            print(f'  {transcurrido:3.0f} s   {lectura:.3f} V')
            if len(ultimas) == 3 and transcurrido >= 30 and round(max(ultimas) - min(ultimas), 9) <= 0.01:
                voltaje = round(mean(ultimas), 4)
                break
    finally:
        banco.cerrar()
    if voltaje is None:
        raise SystemExit('Voltaje inestable. Se conserva la calibración anterior. Revise la sonda y repita el punto.')
    nueva = cfg.copy()
    nueva['ph_v' + punto], nueva['ph_ref' + punto] = voltaje, valor
    completa = nueva.get('ph_v7') is not None and nueva.get('ph_v4') is not None
    if completa:
        try:
            ph_desde_voltaje(voltaje, nueva['ph_v7'], nueva['ph_v4'])
        except ValueError:
            raise SystemExit('Las referencias difieren menos de 0,05 V. Revise las soluciones y repita el punto. Se conserva la calibración anterior.')
    archivo = NamedTemporaryFile(mode='w', dir=ARCHIVO_CONFIG.parent, delete=False, encoding='utf-8')
    temporal = Path(archivo.name)
    try:
        with archivo:
            json.dump(nueva, archivo, indent=2)
        temporal.replace(ARCHIVO_CONFIG)
    finally:
        if temporal.exists():
            temporal.unlink()
    print(f'Voltaje estable. Solución de pH {valor:g}: {voltaje:.3f} V guardado en config.json')
    if completa:
        print('Calibración de dos puntos disponible. Compruébela con una referencia independiente.')


def main():
    p = argparse.ArgumentParser(description='EcoAcuario')
    p.add_argument('accion', nargs='?', default='servidor', choices=('servidor', 'prueba', 'calibrar-ph'))
    p.add_argument('ph', nargs='?', type=float)
    p.add_argument('--simulado', action='store_true', help='usa un banco simulado, sin hardware')
    args = p.parse_args()
    if args.simulado and args.accion != 'servidor':
        p.error('--simulado se usa con el servidor. El diagnóstico y la calibración requieren el banco real.')
    if args.ph is not None and args.accion != 'calibrar-ph':
        p.error('El valor de pH solo se usa con calibrar-ph.')
    cfg = cargar_config()
    if args.accion == 'prueba':
        prueba(cfg)
    elif args.accion == 'calibrar-ph':
        calibrar(cfg, args.ph)
    else:
        servidor(cfg, args.simulado)


if __name__ == '__main__':
    main()
