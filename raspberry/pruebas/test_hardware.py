"""Controladores de hardware probados con un bus I2C y archivos 1-Wire simulados."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hardware import (BancoReal, GrovePi, caudal_lmin, leer_ds18b20, luz_porcentaje, ph_desde_voltaje,  # noqa: E402
                      voltaje_adc)


class GrovePiFalso(GrovePi):
    """Responde con bytes preparados y registra lo que se escribe."""

    def __init__(self, respuestas):
        self.escritos, self.respuestas = [], list(respuestas)
        super().__init__(self)

    def write_i2c_block_data(self, direccion, comando, datos):
        self.escritos.append((direccion, comando, list(datos)))

    def _leer_bytes(self, n):
        return self.respuestas.pop(0)[:n]


class PruebasHardware(unittest.TestCase):
    def test_01_version_del_firmware(self):
        """El GrovePi+ informa la versión 1.4.0 al iniciar."""
        self.assertEqual(GrovePiFalso([[8, 1, 4, 0]]).version, (1, 4, 0))
        self.assertEqual(GrovePiFalso([[23, 0, 0, 0], [8, 1, 4, 0]]).version, (1, 4, 0))   # 23: aún no listo

    def test_02_firmware_antiguo(self):
        """Un firmware anterior a 1.3 se rechaza."""
        with self.assertRaises(OSError):
            GrovePiFalso([[0, 1, 2, 7]])

    def test_03_ultrasonico_descarta_respuesta_ajena(self):
        """Se ignora una respuesta que no corresponde al comando y se lee la distancia."""
        g = GrovePiFalso([[8, 1, 4, 0], [3, 0, 0], [7, 0, 14]])
        self.assertEqual(g.distancia_cm(8), 14)
        self.assertEqual(g.escritos[-1], (0x04, 7, [8, 0, 0]))

    def test_04_dht(self):
        """El DHT entrega temperatura y humedad y las pausas ocurren entre los intentos."""
        g = GrovePiFalso([[8, 1, 4, 0], [40] + list(struct.pack('<ff', 23.04, 55.0))])
        self.assertEqual(g.dht(3, 0), (23.0, 55.0))
        banco = BancoReal.__new__(BancoReal)
        banco.cfg = {'puerto_dht': 3}
        banco.grove = Mock()
        banco.grove.dht.side_effect = OSError('sin respuesta del sensor')
        with patch('hardware.time.sleep') as pausa:
            with self.assertRaises(OSError):
                banco.temperatura()
        self.assertEqual(banco.grove.dht.call_count, 3)
        self.assertEqual(pausa.call_args_list, [call(2), call(2)])

    def test_05_salidas(self):
        """Encender un puerto envía el comando 2 con valor 1."""
        g = GrovePiFalso([[8, 1, 4, 0]])
        g.escribir(2, True)
        self.assertEqual(g.escritos[-1], (0x04, 2, [2, 1, 0]))

    def test_06_lectura_analogica_del_ph(self):
        """La entrada A1 se lee con el comando 3 y entrega una cuenta de 10 bits."""
        g = GrovePiFalso([[8, 1, 4, 0], [3, 2, 0]])
        self.assertEqual(g.analogico(1), 512)
        self.assertEqual(g.escritos[-1], (0x04, 3, [1, 0, 0]))

    def test_07_voltaje_del_adc(self):
        """La cuenta 1023 equivale a 5 V y 512 a unos 2,5 V."""
        self.assertAlmostEqual(voltaje_adc(1023), 5.0)
        self.assertAlmostEqual(voltaje_adc(512), 2.502, places=3)

    def test_08_ds18b20(self):
        """La DS18B20 opcional se lee desde el archivo del sistema 1-Wire."""
        with tempfile.TemporaryDirectory() as carpeta:
            sonda = Path(carpeta) / '28-000000000001'
            sonda.mkdir()
            (sonda / 'temperature').write_text('23125\n')
            self.assertAlmostEqual(leer_ds18b20(carpeta), 23.125)

    def test_09_ds18b20_formato_antiguo_y_errores(self):
        """Se acepta w1_slave con CRC correcto y se rechaza sin sonda o con CRC erróneo."""
        with tempfile.TemporaryDirectory() as carpeta:
            with self.assertRaises(OSError):
                leer_ds18b20(carpeta)
            sonda = Path(carpeta) / '28-000000000002'
            sonda.mkdir()
            (sonda / 'w1_slave').write_text('72 01 4b 46 7f ff 0e 10 57 : crc=57 YES\n72 01 4b 46 7f ff 0e 10 57 t=23125\n')
            self.assertAlmostEqual(leer_ds18b20(carpeta), 23.125)
            (sonda / 'w1_slave').write_text('72 01 4b 46 7f ff 0e 10 57 : crc=57 NO\n72 01 t=23125\n')
            with self.assertRaises(OSError):
                leer_ds18b20(carpeta)

    def test_10_calibracion_ph(self):
        """La recta usa dos puntos y el banco espera ambos antes de consultar el ADC."""
        self.assertAlmostEqual(ph_desde_voltaje(2.5, 2.5, 3.05), 7)
        self.assertAlmostEqual(ph_desde_voltaje(3.05, 2.5, 3.05), 4)
        self.assertAlmostEqual(ph_desde_voltaje(2.52, 2.52, 3.03, 6.86, 4.0), 6.86)
        self.assertAlmostEqual(ph_desde_voltaje(2.775, 2.52, 3.03, 6.86, 4.0), 5.43)
        with self.assertRaises(ValueError):
            ph_desde_voltaje(2.5, None, 3.05)
        banco = BancoReal.__new__(BancoReal)
        banco.cfg = {'ph_v7': 2.5}
        banco.voltaje_ph = Mock(return_value=3.05)
        with self.assertRaisesRegex(ValueError, 'pH sin calibrar'):
            banco.ph()
        banco.voltaje_ph.assert_not_called()
        banco.cfg['ph_v4'] = 3.05
        self.assertAlmostEqual(banco.ph(), 4)
        banco.voltaje_ph.assert_called_once_with()

    def test_11_tambien_intenta_apagar_led_si_falla_rele(self):
        """Un error de escritura en el relé no omite el apagado del LED."""
        banco = BancoReal.__new__(BancoReal)
        banco.cfg = {'puerto_rele_bomba': 2, 'puerto_led_calefactor': 4}
        banco.grove = Mock()
        banco.grove.escribir.side_effect = (OSError('error de bus'), None)
        with self.assertRaises(OSError):
            banco.salidas(False, False)
        self.assertEqual(banco.grove.escribir.call_args_list, [call(2, False), call(4, False)])

    def test_12_conteo_de_pulsos_del_caudal(self):
        """El caudal se cuenta en D7 con el comando 6 (flanco de subida, período de 2 s) y se lee con el 10."""
        g = GrovePiFalso([[8, 1, 4, 0], [6], [10, 30, 0, 0, 0]])
        g.contar_pulsos(7, 2000)
        self.assertEqual(g.escritos[-1], (0x04, 6, [7 + 192, 7, 208]))
        self.assertEqual(g.pulsos(7), 30)
        self.assertEqual(g.escritos[-1], (0x04, 10, [7, 0, 0]))

    def test_13_conversion_de_caudal_y_luz(self):
        """30 pulsos en 2 s equivalen a 2 L/min en el YF-S201; la luz se expresa de 0 a 100 %."""
        self.assertAlmostEqual(caudal_lmin(30, 2.0, 7.5), 2.0)
        self.assertEqual(luz_porcentaje(1023), 100)
        self.assertEqual(luz_porcentaje(0), 0)


if __name__ == '__main__':
    unittest.main()
