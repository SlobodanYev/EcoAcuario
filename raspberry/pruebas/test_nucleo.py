"""Reglas del núcleo con entradas controladas."""
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nucleo import Configuracion, Controlador, Medicion, amoniaco_libre, calcular_nivel  # noqa: E402
from repositorio import Repositorio  # noqa: E402

AHORA = datetime(2026, 11, 2, 20, 0, 0, tzinfo=timezone.utc)


def lecturas(t=23, n=31, ph=7):
    return {k: Medicion.recibir(k, v, AHORA) for k, v in [('temperatura', t), ('nivel', n), ('ph', ph)]}


class PruebasNucleo(unittest.TestCase):
    def test_01_nivel_mediana(self):
        """El nivel usa la mediana de las distancias: h = H − d."""
        self.assertEqual(calcular_nivel([7, 8, 9, 70, 8], 45), 37)

    def test_02_zona_ciega(self):
        """Distancias bajo 2 cm se descartan."""
        with self.assertRaises(ValueError):
            calcular_nivel([1, 1, 1], 45)

    def test_03_geometria_imposible(self):
        """Una distancia mayor que H se rechaza."""
        with self.assertRaises(ValueError):
            calcular_nivel([50, 51, 50], 45)

    def test_04_histeresis(self):
        """El calefactor enciende a 23 °C, se mantiene entre consignas y apaga a 25 °C."""
        c = Controlador()
        self.assertTrue(c.evaluar(lecturas(t=21), AHORA).calefactor)
        self.assertTrue(c.evaluar(lecturas(t=24), AHORA).calefactor)
        self.assertFalse(c.evaluar(lecturas(t=26), AHORA).calefactor)

    def test_05_nivel_bajo_bloquea_ambas(self):
        """Nivel bajo apaga bomba y calefactor."""
        c = Controlador()
        c.solicitud_bomba = True
        s = c.evaluar(lecturas(t=21, n=18), AHORA)
        self.assertFalse(s.bomba)
        self.assertFalse(s.calefactor)
        self.assertTrue(s.bloqueo_bomba)

    def test_06_nivel_invalido(self):
        """Un nivel inválido bloquea ambas salidas."""
        c = Controlador()
        c.solicitud_bomba = True
        s = c.evaluar(lecturas(t=21, n=None), AHORA)
        self.assertFalse(s.bomba)
        self.assertFalse(s.calefactor)

    def test_07_temperatura_invalida(self):
        """Una temperatura inválida solo bloquea el calefactor."""
        c = Controlador()
        c.solicitud_bomba = True
        s = c.evaluar(lecturas(t=None), AHORA)
        self.assertTrue(s.bomba)
        self.assertFalse(s.calefactor)

    def test_08_dato_nivel_vencido(self):
        """Un nivel de hace 31 min está vencido."""
        c = Controlador()
        v = lecturas(t=21)
        v['nivel'] = Medicion.recibir('nivel', 31, AHORA - timedelta(minutes=31))
        self.assertFalse(c.evaluar(v, AHORA).calefactor)

    def test_09_orden_manual_bloqueada(self):
        """Encender la bomba con nivel bajo se rechaza con su motivo."""
        c = Controlador()
        ok, motivo = c.ordenar('bomba', True, lecturas(n=18), AHORA)
        self.assertFalse(ok)
        self.assertIn('mínimo', motivo)
        self.assertFalse(c.estado.bomba)

    def test_10_alerta_ph(self):
        """pH fuera del intervalo genera alerta."""
        self.assertIn('ph: fuera del intervalo', Controlador().evaluar(lecturas(ph=8), AHORA).alertas)

    def test_11_nan_invalido(self):
        """Un NaN no es una lectura válida."""
        self.assertFalse(Medicion.recibir('ph', float('nan'), AHORA).valida)

    def test_12_limites_invalidos(self):
        """Una configuración incompatible se rechaza y se conserva la anterior."""
        c = Controlador()
        with self.assertRaises(ValueError):
            c.configurar(Configuracion(nivel_min=35, nivel_max=30))
        self.assertEqual(c.config.nivel_min, 25)

    def test_13_persistencia(self):
        """Se recupera el ciclo entero tras reabrir y una falla revierte las escrituras del ciclo."""
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = str(Path(carpeta) / 'prueba.db')
            r = Repositorio(ruta)
            try:
                r.guardar_mediciones(lecturas().values())
                r.db.execute('''CREATE TRIGGER fallo_ph BEFORE INSERT ON mediciones
                    WHEN NEW.variable = 'ph' BEGIN SELECT RAISE(ABORT, 'Falla simulada'); END''')
                with self.assertRaises(sqlite3.IntegrityError):
                    r.guardar_mediciones(lecturas(n=20, ph=6).values())
            finally:
                r.cerrar()
            r = Repositorio(ruta)
            try:
                self.assertEqual(set(r.ultimas()), {'ph', 'temperatura', 'nivel'})
                self.assertEqual(r.ultimas()['nivel'].valor, 31)
                self.assertEqual(len(r.historial('nivel', AHORA)), 1)
            finally:
                r.cerrar()

    def test_14_encendido_y_apagado_manual(self):
        """La bomba se enciende y apaga por orden."""
        c = Controlador()
        self.assertTrue(c.ordenar('bomba', True, lecturas(), AHORA)[0])
        self.assertTrue(c.estado.bomba)
        self.assertTrue(c.ordenar('bomba', False, lecturas(), AHORA)[0])
        self.assertFalse(c.estado.bomba)

    def test_15_consignas_separadas_de_alertas(self):
        """Apagar a 25 °C no es un bloqueo; 27 °C sí lo es y genera alerta."""
        c = Controlador()
        self.assertTrue(c.evaluar(lecturas(t=23), AHORA).calefactor)
        s = c.evaluar(lecturas(t=25), AHORA)
        self.assertFalse(s.calefactor)
        self.assertFalse(s.bloqueo_calefactor)
        s = c.evaluar(lecturas(t=27), AHORA)
        self.assertIn('temperatura: fuera del intervalo', s.alertas)
        self.assertTrue(s.bloqueo_calefactor)

    def test_16_bomba_requiere_rearme_tras_bloqueo(self):
        """Tras un bloqueo, la bomba exige una nueva orden de encendido."""
        c = Controlador()
        c.ordenar('bomba', True, lecturas(), AHORA)
        self.assertFalse(c.evaluar(lecturas(n=18), AHORA).bomba)
        self.assertFalse(c.evaluar(lecturas(), AHORA).bomba)
        self.assertTrue(c.ordenar('bomba', True, lecturas(), AHORA)[0])
        self.assertTrue(c.estado.bomba)

    def test_17_cambio_de_modo(self):
        """Pasar a manual apaga el calefactor; volver a automático reevalúa."""
        c = Controlador()
        c.cambiar_modo(False, lecturas(t=23), AHORA)
        self.assertFalse(c.estado.calefactor)
        self.assertTrue(c.ordenar('calefactor', True, lecturas(t=24), AHORA)[0])
        self.assertTrue(c.estado.calefactor)
        self.assertFalse(c.cambiar_modo(True, lecturas(t=25), AHORA).calefactor)

    def test_18_vigencia_de_30_minutos(self):
        """Un dato vence después de dos períodos de 15 min."""
        dato = Medicion.recibir('ph', 7, AHORA)
        self.assertTrue(dato.vigente(AHORA + timedelta(minutes=30)))
        self.assertFalse(dato.vigente(AHORA + timedelta(minutes=31)))

    def test_19_rechaza_consignas_incompatibles(self):
        """Las consignas deben quedar entre los límites de alerta."""
        with self.assertRaises(ValueError):
            Configuracion(calefactor_on=26).validar()
        with self.assertRaises(ValueError):
            Configuracion(calefactor_on=25, calefactor_off=23).validar()

    def test_20_encendido_manual_exige_seleccionar_modo(self):
        """Encender el calefactor exige el modo manual."""
        c = Controlador()
        ok, motivo = c.ordenar('calefactor', True, lecturas(t=24), AHORA)
        self.assertFalse(ok)
        self.assertIn('modo manual', motivo)
        self.assertTrue(c.ordenar('calefactor', False, lecturas(t=23), AHORA)[0])
        self.assertFalse(c.automatico)

    def test_21_amoniaco_libre_segun_ph_y_temperatura(self):
        """La fracción tóxica del amonio es 0,57 % a pH 7 y 25 °C, y 7,4 % a pH 8 y 30 °C (Emerson et al.)."""
        nh3, fraccion = amoniaco_libre(1.0, 7.0, 25)
        self.assertAlmostEqual(fraccion, 0.00566, places=4)
        self.assertAlmostEqual(nh3, fraccion)
        self.assertAlmostEqual(amoniaco_libre(1.0, 8.0, 30)[1], 0.0743, places=3)

    def test_22_prueba_del_kit_vence_a_los_22_dias(self):
        """Las pruebas del kit, cada 2 a 3 semanas, siguen vigentes a los 21 días y vencen al día 23."""
        m = Medicion.recibir('amonio', 0.5, AHORA)
        self.assertTrue(m.vigente(AHORA + timedelta(days=21)))
        self.assertFalse(m.vigente(AHORA + timedelta(days=23)))

    def test_23_alertas_del_kit(self):
        """Amonio o nitrito sobre 1 mg/L y nitrato sobre 150 mg/L generan alerta."""
        datos = dict(lecturas(), amonio=Medicion.recibir('amonio', 1.5, AHORA),
                     nitrito=Medicion.recibir('nitrito', 0.2, AHORA), nitrato=Medicion.recibir('nitrato', 200, AHORA))
        alertas = Controlador().evaluar(datos, AHORA).alertas
        self.assertIn('amonio: sobre el máximo', alertas)
        self.assertNotIn('nitrito: sobre el máximo', alertas)
        self.assertIn('nitrato: sobre el máximo', alertas)

    def test_24_bomba_sin_circulacion(self):
        """Con la bomba encendida, un caudal bajo el mínimo tras el arranque la apaga hasta una nueva orden."""
        c = Controlador()
        self.assertTrue(c.ordenar('bomba', True, lecturas(), AHORA)[0])
        c.bomba_desde = AHORA
        datos = dict(lecturas(), caudal=Medicion.recibir('caudal', 0, AHORA + timedelta(seconds=5)))
        self.assertTrue(c.evaluar(datos, AHORA + timedelta(seconds=5)).bomba)    # todavía en arranque
        datos['caudal'] = Medicion.recibir('caudal', 0, AHORA + timedelta(seconds=20))
        estado = c.evaluar(datos, AHORA + timedelta(seconds=20))
        self.assertFalse(estado.bomba)
        self.assertIn('caudal: sin circulación', estado.alertas)
        self.assertTrue(c.ordenar('bomba', True, datos, AHORA + timedelta(seconds=30))[0])
        self.assertTrue(c.estado.bomba)

    def test_25_caudal_minimo_valido(self):
        """El caudal mínimo debe quedar entre 0 y 30 L/min."""
        with self.assertRaises(ValueError):
            Configuracion(caudal_min=0).validar()
        self.assertEqual(Configuracion(caudal_min=2.5).validar().caudal_min, 2.5)


if __name__ == '__main__':
    unittest.main()
