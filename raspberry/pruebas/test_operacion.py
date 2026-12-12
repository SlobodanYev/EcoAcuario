"""Pruebas de los comandos de instalación y diagnóstico sin una Raspberry Pi."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from itertools import cycle
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ecoacuario  # noqa: E402
from hardware import BancoSimulado  # noqa: E402


class BancoDiagnostico(BancoSimulado):
    grove = SimpleNamespace(version=(1, 4, 0))

    def __init__(self, voltajes):
        super().__init__()
        self.cerrado = False
        self.voltajes = cycle(voltajes)

    def voltaje_ph(self, muestras=20):
        return next(self.voltajes)

    def cerrar(self):
        super().cerrar()
        self.cerrado = True


class PruebasOperacion(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name)
        self.archivo = self.carpeta / 'config.json'
        self.cfg = dict(ecoacuario.cargar_config(), ph_v7=2.5, ph_v4=3.1)
        self.archivo.write_text(json.dumps(self.cfg), encoding='utf-8')

    def test_01_interrumpir_diagnostico_apaga_salidas(self):
        """Ctrl+C durante la conmutación de prueba apaga el relé y el LED."""
        banco = BancoDiagnostico((2.5,))
        observadas = []

        def interrumpir(segundos):
            observadas.append(banco.estado_salidas)
            raise KeyboardInterrupt

        with patch('hardware.BancoReal', return_value=banco), patch('builtins.input', return_value='45'), \
                patch.object(ecoacuario, 'CARPETA', self.carpeta), patch.object(ecoacuario.time, 'sleep', interrumpir), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                ecoacuario.prueba(self.cfg)
        self.assertEqual(observadas, [(True, False)])
        self.assertTrue(banco.cerrado)
        self.assertEqual(banco.estado_salidas, (False, False))

    def test_02_modo_simulado_no_abre_hardware(self):
        """Combinar --simulado con comandos físicos termina antes de abrir el bus."""
        for argumentos in (['prueba'], ['calibrar-ph', '7']):
            with self.subTest(argumentos=argumentos):
                with patch.object(sys, 'argv', ['ecoacuario.py', '--simulado'] + argumentos), \
                        patch('hardware.BancoReal') as banco, contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as salida:
                        ecoacuario.main()
                    self.assertEqual(salida.exception.code, 2)
                    banco.assert_not_called()

    def calibrar(self, voltajes, referencia):
        banco = BancoDiagnostico(voltajes)
        tiempo = 0

        def avanzar(segundos):
            nonlocal tiempo
            tiempo += segundos

        with patch('hardware.BancoReal', return_value=banco), patch('builtins.input', return_value=''), \
                patch.object(ecoacuario, 'ARCHIVO_CONFIG', self.archivo), contextlib.redirect_stdout(io.StringIO()), \
                patch.object(ecoacuario.time, 'monotonic', side_effect=lambda: tiempo), \
                patch.object(ecoacuario.time, 'sleep', avanzar):
            ecoacuario.calibrar(self.cfg, referencia)
        self.assertTrue(banco.cerrado)
        return tiempo

    def test_03_guarda_referencia_estable(self):
        """La solución neutra de 6,86 se guarda con el promedio estable tras 30 s."""
        self.assertGreaterEqual(self.calibrar((2.59, 2.6, 2.6), 6.86), 30)
        lectura = json.loads(self.archivo.read_text(encoding='utf-8'))
        self.assertEqual((lectura['ph_v7'], lectura['ph_ref7'], lectura['ph_v4']), (2.5967, 6.86, 3.1))

    def test_04_rechaza_voltaje_inestable(self):
        """Una oscilación persistente de 15 mV deja intacta la calibración anterior."""
        anterior = self.archivo.read_bytes()
        with self.assertRaisesRegex(SystemExit, 'Voltaje inestable'):
            self.calibrar((2.5, 2.515, 2.5), 7)
        self.assertEqual(self.archivo.read_bytes(), anterior)

    def test_05_rechaza_dos_puntos_demasiado_proximos(self):
        """Una referencia estable pero muy cercana a la otra no reemplaza el ajuste anterior."""
        anterior = self.archivo.read_bytes()
        with self.assertRaisesRegex(SystemExit, 'menos de 0,05 V'):
            self.calibrar((3.08,), 7)
        self.assertEqual(self.archivo.read_bytes(), anterior)


if __name__ == '__main__':
    unittest.main()
