"""Registro local en SQLite: mediciones, configuración, alertas y eventos."""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict
from datetime import datetime

from nucleo import Alerta, Configuracion, Medicion

ESQUEMA = '''
CREATE TABLE IF NOT EXISTS mediciones (id INTEGER PRIMARY KEY, variable TEXT, valor REAL,
    instante TEXT, valida INTEGER, motivo TEXT);
CREATE TABLE IF NOT EXISTS eventos (id INTEGER PRIMARY KEY, instante TEXT, tipo TEXT, detalle TEXT);
CREATE TABLE IF NOT EXISTS alertas (id INTEGER PRIMARY KEY, clave TEXT, detalle TEXT, inicio TEXT, fin TEXT);
CREATE TABLE IF NOT EXISTS configuraciones (id INTEGER PRIMARY KEY, instante TEXT, datos TEXT);
CREATE INDEX IF NOT EXISTS idx_mediciones ON mediciones (variable, instante);
'''


class Repositorio:
    def __init__(self, ruta):
        self.db = sqlite3.connect(ruta, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.candado = threading.Lock()
        with self.candado:
            self.db.executescript(ESQUEMA)

    def _escribir(self, sql, datos=()):
        with self.candado, self.db:
            return self.db.execute(sql, datos).lastrowid

    def _leer(self, sql, datos=()):
        with self.candado:
            return self.db.execute(sql, datos).fetchall()

    # ---- mediciones (CU-01, CU-03) ----
    def guardar(self, m):
        self.guardar_mediciones((m,))

    def guardar_mediciones(self, mediciones):
        """Guarda juntas las lecturas de un ciclo o de una muestra manual."""
        filas = ((m.variable, m.valor, m.instante.isoformat(), int(m.valida), m.motivo) for m in mediciones)
        with self.candado, self.db:
            self.db.executemany(
                'INSERT INTO mediciones (variable, valor, instante, valida, motivo) VALUES (?,?,?,?,?)', filas)

    def ultimas(self):
        filas = self._leer('SELECT * FROM mediciones WHERE id IN (SELECT MAX(id) FROM mediciones GROUP BY variable)')
        return {f['variable']: Medicion(f['variable'], f['valor'], datetime.fromisoformat(f['instante']),
                                        bool(f['valida']), f['motivo']) for f in filas}

    def historial(self, variable, desde, limite=None):
        filas = self._leer('SELECT valor, instante, valida, motivo FROM mediciones WHERE variable=? AND instante>=? '
                           'ORDER BY instante DESC, id DESC LIMIT ?', (variable, desde.isoformat(), -1 if limite is None else limite))
        return [dict(dict(f), valida=bool(f['valida'])) for f in filas]

    # ---- eventos ----
    def evento(self, instante, tipo, detalle):
        self._escribir('INSERT INTO eventos (instante, tipo, detalle) VALUES (?,?,?)', (instante.isoformat(), tipo, detalle))

    def eventos(self, limite=30):
        return [dict(f) for f in self._leer('SELECT instante, tipo, detalle FROM eventos ORDER BY id DESC LIMIT ?', (limite,))]

    # ---- alertas (CU-05) ----
    def _alerta(self, f):
        return Alerta(f['clave'], f['detalle'], datetime.fromisoformat(f['inicio']),
                      datetime.fromisoformat(f['fin']) if f['fin'] else None, f['id'])

    def alertas_activas(self):
        return {f['clave']: self._alerta(f) for f in self._leer('SELECT * FROM alertas WHERE fin IS NULL')}

    def alertas_recientes(self, limite=20):
        return [self._alerta(f) for f in self._leer('SELECT * FROM alertas ORDER BY id DESC LIMIT ?', (limite,))]

    def _fin_alerta(self, alerta, fecha):
        self.db.execute('UPDATE alertas SET fin=? WHERE id=?', (fecha, alerta.id))
        self.db.execute('INSERT INTO eventos (instante,tipo,detalle) VALUES (?,?,?)',
                        (fecha, 'alerta', 'Fin: ' + alerta.detalle))

    def abrir_alerta(self, clave, detalle, instante, anterior=None):
        fecha = instante.isoformat()
        with self.candado, self.db:
            if anterior is not None:
                self._fin_alerta(anterior, fecha)
            self.db.execute('INSERT INTO alertas (clave,detalle,inicio) VALUES (?,?,?)', (clave, detalle, fecha))
            self.db.execute('INSERT INTO eventos (instante,tipo,detalle) VALUES (?,?,?)', (fecha, 'alerta', 'Inicio: ' + detalle))

    def cerrar_alerta(self, alerta, instante):
        with self.candado, self.db:
            self._fin_alerta(alerta, instante.isoformat())

    # ---- configuración (CU-04): se guarda junto con su evento en una transacción ----
    def guardar_configuracion(self, cfg, instante):
        with self.candado, self.db:
            self.db.execute('INSERT INTO configuraciones (instante, datos) VALUES (?,?)',
                            (instante.isoformat(), json.dumps(asdict(cfg))))
            self.db.execute('INSERT INTO eventos (instante, tipo, detalle) VALUES (?,?,?)',
                            (instante.isoformat(), 'configuración', 'Límites y consignas aceptados'))

    def cargar_configuracion(self):
        filas = self._leer('SELECT datos FROM configuraciones ORDER BY id DESC LIMIT 1')
        return Configuracion(**json.loads(filas[0]['datos'])) if filas else None

    def cerrar(self):
        with self.candado:
            self.db.close()
