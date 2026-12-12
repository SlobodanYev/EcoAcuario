"""Cambia los valores del banco simulado de EcoAcuario (solo con «python ecoacuario.py --simulado»).

  python simular.py panel                 abre en el navegador un panel con botones (para la demostración)
  python simular.py temperatura=22.5      con 23 °C o menos el calefactor automático se enciende
  python simular.py temperatura=25.5      sobre 25 °C se apaga
  python simular.py nivel=22              nivel bajo: alerta y bloqueo de la bomba y del calefactor
  python simular.py ph=8.3                pH fuera del intervalo: alerta
  python simular.py luz=10                poca luz
  python simular.py falla=temperatura     el sensor de temperatura deja de responder
  python simular.py normal                vuelve a los valores iniciales
  python simular.py --url 192.168.1.88 nivel=22    si el simulador corre en otro computador
"""
import json
import sys
import urllib.error
import urllib.request

NORMAL = {'nivel': 31.0, 'temperatura': 23.4, 'ph': 7.0, 'luz': 65.0, 'caudal': 6.0, 'fallas': []}
PUERTO_PANEL = 5001
SIN_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def normalizar(url):
    url = url if '://' in url else 'http://' + url
    url = url if url.count(':') > 1 else url + ':5000'
    return url.rstrip('/')


def pedir(url, ruta, datos=None):
    cuerpo = None if datos is None else json.dumps(datos).encode('utf-8')
    pedido = urllib.request.Request(url + ruta, data=cuerpo, method='GET' if datos is None else 'POST',
                                    headers={'Content-Type': 'application/json'} if datos is not None else {})
    with SIN_PROXY.open(pedido, timeout=5) as respuesta:
        return json.loads(respuesta.read().decode('utf-8'))


def interpretar(args):
    datos = {}
    for argumento in args:
        if argumento == 'normal':
            datos.update(NORMAL, fallas=[])
            continue
        clave, _, valor = argumento.partition('=')
        if clave == 'falla' and valor in ('nivel', 'temperatura', 'ph', 'luz', 'caudal'):
            datos.setdefault('fallas', []).append(valor)
        elif clave in NORMAL and clave != 'fallas' and valor:
            datos[clave] = float(valor.replace(',', '.'))
        else:
            sys.exit(f'No se reconoce «{argumento}». Ejecute «python simular.py» para ver los ejemplos.')
    return datos


def resumen(estado):
    lecturas = estado.get('lecturas') or {}
    valores = ', '.join(f'{v} {m["valor"]}' if m and m.get('valida') else f'{v} sin dato'
                        for v, m in lecturas.items() if v in NORMAL)
    salidas = estado.get('salidas') or {}
    print('Lecturas:', valores)
    print('Bomba:', 'encendida' if salidas.get('bomba') else 'apagada',
          '| Calefactor:', 'encendido' if salidas.get('calefactor') else 'apagado',
          '(automático)' if salidas.get('automatico') else '(manual)')
    for alerta in estado.get('alertas') or []:
        print('Alerta:', alerta.get('detalle'))


