"""API web (Flask) y entrega de la aplicación para el celular."""
from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

WEB = Path(__file__).resolve().parent / 'web'


def crear_app(servicio, simulador=None):
    app = Flask(__name__, static_folder=None)

    def estado():
        return dict(servicio.estado(), simulado=simulador is not None)

    def cuerpo():
        datos = request.get_json(silent=True)
        if not isinstance(datos, dict):
            raise ValueError('Se esperaba un objeto JSON')
        return datos

    @app.after_request
    def sin_cache(respuesta):
        respuesta.headers['Cache-Control'] = 'no-store'
        return respuesta

    @app.errorhandler(ValueError)
    def solicitud_no_valida(error):
        return jsonify({'aceptada': False, 'motivo': str(error)}), 400

    # app.route con methods funciona en Flask 1.x y 2.x (Buster puede traer Flask 1.0)
    @app.route('/', methods=['GET'])
    def inicio():
        return send_from_directory(str(WEB), 'index.html')

    @app.route('/api/estado', methods=['GET'])                # CU-02
    def ver_estado():
        return jsonify(estado())

    @app.route('/api/medir', methods=['POST'])                # CU-01, «Medir ahora»
    def medir():
        servicio.medir('aplicación')
        return jsonify(estado())

    @app.route('/api/historial', methods=['GET'])             # CU-03
    def historial():
        return jsonify(servicio.historial(request.args.get('variable', 'temperatura'),
                                          float(request.args.get('horas', 24))))

    @app.route('/api/alertas', methods=['GET'])               # CU-05
    def alertas():
        return jsonify(servicio.alertas())

    @app.route('/api/configuracion', methods=['PUT'])         # CU-04
    def configurar():
        aceptada, motivo = servicio.configurar(cuerpo())
        return jsonify({'aceptada': aceptada, 'motivo': motivo, 'estado': estado()}), 200 if aceptada else 400

    @app.route('/api/orden', methods=['POST'])                # CU-06
    def ordenar():
        datos = cuerpo()
        aceptada, motivo = servicio.ordenar(datos.get('salida'), datos.get('encender'))
        return jsonify({'aceptada': aceptada, 'motivo': motivo, 'estado': estado()})

    @app.route('/api/calidad', methods=['POST'])              # CU-01, análisis manual del agua (RF-13)
    def calidad():
        resultado = servicio.registrar_calidad(cuerpo())
        return jsonify({'aceptada': True, 'resultado': resultado, 'estado': estado()})

    @app.route('/api/modo', methods=['POST'])                 # CU-06, modo del calefactor
    def modo():
        servicio.cambiar_modo(cuerpo().get('automatico'))
        return jsonify({'aceptada': True, 'estado': estado()})

    if simulador is not None:                     # solo en modo simulado, para pruebas y demostración
        @app.route('/api/simulador', methods=['POST'])
        def simular():
            datos = cuerpo()
            for variable in ('nivel', 'temperatura', 'ph', 'luz', 'caudal'):
                if variable in datos:
                    simulador.valores[variable] = float(datos[variable])
            simulador.fallas = set(datos.get('fallas', simulador.fallas))
            servicio.medir('simulador')
            return jsonify(estado())

    return app
