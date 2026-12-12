# EcoAcuario

**Proyecto II · Ingeniería Civil en Computación e Informática · Universidad de Tarapacá**

Arica, diciembre de 2026

EcoAcuario propone aprovechar el agua de un acuario para cultivar lechugas. La bomba lleva el agua hasta las raíces y el retorno pasa por un biofiltro antes de volver al acuario.

El prototipo reúne un banco de sensores conectado a una Raspberry Pi 4B, una aplicación web para el celular y una maqueta en Blender. Al encender la bomba desde el celular, se activa el relé del banco y en la maqueta se ve el recorrido del agua.

[Manual de usuario](docs/Manual_de_usuario.pdf) · [Presentación final](docs/Presentacion_final.pdf) · [Conexiones del banco](raspberry/README.md) · [Recorrido en Blender](maqueta/README.md)

![Maqueta de EcoAcuario en un balcón de Arica con el cultivo sobre el acuario y el Morro al fondo](docs/EcoAcuario.jpg)

## Probar la aplicación sin la Raspberry Pi

Con Python 3 instalado, descarga el proyecto desde **Code → Download ZIP**, descomprímelo y abre una terminal en la carpeta del proyecto. En Windows, ejecuta lo siguiente.

```powershell
py -m pip install Flask
py raspberry/ecoacuario.py --simulado
```

En Linux o macOS sustituye `py` por `python3`. Abre [http://127.0.0.1:5000](http://127.0.0.1:5000) y comprueba que aparezca **Simulado**. Mantén abierta la terminal mientras usas la aplicación.

### Demostración de nivel bajo

1. En **Estado**, comprueba que el nivel inicial sea de 31 cm. En **Control**, enciende la bomba.
2. En una segunda terminal, desde la misma carpeta, ejecuta `py maqueta/simular.py nivel=22`.
3. Revisa **Alertas** y **Control**. Al detectar 22 cm, por debajo del mínimo de 25 cm, el sistema apaga la bomba y bloquea ambas salidas.
4. Ejecuta `py maqueta/simular.py normal`. El nivel vuelve a 31 cm. Para reanudar la circulación, vuelve a encender la bomba desde **Control**.

Si tienes Blender 5.2, abre [el lanzador de la maqueta](maqueta/Probar_EcoAcuario_VR_Fluido.cmd) desde la carpeta descargada y pulsa **Enter**. Podrás observar el cambio de estado en la pantalla del gabinete y en el retorno del agua.

## Banco de pruebas

La [Raspberry Pi](raspberry/) toma las lecturas, aplica las reglas de control y guarda el historial en SQLite. El celular y [Blender](maqueta/) consultan el mismo servidor. La maqueta se puede cerrar sin interrumpir el monitoreo.

En el banco, el DHT11 mide la temperatura del aire, el relé representa la bomba y el LED representa el calefactor. El cultivo y la circulación del agua se muestran en el modelo 3D. La producción de lechugas y el ahorro de agua quedan por medir en una instalación física.

## Equipo

Dylan Calderón Álvarez · Alexander Pinto Rebolledo · Matias Suazo Marchese

Profesor guía · Diego Aracena Pizarro
