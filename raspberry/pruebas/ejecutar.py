"""Ejecuta todas las pruebas y guarda el resultado en pruebas/resultados_pruebas.json."""
import json
import platform
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path

CARPETA = Path(__file__).resolve().parent


class Resultado(unittest.TextTestResult):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.detalle = []

    def _anotar(self, prueba, estado):
        self.detalle.append({'grupo': prueba.__class__.__name__, 'prueba': prueba.id().split('.')[-1],
                             'descripcion': prueba.shortDescription() or '', 'resultado': estado})

    def addSuccess(self, p):
        super().addSuccess(p)
        self._anotar(p, 'conforme')

    def addFailure(self, p, e):
        super().addFailure(p, e)
        self._anotar(p, 'falla')

    def addError(self, p, e):
        super().addError(p, e)
        self._anotar(p, 'error')

    def addSkip(self, p, motivo):
        super().addSkip(p, motivo)
        self._anotar(p, 'omitida: ' + motivo)


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.discover(str(CARPETA), pattern='test_*.py')
    inicio = time.perf_counter()
    r = unittest.TextTestRunner(stream=sys.stdout, verbosity=2, resultclass=Resultado).run(suite)
    informe = {'fecha': datetime.now().astimezone().isoformat(timespec='seconds'),
               'entorno': f'{platform.system()} {platform.release()}, Python {platform.python_version()}',
               'ejecutadas': r.testsRun, 'fallas': len(r.failures), 'errores': len(r.errors),
               'omitidas': len(r.skipped), 'duracion_s': round(time.perf_counter() - inicio, 3), 'detalle': r.detalle}
    (CARPETA / 'resultados_pruebas.json').write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding='utf-8')
    conformes = sum(p['resultado'] == 'conforme' for p in r.detalle)
    print(f'Resultado: {conformes} conformes, {len(r.failures)} fallas, '
          f'{len(r.errors)} errores y {len(r.skipped)} omitidas.')
    sys.exit(0 if r.testsRun and conformes == r.testsRun else 1)
