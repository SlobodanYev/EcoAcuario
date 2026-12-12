# Maqueta de EcoAcuario

La escena representa el acuario, la cama de cultivo y el biofiltro en un balcón de Arica. La pantalla del gabinete indica si los datos provienen de la Raspberry Pi o del banco simulado.

## Abrir el recorrido en Windows

1. Inicia [el servidor de la Raspberry Pi](../raspberry/README.md) o [la simulación en el computador](../README.md).
2. En la carpeta `maqueta`, abre `Probar_EcoAcuario_VR_Fluido.cmd`. El lanzador busca Blender 5.2 en su ubicación habitual. Si está instalado en otra ruta, define la variable `BLENDER_EXE` con la ruta completa de `blender.exe`.
3. Escribe la IP que muestra la aplicación en la Raspberry Pi. Si el servidor corre en el mismo computador, pulsa **Enter** sin escribir nada.
4. Comprueba que el gabinete diga **EN VIVO · RASPBERRY PI** o **BANCO SIMULADO**. En la aplicación, entra en **Control** y enciende la bomba. Aparecerán las guías de circulación y el chorro de retorno.

El lanzador abre `EcoAcuario_Realismo_VR_fluido.blend`, selecciona la vista del recorrido con [activar_vista.py](activar_vista.py) y conecta la escena mediante [en_vivo.py](en_vivo.py). Abrir solo el archivo de Blender permite examinar la escena sin conexión.

Para recorrerla con **Meta Quest 3**, conecta el visor al computador por Quest Link. Con la extensión VR Scene Inspection habilitada, abre el panel lateral de la vista 3D con **N** y elige **VR → Start VR Session**.

## Probar cambios en el banco simulado

Con el servidor iniciado con `--simulado`, abre otra terminal en la carpeta `maqueta` y ejecuta `py simular.py panel`. Se abrirá un panel de pruebas en [127.0.0.1:5001](http://127.0.0.1:5001). También puedes enviar los cambios por separado.

| Comando | Efecto con los límites iniciales |
| --- | --- |
| `py simular.py temperatura=22.5` | Con nivel normal y modo automático, se enciende el calefactor y la resistencia se ilumina. |
| `py simular.py temperatura=25.5` | El calefactor automático se apaga. |
| `py simular.py nivel=22` | Se bloquean la bomba y el calefactor por nivel bajo. |
| `py simular.py ph=8.3` | Se abre una alerta de pH alto. |
| `py simular.py normal` | Se restablecen las lecturas. La bomba requiere otra orden de encendido. |

Blender consulta `GET /api/estado` cada 0,7 segundos. La consulta lee el último estado disponible. Para obtener una lectura nueva del banco real, pulsa **Medir ahora** en la aplicación. Si pasan cinco segundos sin respuesta, el gabinete muestra **SIN CONEXIÓN** y conserva la última representación de las salidas. Comprueba la dirección y la red antes de interpretar la escena.

## Créditos del paisaje

El Morro y la ex Isla del Alacrán tienen proporciones adaptadas a la vista desde el balcón.

- Relieve adaptado de [Copernicus GLO-30](https://registry.opendata.aws/copernicus-dem/). Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.
- Costa y caminos de [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL 1.0.
- Cielo [Qwantani Noon](https://polyhaven.com/a/qwantani_noon_puresky) de Greg Zaal y Jarod Guest. Materiales [Rock Face](https://polyhaven.com/a/rock_face_03), [Aerial Sand](https://polyhaven.com/a/aerial_sand), [Concrete Floor](https://polyhaven.com/a/concrete_floor_02) y [Wood Table Worn](https://polyhaven.com/a/wood_table_worn) de Poly Haven, CC0.

[Volver a EcoAcuario](../README.md)
