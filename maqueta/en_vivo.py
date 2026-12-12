"""EcoAcuario en vivo: la maqueta VR muestra el estado de la aplicación EcoAcuario.

Se abre con Probar_EcoAcuario_VR_Fluido.cmd. Cada 0,7 s consulta GET /api/estado, la misma API
que usa la aplicación del celular, y refleja en la escena "EcoAcuario - Recorrido":
  - bomba encendida: flechas de flujo por las tuberías, chorro de retorno, ondas y microburbujas;
  - calefactor encendido: la resistencia se pone incandescente y alumbra el agua;
  - pantalla del gabinete: temperatura, pH, nivel, luz, estado de las salidas y alertas.
La aplicación puede correr en la Raspberry Pi o en un computador con «python ecoacuario.py --simulado».
Los cambios valen solo para la sesión: antes de guardar el .blend se restaura la maqueta original.
"""
import json
import os
import threading
import time
import urllib.request

import bpy

ESCENA = 'EcoAcuario - Recorrido'
CLAVE = 'ecoacuario_en_vivo'
PERIODO_CONSULTA = 0.7          # s entre consultas a /api/estado
VIGENCIA_DATOS = 5.0            # s sin respuesta antes de mostrar «sin conexión»
ANCHO_PANTALLA = 0.19           # m útiles de la pantalla del gabinete (Display_panel mide 0,215 m)
SUBIDA_S, BAJADA_S = 1.5, 1.0   # tiempo en que la resistencia se enciende y se apaga

CHORRO = ('Chorro_retorno_animado', 'Agua_visible_en_retorno')
PREFIJOS_CHORRO = ('Onda_retorno', 'Impacto_retorno_microburbuja')
GUIAS_FLUJO = '17 / Guia de flujo OPCIONAL'     # flechas turquesa que recorren las tuberías
CALENTADOR = 'Calentador_cuerpo'
PANTALLA = ('Monitor_datos', 'Monitor_datos.001', 'Monitor_datos.002', 'Monitor_datos.003')
COLOR_ALERTA = (1.0, 0.30, 0.22, 1.0)
COLOR_BRASA = (1.0, 0.30, 0.05, 1.0)


def direccion():
    url = os.environ.get('ECOACUARIO_URL', '').strip() or 'http://127.0.0.1:5000'
    if '://' not in url:
        url = 'http://' + url
    if url.count(':') == 1:                 # solo la IP: se agrega el puerto de la aplicación
        url += ':5000'
    return url.rstrip('/')


class Lector(threading.Thread):
    """Consulta la API en un hilo aparte para que Blender y el visor no se detengan."""

    def __init__(self, url):
        super().__init__(daemon=True)
        self.url, self.activo = url, True
        self.estado, self.instante, self.error = None, 0.0, 'Conectando'
        self.abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # red local, sin proxy

    def run(self):
        while self.activo:
            inicio = time.monotonic()
            try:
                with self.abridor.open(self.url + '/api/estado', timeout=2) as respuesta:
                    datos = json.loads(respuesta.read().decode('utf-8'))
                self.estado, self.instante, self.error = datos, time.monotonic(), None
            except Exception as error:
                self.error = str(getattr(error, 'reason', error)) or type(error).__name__
            time.sleep(max(0.1, PERIODO_CONSULTA - (time.monotonic() - inicio)))


def numero(valor, decimales=1):
    return f'{valor:.{decimales}f}'.replace('.', ',')


def lectura(estado, variable, decimales=1):
    m = (estado.get('lecturas') or {}).get(variable)
    if not m or not m.get('valida') or not m.get('vigente') or m.get('valor') is None:
        return '--'
    return numero(m['valor'], decimales)


def textos_pantalla(estado):
    """Cuatro líneas de la pantalla y si la última debe verse como alerta."""
    salidas = estado.get('salidas') or {}
    origen = 'BANCO SIMULADO' if estado.get('simulado') else 'EN VIVO · RASPBERRY PI'
    medidas = (f'{lectura(estado, "temperatura")} °C  |  pH {lectura(estado, "ph")}  |  '
               f'{lectura(estado, "nivel", 0)} cm')
    bomba = 'BOMBA ENCENDIDA' if salidas.get('bomba') else 'BOMBA APAGADA'
    calefactor = 'CALEFACTOR ENCENDIDO' if salidas.get('calefactor') else 'CALEFACTOR APAGADO'
    alertas = estado.get('alertas') or []
    if alertas:
        detalle = alertas[0].get('detalle', '').split(' (')[0]
        extra = f'  (+{len(alertas) - 1})' if len(alertas) > 1 else ''
        return (origen, medidas, f'{bomba}  ·  {calefactor}', f'ALERTA · {detalle}{extra}'), True
    return (origen, medidas, f'{bomba}  ·  {calefactor}', f'LUZ {lectura(estado, "luz", 0)} %  ·  SIN ALERTAS'), False