PAGINA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Simulador del banco EcoAcuario</title>
<style>
 body{font-family:Arial,sans-serif;margin:0;background:#eef4f1;color:#183b30}
 header{background:#1f5c4a;color:#fff;padding:14px 18px}
 header h1{font-size:20px;margin:0} header p{margin:4px 0 0;font-size:13px;opacity:.85}
 main{padding:14px 18px;max-width:760px}
 h2{font-size:15px;margin:18px 0 8px}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px}
 button{font-size:15px;padding:14px 12px;border:0;border-radius:10px;background:#fff;color:#183b30;
        box-shadow:0 1px 3px #0002;cursor:pointer;text-align:left;line-height:1.3}
 button b{display:block;font-size:16px} button span{font-size:13px;color:#4c6b61}
 button:hover{background:#dff0e8} button.normal{background:#1f5c4a;color:#fff} button.normal span{color:#d5ebe2}
 #estado{background:#fff;border-radius:10px;padding:12px 14px;box-shadow:0 1px 3px #0002;font-size:14px;line-height:1.6}
 .alerta{color:#b3261e;font-weight:bold} .nota{font-size:13px;color:#4c6b61}
</style></head><body>
<header><h1>Simulador del banco EcoAcuario</h1>
<p>Solo para pruebas y demostración: cambia las lecturas del banco simulado (ecoacuario.py --simulado).</p></header>
<main>
<div id="estado">Conectando…</div>
<h2>Temperatura</h2><div class="grid">
 <button data-c='{"temperatura":22.5}'><b>Agua fría · 22,5 °C</b><span>El calefactor automático se enciende</span></button>
 <button data-c='{"temperatura":25.5}'><b>Agua tibia · 25,5 °C</b><span>El calefactor automático se apaga</span></button>
 <button data-c='{"temperatura":27}'><b>Agua caliente · 27 °C</b><span>Alerta y calefactor bloqueado</span></button>
</div>
<h2>Nivel, pH y luz</h2><div class="grid">
 <button data-c='{"nivel":22}'><b>Nivel bajo · 22 cm</b><span>Alerta; se bloquean la bomba y el calefactor</span></button>
 <button data-c='{"ph":8.3}'><b>pH alto · 8,3</b><span>Alerta de pH</span></button>
 <button data-c='{"luz":10}'><b>Poca luz · 10 %</b><span>Como tapar el sensor de luz</span></button>
 <button data-c='{"fallas":["temperatura"]}'><b>Falla del sensor de temperatura</b><span>Sin lectura: alerta y calefactor bloqueado</span></button>
</div>
<h2>Volver</h2><div class="grid">
 <button class="normal" data-c='{"nivel":31,"temperatura":23.4,"ph":7,"luz":65,"caudal":6,"fallas":[]}'>
  <b>Todo normal</b><span>Valores iniciales del banco simulado</span></button>
</div>
<p class="nota">El calefactor reacciona a la temperatura solo en modo Automático (aplicación &gt; Control).</p>
</main>
<script>
const $e = document.getElementById('estado');
function mostrar(e) {
  if (!e || !e.lecturas) { $e.textContent = 'Sin conexión con la aplicación EcoAcuario'; return; }
  const v = (k, u, d) => { const m = e.lecturas[k]; return m && m.valida ? m.valor.toFixed(d).replace('.', ',') + u : '--'; };
  const s = e.salidas || {};
  const alertas = (e.alertas || []).map(a => '<div class="alerta">⚠ ' + a.detalle + '</div>').join('');
  $e.innerHTML = '<b>Lecturas:</b> ' + v('temperatura', ' °C', 1) + ' · pH ' + v('ph', '', 1) + ' · nivel ' + v('nivel', ' cm', 0) +
    ' · luz ' + v('luz', ' %', 0) + '<br><b>Bomba:</b> ' + (s.bomba ? 'encendida' : 'apagada') +
    ' · <b>Calefactor:</b> ' + (s.calefactor ? 'encendido' : 'apagado') + (s.automatico ? ' (automático)' : ' (manual)') +
    (alertas || '<div>Sin alertas</div>');
}
async function pedir(ruta, datos) {
  try {
    const r = await fetch(ruta, datos ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: datos} : {});
    mostrar(await r.json());
  } catch (err) { mostrar(null); }
}
document.querySelectorAll('button[data-c]').forEach(b => b.onclick = () => pedir('cambiar', b.dataset.c));
pedir('estado'); setInterval(() => pedir('estado'), 2000);
</script></body></html>"""


def panel(url):
    """Página local con botones; reenvía cada cambio a /api/simulador de la aplicación."""
    import webbrowser
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Manejador(BaseHTTPRequestHandler):
        def responder(self, codigo, cuerpo, tipo='application/json; charset=utf-8'):
            datos = cuerpo.encode('utf-8')
            self.send_response(codigo)
            self.send_header('Content-Type', tipo)
            self.send_header('Content-Length', str(len(datos)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(datos)

        def do_GET(self):
            if self.path == '/':
                self.responder(200, PAGINA, 'text/html; charset=utf-8')
            elif self.path == '/estado':
                self.reenviar(None)
            else:
                self.responder(404, '{}')

        def do_POST(self):
            if self.path != '/cambiar':
                return self.responder(404, '{}')
            largo = int(self.headers.get('Content-Length') or 0)
            try:
                datos = json.loads(self.rfile.read(largo).decode('utf-8'))
                if not isinstance(datos, dict):
                    raise ValueError
            except ValueError:
                return self.responder(400, '{}')
            self.reenviar(datos)

        def reenviar(self, datos):
            try:
                estado = pedir(url, '/api/estado' if datos is None else '/api/simulador', datos)
                self.responder(200, json.dumps(estado))
            except (OSError, ValueError):
                self.responder(502, '{}')

        def log_message(self, *args):
            pass

    servidor = ThreadingHTTPServer(('127.0.0.1', PUERTO_PANEL), Manejador)
    direccion = f'http://127.0.0.1:{PUERTO_PANEL}'
    print(f'Panel del simulador en {direccion} (conectado a {url}). Cerrar con Ctrl+C.')
    webbrowser.open(direccion)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()


def main(args):
    url = 'http://127.0.0.1:5000'
    if args[:1] == ['--url'] and len(args) > 1:
        url, args = args[1], args[2:]
    url = normalizar(url)
    if not args:
        print(__doc__)
        return
    if args == ['panel']:
        panel(url)
        return
    try:
        resumen(pedir(url, '/api/simulador', interpretar(args)))
    except urllib.error.HTTPError as error:
        sys.exit(f'La aplicación respondió {error.code}. ¿Se inició con «python ecoacuario.py --simulado»?')
    except OSError as error:
        sys.exit(f'No se pudo conectar con {url}: {error}')


if __name__ == '__main__':
    main(sys.argv[1:])
