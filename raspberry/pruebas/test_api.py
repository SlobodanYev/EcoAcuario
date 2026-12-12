"""API web con el cliente de pruebas de Flask y el banco simulado."""
import contextlib
import io
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ecoacuario  # noqa: E402
try:
    from api import crear_app
except ModuleNotFoundError as error:
    if error.name != 'flask':
        raise
    crear_app = None
from hardware import BancoSimulado  # noqa: E402
from nucleo import Medicion  # noqa: E402
from repositorio import Repositorio  # noqa: E402
from servicio import ServicioEcoAcuario  # noqa: E402


@unittest.skipIf(crear_app is None, 'Flask no está instalado')
class PruebasAPI(unittest.TestCase):
    def setUp(self):
        self.carpeta = tempfile.TemporaryDirectory()
        self.repo = Repositorio(':memory:')
        self.banco = BancoSimulado()
        self.servicio = ServicioEcoAcuario(self.banco, self.repo)
        self.cliente = crear_app(self.servicio, self.banco).test_client()

    def tearDown(self):
        self.repo.cerrar()
        self.carpeta.cleanup()

    def test_01_aplicacion_web(self):
        """La raíz entrega la aplicación para el celular."""
        r = self.cliente.get('/')
        self.addCleanup(r.close)
        self.assertEqual(r.status_code, 200)
        self.assertIn('EcoAcuario', r.get_data(as_text=True))

    def test_02_estado_y_medir_ahora(self):
        """«Medir ahora» devuelve las lecturas de los sensores y del kit con su validez (CU-01 y CU-02)."""
        d = self.cliente.post('/api/medir').get_json()
        self.assertTrue({'ph', 'temperatura', 'nivel', 'luz', 'caudal', 'amonio', 'nitrito', 'nitrato'} <= set(d['lecturas']))
        self.assertTrue(d['lecturas']['nivel']['vigente'])
        self.assertEqual(self.cliente.get('/api/estado').status_code, 200)

    def test_03_historial(self):
        """El historial filtra por variable y período (CU-03)."""
        self.cliente.post('/api/medir')
        self.cliente.post('/api/medir')
        d = self.cliente.get('/api/historial?variable=nivel&horas=6').get_json()
        self.assertEqual(len(d['registros']), 2)
        self.assertEqual(self.cliente.get('/api/historial?variable=x').status_code, 400)

    def test_04_configuracion(self):
        """Una configuración incompatible responde 400 y una válida 200 (CU-04)."""
        r = self.cliente.put('/api/configuracion', json={'calefactor_on': 30})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.get_json()['aceptada'])
        r = self.cliente.put('/api/configuracion', json={'nivel_min': 22})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['estado']['configuracion']['nivel_min'], 22)

    def test_05_orden_bloqueada_y_alerta(self):
        """Con nivel bajo se rechaza encender la bomba y aparece la alerta (CU-05 y CU-06)."""
        self.cliente.post('/api/simulador', json={'nivel': 20})
        r = self.cliente.post('/api/orden', json={'salida': 'bomba', 'encender': True}).get_json()
        self.assertFalse(r['aceptada'])
        self.assertIn('mínimo', r['motivo'])
        activas = self.cliente.get('/api/alertas').get_json()['activas']
        self.assertEqual(activas[0]['clave'], 'nivel: fuera del intervalo')

    def test_06_modo_manual_y_orden(self):
        """En modo manual se acepta encender el calefactor."""
        self.cliente.post('/api/medir')
        self.cliente.post('/api/modo', json={'automatico': False})
        r = self.cliente.post('/api/orden', json={'salida': 'calefactor', 'encender': True}).get_json()
        self.assertTrue(r['aceptada'])
        self.assertTrue(r['estado']['salidas']['calefactor'])

    def test_07_solicitudes_no_validas(self):
        """Un cuerpo no JSON o una salida inexistente responden 400."""
        self.assertEqual(self.cliente.post('/api/orden', data='x').status_code, 400)
        self.assertEqual(self.cliente.post('/api/orden', json={'salida': 'luz', 'encender': True}).status_code, 400)

    def test_08_tiempo_de_respuesta(self):
        """La consulta de estado responde en menos de 5 s en el servidor (RNF-05, sin red)."""
        inicio = time.perf_counter()
        self.cliente.get('/api/estado')
        self.assertLess(time.perf_counter() - inicio, 5)

    def test_09_historial_semanal_completo(self):
        """La selección de 7 días incluye los 672 registros de 15 minutos."""
        ahora = datetime.now(timezone.utc)
        for i in range(672):
            instante = ahora - timedelta(minutes=15 * i)
            self.repo.guardar(Medicion.recibir('nivel', 31, instante))
        registros = self.cliente.get('/api/historial?variable=nivel&horas=168').get_json()['registros']
        self.assertEqual(len(registros), 672)
        self.assertEqual(registros[0]['instante'], ahora.isoformat())

    def test_10_altura_y_distancia_varian_en_direcciones_opuestas(self):
        """El eco da una altura en cm y una marca de lleno permite obtener el porcentaje."""
        for altura, distancia in ((42, 3), (35, 10), (25, 20)):
            estado = self.cliente.post('/api/simulador', json={'nivel': altura}).get_json()
            nivel = estado['lecturas']['nivel']
            self.assertEqual((nivel['valor'], nivel['distancia_cm'], nivel['altura_ref_cm']),
                             (altura, distancia, 45))
            self.assertNotIn('llenado_pct', nivel)

        respuesta = self.cliente.put('/api/configuracion', json={'altura_lleno': 40})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(self.repo.cargar_configuracion().altura_lleno, 40)
        for altura, porcentaje in ((30, 75), (40, 100), (42, 105), (0, 0)):
            with self.subTest(altura=altura):
                estado = self.cliente.post('/api/simulador', json={'nivel': altura}).get_json()
                lectura = estado['lecturas']['nivel']
                self.assertEqual((lectura['valor'], lectura['llenado_pct']), (altura, porcentaje))

        for invalida in (0, 44, True, '40'):
            respuesta = self.cliente.put('/api/configuracion', json={'altura_lleno': invalida})
            self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(self.repo.cargar_configuracion().altura_lleno, 40)

        estado = self.cliente.post('/api/simulador', json={'fallas': ['nivel']}).get_json()
        self.assertNotIn('llenado_pct', estado['lecturas']['nivel'])
        self.cliente.post('/api/simulador', json={'nivel': 30, 'fallas': []})
        respuesta = self.cliente.put('/api/configuracion', json={'altura_lleno': None})
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotIn('llenado_pct', respuesta.get_json()['estado']['lecturas']['nivel'])

    def test_11_bases_de_datos_independientes_por_modo(self):
        """El modo simulado usa su propia SQLite sin contaminar la del banco."""
        historiales = []

        def leer_historial(app, **opciones):
            with app.test_client() as cliente:
                cliente.post('/api/medir')
                datos = cliente.get('/api/historial?variable=nivel&horas=6').get_json()
            historiales.append([r['valor'] for r in datos['registros']])

        carpeta = Path(self.carpeta.name)
        cfg = ecoacuario.cargar_config()
        with patch.object(ecoacuario, 'CARPETA', carpeta), patch.object(ecoacuario, 'ip_local', return_value='127.0.0.1'), \
                patch('flask.Flask.run', leer_historial), patch.object(ServicioEcoAcuario, 'iniciar'), \
                patch('hardware.BancoReal', return_value=BancoSimulado(nivel=27)), contextlib.redirect_stdout(io.StringIO()):
            ecoacuario.servidor(cfg, simulado=True)
            ecoacuario.servidor(cfg, simulado=False)
        self.assertTrue((carpeta / 'ecoacuario_simulado.db').is_file())
        self.assertTrue((carpeta / 'ecoacuario.db').is_file())
        self.assertEqual(historiales, [[31], [27]])

    def test_12_registrar_prueba_del_kit(self):
        """POST /api/calidad guarda la prueba y devuelve el amoníaco libre; un valor faltante responde 400."""
        self.cliente.post('/api/medir')
        r = self.cliente.post('/api/calidad', json={'amonio': 0.5, 'nitrito': 0.1, 'nitrato': 20})
        self.assertEqual(r.status_code, 200)
        self.assertGreater(r.get_json()['resultado']['amoniaco_libre'], 0)
        self.assertEqual(r.get_json()['estado']['lecturas']['amonio']['valor'], 0.5)
        self.assertEqual(self.cliente.post('/api/calidad', json={'amonio': 0.5}).status_code, 400)


if __name__ == '__main__':
    unittest.main()
