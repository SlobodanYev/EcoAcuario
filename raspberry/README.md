# Raspberry Pi 4B y GrovePi+

La carpeta `raspberry` contiene todo lo necesario para ejecutar el servidor. Copia la carpeta completa a la Raspberry Pi, incluidas las subcarpetas `web` y `pruebas`. Si actualizas un banco en uso, detén el programa y conserva su `config.json` y su base `ecoacuario.db`.

## Conexiones del banco

Con la Raspberry Pi apagada, conecta los módulos a la placa GrovePi+.

| Puerto | Componente | Función |
| --- | --- | --- |
| D8 | Ultrasónico Grove | Distancia desde el sensor hasta la superficie |
| D3 | DHT11 | Temperatura ambiente |
| A1 | PH-4502C | Señal analógica de la sonda de pH por la salida Po |
| A0 | Sensor de luz Grove | Iluminación relativa |
| D2 | Relé | Orden de encendido de la bomba |
| D4 | LED | Orden de encendido del calefactor |

El caudalímetro YF-S201 es opcional. El ajuste `"puerto_caudal": null` lo mantiene deshabilitado en el banco. El simulador permite probar la lógica de caudal sin conectarlo.

## Instalación

Habilita I²C en `sudo raspi-config`. Desde la carpeta `raspberry`, comprueba que la placa responda en la dirección `04` y prepara el entorno de Python.

```bash
sudo apt install -y i2c-tools python3-venv
i2cdetect -y 1
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 ecoacuario.py prueba
```

El diagnóstico toma lecturas y activa el relé y el LED por separado durante dos segundos. Hazlo solo con las salidas de demostración, sin cargas de potencia. Los resultados quedan en `resultados/`.

## Calibración y puesta en marcha

Los voltajes de [config.json](config.json) corresponden a la configuración del banco del equipo. Cada sonda requiere su propia calibración. Con el servidor detenido, registra primero la solución neutra y luego la ácida. Enjuaga la sonda entre soluciones.

```bash
python3 ecoacuario.py calibrar-ph 7
python3 ecoacuario.py calibrar-ph 4
python3 ecoacuario.py
```

Si el tampón neutro indica 6,86, usa `6.86` en lugar de `7`. Comprueba el resultado con una referencia independiente antes de interpretar el pH.

Abre en el celular la dirección que imprime el programa. Ambos equipos deben estar en la misma red de confianza. El prototipo permite enviar órdenes sin iniciar sesión. Mantén el puerto 5000 dentro de esa red.

En **Límites** guarda la altura del sensor al fondo y pulsa **Medir ahora** en **Estado**. El nivel se calcula restando la distancia al agua de la altura de montaje. Por ejemplo, si el sensor está a 45 cm del fondo y detecta la superficie a 14 cm, el nivel es 31 cm. La opción **Altura al 100 %** permite ver también el porcentaje de llenado.

Las lecturas automáticas se toman cada 15 minutos. Los resultados del kit de amonio, nitrito y nitrato se ingresan a mano. Con el DHT11, la estimación de amoníaco libre requiere además la temperatura de la muestra medida con un termómetro y un pH vigente.

Para detener el servidor usa **Ctrl+C**. Al abrir otra terminal activa de nuevo el entorno con `source .venv/bin/activate`.

## Verificación

```bash
python3 pruebas/ejecutar.py
```

Las pruebas usan entradas controladas y se pueden ejecutar sin el GrovePi+. El resumen queda en `pruebas/resultados_pruebas.json`. La aplicación separa el historial del banco (`ecoacuario.db`) del historial de simulación (`ecoacuario_simulado.db`).

## Organización del programa

| Archivo | Responsabilidad |
| --- | --- |
| [ecoacuario.py](ecoacuario.py) | Inicio del servidor, diagnóstico y calibración |
| [hardware.py](hardware.py) | Comunicación I²C y banco simulado |
| [nucleo.py](nucleo.py) | Cálculo de nivel, validación, alertas y bloqueos |
| [servicio.py](servicio.py) | Coordinación de las lecturas y las órdenes |
| [repositorio.py](repositorio.py) | Historial, eventos y configuración en SQLite |
| [api.py](api.py) | Rutas HTTP de Flask |
| [web/index.html](web/index.html) | Estado, Historial, Límites, Alertas y Control |

[Manual de usuario](../docs/Manual_de_usuario.pdf) · [Volver a EcoAcuario](../README.md)
