"""Servicio completo con el banco simulado y una base de datos temporal."""
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hardware import BancoSimulado  # noqa: E402
from nucleo import Medicion, amoniaco_libre  # noqa: E402
from repositorio import Repositorio  # noqa: E402
from servicio import ServicioEcoAcuario  # noqa: E402


class PruebasServicio(unittest.TestCase):
    def setUp(self):
        self.carpeta = tempfile.TemporaryDirectory()
        self.ruta = str(Path(self.carpeta.name) / 'eco.db')
        self.banco = BancoSimulado()
        self.repo = Repositorio(self.ruta)
        self.s = ServicioEcoAcuario(self.banco, self.repo)

    def tearDown(self):
        self.repo.cerrar()
        self.carpeta.cleanup()

    def nivel(self, valor):
        self.banco.valores['nivel'] = valor
        return self.s.medir('prueba')

    def test_01_registra_las_tres_variables(self):
        """Cada ciclo guarda pH, temperatura, nivel, luz y caudal con su instante."""
        self.s.medir()
        datos = self.s.estado()['lecturas']
        self.assertEqual({k: datos[k]['valor'] for k in ('ph', 'temperatura', 'nivel', 'luz')},
                         {'ph': 7.0, 'temperatura': 23.4, 'nivel': 31.0, 'luz': 65.0})
        self.assertEqual(datos['caudal']['valor'], 0.0)              # bomba apagada: sin caudal
        self.assertTrue(all(datos[k]['vigente'] for k in ('ph', 'temperatura', 'nivel', 'luz', 'caudal')))
        self.assertIsNone(datos['amonio'])                           # el kit se registra aparte

    def test_02_nivel_bajo_bloquea_y_abre_una_alerta(self):
        """Tres ciclos con nivel bajo abren una sola alerta y apagan las salidas."""
        self.s.medir()
        self.s.ordenar('bomba', True)
        self.assertEqual(self.banco.estado_salidas[0], True)
        for _ in range(3):
            self.nivel(20)
        self.assertEqual(self.banco.estado_salidas, (False, False))
        claves = [a.clave for a in self.repo.alertas_recientes()]
        self.assertEqual(claves.count('nivel: fuera del intervalo'), 1)

    def test_03_recuperacion_cierra_la_alerta_y_exige_rearme(self):
        """Al recuperar el nivel se cierra la alerta, pero la bomba sigue apagada hasta otra orden."""
        self.s.medir()
        self.s.ordenar('bomba', True)
        self.nivel(20)
        self.nivel(31)
        self.assertEqual(self.repo.alertas_activas(), {})
        self.assertFalse(self.banco.estado_salidas[0])
        self.assertTrue(self.s.ordenar('bomba', True)[0])
        self.assertTrue(self.banco.estado_salidas[0])

    def test_04_sensor_ausente(self):
        """Si falla el sensor de temperatura se guarda el motivo y se bloquea el calefactor."""
        self.banco.fallas = {'temperatura'}
        self.s.medir()
        t = self.s.estado()['lecturas']['temperatura']
        self.assertFalse(t['valida'])
        self.assertIn('DHT11', t['motivo'])
        self.assertTrue(self.s.estado()['salidas']['bloqueo_calefactor'])
        self.assertIn('temperatura: dato no válido o vencido', self.repo.alertas_activas())

    def test_05_configuracion_rechazada(self):
        """Una configuración inválida se rechaza y se conserva la anterior."""
        ok, motivo = self.s.configurar({'nivel_min': 40, 'nivel_max': 30})
        self.assertFalse(ok)
        self.assertEqual(self.s.estado()['configuracion']['nivel_min'], 25)
        ok, motivo = self.s.configurar({'clave_inventada': 1})
        self.assertFalse(ok)

    def test_06_configuracion_aceptada_persiste(self):
        """Una configuración válida se guarda y se recupera tras reiniciar el servicio."""
        self.assertTrue(self.s.configurar({'nivel_min': 20})[0])
        otro = ServicioEcoAcuario(BancoSimulado(), self.repo)
        self.assertEqual(otro.estado()['configuracion']['nivel_min'], 20)

    def test_07_reinicio_conserva_registros(self):
        """Tras reiniciar se recuperan las últimas lecturas y el historial (RNF-03)."""
        self.s.medir()
        self.repo.cerrar()
        self.repo = Repositorio(self.ruta)
        otro = ServicioEcoAcuario(BancoSimulado(), self.repo)
        self.assertEqual(otro.estado()['lecturas']['nivel']['valor'], 31.0)
        self.assertEqual(len(otro.historial('nivel')['registros']), 1)

    def test_08_bloqueo_en_menos_de_2_s(self):
        """Desde la lectura de nivel bajo hasta apagar las salidas transcurren menos de 2 s (RNF-01)."""
        self.s.medir()
        self.s.ordenar('bomba', True)
        inicio = time.perf_counter()
        self.nivel(20)
        self.assertLess(time.perf_counter() - inicio, 2)
        self.assertEqual(self.banco.estado_salidas, (False, False))

    def test_09_dato_vencido(self):
        """Sin lecturas nuevas por más de 30 min, el nivel vence y bloquea las salidas."""
        reloj = [datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)]
        s = ServicioEcoAcuario(self.banco, self.repo, reloj=lambda: reloj[0])
        s.medir()
        s.ordenar('bomba', True)
        reloj[0] += timedelta(minutes=31)
        estado = s.evaluar()
        self.assertEqual(estado.bloqueo_bomba, 'Nivel no válido o vencido')
        self.assertFalse(self.banco.estado_salidas[0])

    def test_10_ciclo_periodico(self):
        """El temporizador mide en cada período y al detenerse apaga las salidas."""
        s = ServicioEcoAcuario(self.banco, self.repo, periodo_s=0.05)
        s.iniciar()
        time.sleep(0.4)
        s.detener()
        self.assertGreaterEqual(len(s.historial('ph')['registros']), 3)
        self.assertEqual(self.banco.estado_salidas, (False, False))

    def test_11_historial_valida_parametros(self):
        """El historial rechaza variables y períodos no válidos."""
        with self.assertRaises(ValueError):
            self.s.historial('oxigeno')
        with self.assertRaises(ValueError):
            self.s.historial('ph', 0)

    def test_12_modo_manual(self):
        """En modo manual el calefactor sigue las órdenes y los bloqueos tienen prioridad."""
        self.s.medir()
        self.s.cambiar_modo(False)
        self.assertTrue(self.s.ordenar('calefactor', True)[0])
        self.assertTrue(self.banco.estado_salidas[1])
        self.nivel(20)
        self.assertFalse(self.banco.estado_salidas[1])

    def test_13_reinicio_espera_una_lectura_nueva(self):
        """Tras reiniciar, una temperatura recuperada de 22 °C no enciende el LED antes de medir de nuevo."""
        hace = datetime.now(timezone.utc) - timedelta(minutes=10)
        for variable, valor in (('temperatura', 22.0), ('nivel', 31.0), ('ph', 7.0)):
            self.repo.guardar(Medicion.recibir(variable, valor, hace))
        banco = BancoSimulado(temperatura=25.0)
        otro = ServicioEcoAcuario(banco, self.repo)
        self.assertEqual(banco.estado_salidas, (False, False))
        self.assertEqual(otro.estado()['lecturas']['temperatura']['valor'], 22.0)
        self.assertNotIn('distancia_cm', otro.estado()['lecturas']['nivel'])
        otro.medir()
        self.assertEqual(banco.estado_salidas, (False, False))       # 25 °C: el calefactor sigue apagado

    def test_14_falla_de_sqlite_no_impide_el_bloqueo(self):
        """Si SQLite falla con nivel bajo, el relé y el LED se apagan igual y el estado informa la falla."""
        self.s.medir()
        self.s.ordenar('bomba', True)

        def falla(*args):
            raise sqlite3.OperationalError('disk I/O error')
        self.repo.guardar_mediciones = self.repo.evento = falla
        self.nivel(20)
        self.assertEqual(self.banco.estado_salidas, (False, False))
        self.assertIn('disk I/O error', self.s.estado()['falla_registro']['motivo'])

    def test_15_apaga_antes_de_los_otros_sensores_y_sqlite(self):
        """Nivel bajo o inválido corta ambas salidas antes de leer DHT11 y pH o escribir en SQLite."""
        for invalido in (False, True):
            with self.subTest(invalido=invalido):
                self.banco.fallas.clear()
                self.banco.valores['temperatura'] = 22
                self.nivel(31)
                self.s.ordenar('bomba', True)
                self.assertEqual(self.banco.estado_salidas, (True, True))
                observadas = []
                temperatura, ph = self.banco.temperatura, self.banco.ph
                guardar, evento = self.repo.guardar_mediciones, self.repo.evento

                def observar(nombre, funcion):
                    def llamada(*args):
                        observadas.append((nombre, self.banco.estado_salidas))
                        return funcion(*args)
                    return llamada

                self.banco.temperatura = observar('DHT11', temperatura)
                self.banco.ph = observar('pH', ph)
                self.repo.guardar_mediciones = observar('SQLite', guardar)
                self.repo.evento = observar('eventos', evento)
                try:
                    if invalido:
                        self.banco.fallas.add('nivel')
                    self.nivel(20)
                finally:
                    self.banco.temperatura, self.banco.ph = temperatura, ph
                    self.repo.guardar_mediciones, self.repo.evento = guardar, evento
                self.assertTrue({'DHT11', 'pH', 'SQLite', 'eventos'}.issubset(
                    nombre for nombre, _ in observadas))
                self.assertTrue(all(salidas == (False, False) for _, salidas in observadas))

    def test_16_nivel_alto_pasa_a_bajo_y_vuelve_a_alto(self):
        """Cada cambio de sentido cierra la alerta anterior y abre una nueva."""
        clave = 'nivel: fuera del intervalo'
        for valor in (40, 41, 20, 21, 39):
            self.nivel(valor)
        alta_nueva, baja, alta_inicial = self.repo.alertas_recientes()
        self.assertEqual({alta_nueva.clave, baja.clave, alta_inicial.clave}, {clave})
        self.assertEqual(alta_inicial.fin, baja.inicio)
        self.assertEqual(baja.fin, alta_nueva.inicio)
        self.assertIn('sobre el máximo: 40 cm', alta_inicial.detalle)
        self.assertIn('bajo el mínimo: 20 cm', baja.detalle)
        self.assertIn('sobre el máximo: 39 cm', alta_nueva.detalle)
        self.assertTrue(alta_nueva.activa)
        self.assertEqual(self.repo.alertas_activas()[clave].id, alta_nueva.id)

    def test_17_cambiar_h_requiere_medir_de_nuevo(self):
        """Cambiar H invalida el nivel anterior y conserva su altura en el historial."""
        self.nivel(31)
        self.s.ordenar('bomba', True)
        self.assertTrue(self.s.configurar({'altura_sensor': 41})[0])
        nivel = self.s.estado()['lecturas']['nivel']
        self.assertFalse(nivel['vigente'])
        self.assertNotIn('distancia_cm', nivel)
        self.assertEqual(self.banco.estado_salidas, (False, False))
        self.assertEqual(self.s.historial('nivel')['registros'][0]['valor'], 31)
        self.s.medir()
        nuevo = self.s.estado()['lecturas']['nivel']
        self.assertEqual((nuevo['valor'], nuevo['distancia_cm'], nuevo['altura_ref_cm']), (27, 14, 41))
        self.assertFalse(self.banco.estado_salidas[0])

    def test_18_prueba_del_kit_calcula_amoniaco_libre(self):
        """El kit se guarda y el amoníaco libre requiere pH vigente y temperatura del agua."""
        self.s.medir()
        resultado = self.s.registrar_calidad({'amonio': 1.5, 'nitrito': 0.1, 'nitrato': 40})
        self.assertAlmostEqual(resultado['amoniaco_libre'], amoniaco_libre(1.5, 7.0, 23.4)[0], places=3)
        self.assertEqual(resultado['origen_temperatura'], 'sensor de temperatura')
        self.assertEqual(self.s.historial('amonio', 1)['registros'][0]['valor'], 1.5)
        self.assertIn('amonio: sobre el máximo', self.repo.alertas_activas())
        self.assertIn('amoníaco libre', self.repo.alertas_activas()['amonio: sobre el máximo'].detalle)
        conagua = self.s.registrar_calidad({'amonio': 0.2, 'nitrito': 0, 'nitrato': 10, 'temperatura_agua': 28})
        self.assertEqual((conagua['temperatura'], conagua['origen_temperatura']), (28, 'termómetro en el agua'))
        self.assertNotIn('amonio: sobre el máximo', self.repo.alertas_activas())

        with self.subTest(sensor='temperatura ambiente'):
            banco = BancoSimulado()
            banco.temperatura_en_agua = False
            servicio = ServicioEcoAcuario(banco, self.repo)
            self.assertNotIn('medio', servicio.estado()['lecturas']['temperatura'])
            servicio.medir()
            self.assertEqual(servicio.estado()['lecturas']['temperatura']['medio'], 'aire')
            datos = {'amonio': 1.4, 'nitrito': 0.05, 'nitrato': 20}
            resultado = servicio.registrar_calidad(datos)
            self.assertIsNone(resultado['temperatura'])
            self.assertNotIn('amoniaco_libre', resultado)
            self.assertFalse(servicio.estado()['lecturas']['amoniaco_libre']['vigente'])
            self.assertEqual(servicio.historial('amonio')['registros'][0]['valor'], 1.4)
            self.assertIn('amonio: sobre el máximo', self.repo.alertas_activas())

            resultado = servicio.registrar_calidad(dict(datos, temperatura_agua=25))
            self.assertEqual(resultado['temperatura'], 25)
            self.assertAlmostEqual(resultado['amoniaco_libre'], amoniaco_libre(1.4, 7.0, 25)[0], places=3)

    def test_19_prueba_del_kit_incompleta_se_rechaza(self):
        """Falta un valor, es negativo o hay un campo desconocido: la prueba no se guarda."""
        for datos in ({'amonio': 0.2, 'nitrito': 0}, {'amonio': -1, 'nitrito': 0, 'nitrato': 5},
                      {'amonio': 0.2, 'nitrito': 0, 'nitrato': 5, 'cloro': 1}):
            with self.assertRaises(ValueError):
                self.s.registrar_calidad(datos)
        self.assertEqual(self.s.historial('amonio', 1)['registros'], [])

    def test_20_bomba_sin_circulacion_se_apaga(self):
        """Con caudal cero, la bomba se apaga antes de guardar la medición y se abre una alerta."""
        reloj = [datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)]
        s = ServicioEcoAcuario(self.banco, self.repo, reloj=lambda: reloj[0])
        s.medir()
        s.ordenar('bomba', True)
        reloj[0] += timedelta(seconds=30)
        s.vigilar_caudal()
        self.assertTrue(self.banco.estado_salidas[0])                 # 6 L/min: circula
        self.banco.fallas = {'caudal'}
        reloj[0] += timedelta(seconds=60)
        estados_al_guardar = []
        guardar = self.repo.guardar

        def observar_caudal(medicion):
            estados_al_guardar.append(self.banco.estado_salidas[0])
            guardar(medicion)

        self.repo.guardar = observar_caudal
        try:
            s.vigilar_caudal()
        finally:
            self.repo.guardar = guardar
        self.assertEqual(estados_al_guardar, [False])
        self.assertFalse(self.banco.estado_salidas[0])
        self.assertIn('caudal: sin circulación', self.repo.alertas_activas())
        self.assertIsNone(s.vigilar_caudal())                          # con la bomba apagada no se vigila
        self.banco.fallas = set()
        self.assertTrue(s.ordenar('bomba', True)[0])
        reloj[0] += timedelta(seconds=30)
        s.vigilar_caudal()
        self.assertNotIn('caudal: sin circulación', self.repo.alertas_activas())


if __name__ == '__main__':
    unittest.main()
