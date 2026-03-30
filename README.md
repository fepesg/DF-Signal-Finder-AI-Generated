# DF Signal Finder
### Aplicación de Radiogoniometría (Direction Finding) por potencia de señal

---

## 📋 Descripción

Herramienta profesional para localizar la dirección de emisores de radio mediante:

- **Rotor Rot1Prog** (solo azimut, por puerto COM a velocidad configurable)
- **SDRconnect de Airspy** (API REST + WebSocket para espectro en tiempo real)
- **Escaneo automático**: barre el rango configurado, mide potencia en cada posición, halla el pico
- **Programación**: lanza escaneos automáticos por cron o a una hora específica
- **Analizador de espectro en tiempo real** + Waterfall
- **Diagrama polar** del patrón de señal con historial de escaneos
- **Modo simulado** sin hardware (para pruebas y desarrollo)

---

## 🚀 Instalación

### Requisitos
- Python 3.9 o superior
- Windows 10/11 (o Linux/macOS con adaptación del puerto COM → /dev/ttyUSBx)

### Pasos

```bash
# 1. Clonar / descomprimir el proyecto
cd df_signal_app

# 2. Crear entorno virtual (recomendado)
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux/macOS

# 3. Instalar dependencias
pip install -r requirements.txt

# 4. Ejecutar
python main.py
```

---

## ⚙️ Configuración inicial

1. Pulsa **⚙ Config** en la barra de herramientas
2. **Pestaña Rotor**:
   - **Puerto COM**: selecciona el puerto donde está conectado el Rot1Prog
   - **Velocidad (baud)**: normalmente 9600 (consulta la documentación de tu controlador)
   - **Azimut mínimo / máximo**: limita el rango de giro (ej. 90°–180° para un mástil)
   - **Paso de escaneo**: resolución angular (ej. 5°)
   - **Tiempo en posición**: segundos que espera el rotor en cada paso para medir
   - **Offset antena**: corrección de montaje (si la antena no apunta al Norte)
3. **Pestaña SDR / SDRconnect**:
   - **URL SDRconnect**: por defecto `http://localhost:9901`
   - **WebSocket URL**: por defecto `ws://localhost:9901/api/v1/spectrum`
   - Ajusta frecuencia, ganancia, squelch y tamaño de FFT
4. Pulsa **OK** para guardar (se graba en `df_config.json`)

---

## 🔌 Conexión

| Botón | Descripción |
|-------|-------------|
| 📡 Conectar SDR | Conecta con SDRconnect real (debe estar corriendo) |
| 🔬 SDR Simulado | Genera espectro sintético (para pruebas) |
| 🔄 Conectar Rotor | Abre el puerto COM Rot1Prog |
| 🎮 Rotor Simulado | Simula movimiento del rotor (para pruebas) |

> **Tip**: usa los modos simulados combinados para probar la app sin hardware.  
> La señal simulada proviene de 135° para que puedas ver el pico polar.

---

## ▶ Uso básico

### Escaneo manual
1. Conecta SDR y Rotor
2. Configura el rango de azimut en el panel derecho (puede cambiarse en cualquier momento)
3. Pulsa **▶ INICIAR ESCANEO**
4. El rotor recorrerá el rango, midiendo potencia en cada paso
5. Al terminar verás:
   - El **ángulo de máxima potencia** en el panel de resultados
   - El **diagrama polar** con el patrón de señal
   - Datos de SNR, piso de ruido y duración del escaneo

### Control manual del rotor
- Arrastra el **dial circular** para mover el rotor
- O escribe el azimut y pulsa **→ Mover**
- Pulsa **⛔ PARAR ROTOR** para detención inmediata

### Escaneos programados
1. Pulsa **🕐 Programar**
2. Crea tareas con expresión cron:
   - `0 8 * * *` → cada día a las 08:00
   - `*/30 * * * *` → cada 30 minutos
   - `0 6,12,18 * * *` → a las 6h, 12h y 18h
3. O programa una única ejecución con fecha/hora exacta
4. Las tareas persisten entre sesiones (guardadas en `df_config.json`)

---

## 📡 Protocolo Rot1Prog

El controlador Rot1Prog usa RS-232 ASCII:

| Comando | Envía | Respuesta |
|---------|-------|-----------|
| Consultar posición | `C2\r\n` | `+XXXXX+00000\r\n` |
| Mover a azimut | `M XXX.X\r\n` | (sin respuesta) |
| Parar | `S\r\n` | (sin respuesta) |

Si tu controlador usa un formato diferente, edita `_query_position()` y `_exec_cmd()` en `rotor_controller.py`.

---

## 📡 API SDRconnect

La app usa estos endpoints REST de SDRconnect:

| Operación | Método | Ruta |
|-----------|--------|------|
| Iniciar radio | GET | `/api/v1/radio/start` |
| Parar radio | GET | `/api/v1/radio/stop` |
| Obtener/poner frecuencia | GET/POST | `/api/v1/radio/frequency` |
| Obtener/poner ganancia | GET/POST | `/api/v1/radio/gain` |
| Espectro snapshot | GET | `/api/v1/spectrum` |
| Espectro streaming | WebSocket | `/api/v1/spectrum` |

Si tu versión de SDRconnect usa rutas distintas, ajusta las constantes al principio de `sdr_client.py`.

---

## 📁 Archivos generados

| Archivo | Descripción |
|---------|-------------|
| `df_config.json` | Configuración de la aplicación |
| `scan_results/scan_*.json` | Resultado completo de cada escaneo |
| `scan_results/scan_*.csv` | Datos azimut/potencia en CSV (para Excel, etc.) |

---

## 🔧 Solución de problemas

| Problema | Solución |
|----------|----------|
| SDRconnect no accesible | Verifica que SDRconnect esté corriendo y el puerto/URL sean correctos |
| Rotor no responde | Comprueba el número de puerto COM, velocidad en baudios y cable |
| Sin espectro en tiempo real | El WebSocket puede estar en una ruta distinta; usa el polling HTTP como fallback |
| Escaneo muy lento | Reduce el tiempo de posición (dwell) o el número de promedios |
| Pico incorrecto | Ajusta el offset de antena o el umbral mínimo de SNR en Config → DF |

---

## 📦 Estructura del proyecto

```
df_signal_app/
├── main.py                  # Punto de entrada + tema oscuro
├── config.py                # Gestión de configuración (JSON)
├── rotor_controller.py      # Protocolo Rot1Prog + simulador
├── sdr_client.py            # Cliente SDRconnect REST+WS + simulador
├── df_engine.py             # Motor DF: escaneo, integración, resultados
├── scheduler_module.py      # Programador APScheduler
├── ui/
│   ├── main_window.py       # Ventana principal
│   ├── spectrum_widget.py   # Analizador de espectro + waterfall
│   ├── polar_widget.py      # Diagrama polar DF
│   ├── config_dialog.py     # Diálogo de configuración
│   └── scheduler_dialog.py  # Diálogo del programador
├── requirements.txt
└── README.md
```

---

## 📜 Licencia

MIT – uso libre para proyectos personales y profesionales.