def principled(material):
    if material is None or material.node_tree is None:
        return []
    return [n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED']


def fijar(material, entrada, valor):
    for nodo in principled(material):
        socket = nodo.inputs.get(entrada)
        if socket is not None and not socket.is_linked:
            socket.default_value = valor


class EnVivo:
    def __init__(self):
        self.url = direccion()
        self.escena = bpy.data.scenes.get(ESCENA) or bpy.context.scene
        objetos = self.escena.objects
        self.chorro = [o for o in objetos if o.name in CHORRO or o.name.startswith(PREFIJOS_CHORRO)]
        self.calentador = objetos.get(CALENTADOR)
        self.pantalla = [objetos.get(n) for n in PANTALLA]
        self.guias = bpy.data.collections.get(GUIAS_FLUJO)
        self.original = {
            'chorro': {o.name: (o.hide_viewport, o.hide_render) for o in self.chorro},
            'guias': (self.guias.hide_viewport, self.guias.hide_render) if self.guias else None,
            'pantalla': {o.name: (o.data.body, tuple(o.scale), [(s.link, s.material) for s in o.material_slots])
                         for o in self.pantalla if o},
        }
        self.materiales, self.luz, self.preparado = {}, None, False
        self.brillo, self.mostrado, self.salidas = 0.0, None, None
        self.inicio = self.ultimo_tic = time.monotonic()
        self.lector = Lector(self.url)
        self.lector.start()

    # ---------- preparación: materiales propios y luz, asignados desde el inicio ----------
    # Así, encender o apagar solo cambia valores y EEVEE no recompila sombreadores durante la demostración.
    def _copia_propia(self, objeto, nombre):
        if objeto is None or not objeto.material_slots or objeto.material_slots[0].material is None:
            return None
        material = self.materiales.get(nombre)
        if material is None:
            material = objeto.material_slots[0].material.copy()
            material.name = nombre
            self.materiales[nombre] = material
        slot = objeto.material_slots[0]
        slot.link = 'OBJECT'
        slot.material = material
        return material

    def preparar(self):
        brasa = self._copia_propia(self.calentador, 'EnVivo_calentador')
        fijar(brasa, 'Emission Color', COLOR_BRASA)
        fijar(brasa, 'Emission Strength', 0.0)
        for i in (0, 3):                                     # líneas que pueden verse en rojo
            texto = self._copia_propia(self.pantalla[i], f'EnVivo_pantalla_{i}')
            if texto is not None and f'color_{i}' not in self.materiales:
                nodo = next(iter(principled(texto)), None)
                self.materiales[f'color_{i}'] = (tuple(nodo.inputs['Base Color'].default_value),
                                                 tuple(nodo.inputs['Emission Color'].default_value),
                                                 nodo.inputs['Emission Strength'].default_value) if nodo else None
        if self.calentador is not None and self.luz is None:
            datos = bpy.data.lights.new('EnVivo_luz_calefactor', 'POINT')
            datos.color, datos.energy, datos.shadow_soft_size = COLOR_BRASA[:3], 0.0, 0.03
            datos.use_shadow = False
            self.luz = bpy.data.objects.new('EnVivo_luz_calefactor', datos)
            self.luz.location = self.calentador.matrix_world.translation
            self.escena.collection.objects.link(self.luz)
        self.preparado = True

    def restaurar(self):
        """Deja la maqueta como estaba (antes de guardar o al detener)."""
        for o in self.chorro:
            o.hide_viewport, o.hide_render = self.original['chorro'][o.name]
        if self.guias is not None:
            self.guias.hide_viewport, self.guias.hide_render = self.original['guias']
        for o in self.pantalla:
            if o is None:
                continue
            cuerpo, escala, slots = self.original['pantalla'][o.name]
            o.data.body, o.scale = cuerpo, escala
            for slot, (link, material) in zip(o.material_slots, slots):
                slot.link = 'OBJECT'
                slot.material = material if link == 'OBJECT' else None
                slot.link = link
        if self.calentador is not None and self.calentador.material_slots:
            slot = self.calentador.material_slots[0]
            slot.link = 'OBJECT'
            slot.material = None
            slot.link = 'DATA'
        if self.luz is not None:
            datos = self.luz.data
            bpy.data.objects.remove(self.luz)
            bpy.data.lights.remove(datos)
            self.luz = None
        for nombre, material in list(self.materiales.items()):
            if isinstance(material, bpy.types.Material):
                bpy.data.materials.remove(material)
                del self.materiales[nombre]
        self.preparado, self.brillo, self.mostrado = False, 0.0, None   # el próximo tic aplica todo de nuevo

    # ---------- efectos ----------
    def bomba(self, encendida):
        for o in self.chorro:
            o.hide_viewport = o.hide_render = not encendida
        if self.guias is not None:
            self.guias.hide_viewport = self.guias.hide_render = not encendida

    def calefactor(self, brillo):
        fijar(self.materiales.get('EnVivo_calentador'), 'Emission Strength', 8.0 * brillo)
        if self.luz is not None:
            self.luz.data.energy = 4.0 * brillo

    def escribir_pantalla(self, lineas, alerta):
        for i, (o, texto) in enumerate(zip(self.pantalla, lineas)):
            if o is None:
                continue
            o.data.body = texto
            aumento = 1.3 if i == 3 else 1.0       # la línea de alertas era la más pequeña
            o.scale = [v * aumento for v in self.original['pantalla'][o.name][1]]
            colores = self.materiales.get(f'color_{i}')
            if colores:
                rojo = alerta and (i == 3 or lineas[0] == 'SIN CONEXIÓN')
                material = self.materiales[f'EnVivo_pantalla_{i}']
                fijar(material, 'Base Color', COLOR_ALERTA if rojo else colores[0])
                fijar(material, 'Emission Color', COLOR_ALERTA if rojo else colores[1])
                fijar(material, 'Emission Strength', max(colores[2], 1.5) if rojo else colores[2])
        self._capa().update()
        for o in self.pantalla:                   # las líneas largas se achican para caber en la pantalla
            if o is not None and o.dimensions.x > ANCHO_PANTALLA:
                o.scale = [v * ANCHO_PANTALLA / o.dimensions.x for v in o.scale]

    def _capa(self):
        for ventana in bpy.context.window_manager.windows:
            if ventana.scene == self.escena:
                return ventana.view_layer
        return self.escena.view_layers[0]

    # ---------- ciclo principal ----------
    def tic(self):
        ahora = time.monotonic()
        dt, self.ultimo_tic = ahora - self.ultimo_tic, ahora
        lector = self.lector
        conectado = lector.estado is not None and ahora - lector.instante < VIGENCIA_DATOS
        if not self.preparado:
            if not conectado and ahora - self.inicio < 4:
                return                            # primera consulta en curso: la maqueta queda como estaba
            self.preparar()
        if conectado:
            estado = lector.estado
            lineas, alerta = textos_pantalla(estado)
            salidas = estado.get('salidas') or {}
            self.salidas = (bool(salidas.get('bomba')), bool(salidas.get('calefactor')))
        else:
            servidor = self.url.split('://', 1)[-1]
            lineas, alerta = ('SIN CONEXIÓN', f'Esperando datos de {servidor}', 'REVISE LA RED Y LA IP',
                              'LA MAQUETA CONSERVA EL ÚLTIMO ESTADO'), True
        if (lineas, alerta, self.salidas) != self.mostrado:
            self.escribir_pantalla(lineas, alerta)
            if self.salidas is not None:
                self.bomba(self.salidas[0])
            self.mostrado = (lineas, alerta, self.salidas)
        objetivo = 1.0 if self.salidas and self.salidas[1] else 0.0
        if self.brillo != objetivo:               # la resistencia se enciende y se apaga en forma gradual
            paso = min(dt, 1.0) / (SUBIDA_S if objetivo > self.brillo else -BAJADA_S)
            self.brillo = min(1.0, max(0.0, self.brillo + paso))
            self.calefactor(self.brillo)

    def detener(self):
        self.lector.activo = False
        self.restaurar()


def reproducir_animacion():
    """El agua, los peces, las ondas y las flechas están animados: se inicia la reproducción si está detenida."""
    wm = bpy.context.window_manager
    if not wm.windows or any(w.screen.is_animation_playing for w in wm.windows):
        return
    ventana = wm.windows[0]
    area = next((a for a in ventana.screen.areas if a.type == 'VIEW_3D'), ventana.screen.areas[0])
    with bpy.context.temp_override(window=ventana, area=area):
        bpy.ops.screen.animation_play()


def _antes_de_guardar(*_):
    actual = bpy.app.driver_namespace.get(CLAVE)
    if actual is not None:
        actual.restaurar()


def _ciclo():
    actual = bpy.app.driver_namespace.get(CLAVE)
    if actual is None:
        return None
    try:
        actual.tic()
    except ReferenceError:                        # se abrió otro archivo
        actual.lector.activo = False
        bpy.app.driver_namespace.pop(CLAVE, None)
        return None
    return 0.1


def _iniciar():
    anterior = bpy.app.driver_namespace.pop(CLAVE, None)
    if anterior is not None:                     # el script se ejecutó de nuevo
        anterior.detener()
    actual = EnVivo()
    bpy.app.driver_namespace[CLAVE] = actual
    lista = bpy.app.handlers.save_pre
    for f in [f for f in lista if getattr(f, '__name__', '') == '_antes_de_guardar']:
        lista.remove(f)
    lista.append(_antes_de_guardar)
    print(f'EcoAcuario en vivo: consultando {actual.url}/api/estado')
    if not bpy.app.background:
        bpy.app.timers.register(_ciclo, first_interval=1.5)
        bpy.app.timers.register(lambda: reproducir_animacion() or None, first_interval=2.0)
    return actual


if __name__ == '__main__':
    _iniciar()
