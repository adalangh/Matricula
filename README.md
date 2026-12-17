# Validador de matrículas UNAD (v3)

Versión modularizada y organizada en carpetas, con consultas concurrentes,
caché/historial en SQLite, dashboard persistente, modo headless (CLI) y
notificaciones opcionales.

## Estructura

```
matricula_unad/
├── main.py              <- Punto de entrada. Correr esto.
├── index.html            <- Dashboard (se crea la primera vez, luego SIEMPRE se actualiza aquí)
├── core/                 <- Lógica de negocio
│   ├── config.py           Constantes y rutas (URLs, concurrencia, etc.)
│   ├── unad_client.py       Consultas al portal: concurrentes, con reintentos/backoff
│   ├── almacenamiento.py    SQLite: caché de resueltos + historial de corridas
│   ├── notificaciones.py    Webhook opcional cuando alguien paga
│   ├── excel_io.py          Lectura del Excel de entrada / escritura del de salida
│   ├── procesamiento.py     Orquesta todo lo anterior
│   └── dashboard.py         Genera/actualiza el dashboard HTML
├── ui/
│   └── gui.py             Ventanas Tkinter (solo en modo gráfico)
├── setup/
│   ├── dependencias.py     Verificación/instalación de pandas, requests, openpyxl
│   └── requirements.txt
└── data/                  <- Se crea sola al correr el script (no es código):
    ├── validacion_historial.sqlite3   Caché + historial de todas las corridas
    ├── validacion_resultados.xlsx     Último Excel de resultados
    └── respuestas_no_reconocidas.log  Log de respuestas que no calzaron con ningún patrón
```

Solo `main.py` e `index.html` quedan en la raíz; todo lo demás está agrupado
por responsabilidad. La carpeta `data/` no es código: se genera sola la
primera vez que corres el script y ahí es donde vive todo lo persistente.

## Instalación

```bash
pip install -r setup/requirements.txt
```

(Si no lo haces, `main.py` sigue intentando instalar automáticamente lo que
falte, igual que antes.)

## Uso

**Modo gráfico**, con cuadros de diálogo (ya NO pregunta dónde guardar el
HTML — siempre es `index.html` en la raíz):
```bash
python main.py
```

**Modo headless / servidor / cron**:
```bash
python main.py --excel estudiantes.xlsx --periodo 2204 --intervalo 5 --sin-gui
```

**Una sola corrida y salir**:
```bash
python main.py --excel estudiantes.xlsx --una-vez --sin-gui
```

## Persistencia entre ejecuciones (lo nuevo en v3)

Antes, cada vez que corrías el script te preguntaba dónde guardar el
dashboard, como si fuera uno nuevo. Ahora:

- **El dashboard es siempre el mismo archivo** (`index.html`, en la raíz).
  Si no existe, se crea; si ya existe, se actualiza en el mismo lugar —
  nunca se vuelve a preguntar la ruta (salvo que uses `--html` a propósito
  para un caso avanzado).
- **El historial nunca se pierde.** Vive en `data/validacion_historial.sqlite3`,
  un archivo en disco, no en memoria — así que si detienes el script hoy y
  lo vuelves a correr mañana, el historial de ese período sigue ahí.
- **La numeración de actualizaciones continúa donde se quedó.** Si ayer
  llegaste hasta la actualización #12 de un período, al volver a correr el
  script hoy arranca automáticamente en #13 (no en #1). Si alguna vez
  quieres forzar que vuelva a numerar desde 1, usa `--reiniciar-conteo`.
- **La caché de estudiantes ya resueltos también sobrevive.** Quien ya
  salió "Ya pagó" ayer no se vuelve a consultar hoy.

En otras palabras: puedes parar y reanudar el script las veces que quieras
(otro día, otra semana) y el dashboard, el historial y el conteo de
actualizaciones se comportan como si nunca se hubiera detenido.

## Variables de entorno útiles (ver `core/config.py`)

- `UNAD_RUTA_HTML`: para forzar una ruta distinta de `index.html` (avanzado).
- `UNAD_DIR_DATOS`: para mover la carpeta `data/` a otro lugar.
- `UNAD_CONCURRENCIA` (default `10`): cuántas consultas simultáneas al portal.
- `UNAD_REINTENTOS` (default `3`): reintentos por estudiante ante error de red.
- `UNAD_WEBHOOK_URL`: si se define, se notifica (Slack/Discord/Teams/propio)
  cada vez que un estudiante pasa a "Ya pagó".
- `UNAD_IGNORAR_CACHE=1`: fuerza revalidar a todos los estudiantes aunque ya
  hayan salido "Ya pagó" antes.

## Diseño del dashboard

- Tipografía con carácter (Space Grotesk + Inter) y números tabulares.
- Métrica "hero" (% de estudiantes que ya pagaron) como número protagonista.
- Sparklines de tendencia por tarjeta, alimentadas por el historial en SQLite.
- Modo oscuro con botón en la topbar (se recuerda entre visitas).
- Botón de imprimir / exportar a PDF con estilos de impresión dedicados.
- Paginación de la tabla de estudiantes.
- Corrección de contraste WCAG en el badge "Pendientes".

## Qué cambió respecto a la v1 (script original de un solo archivo)

1. **Concurrencia real** en las consultas al portal (antes, una por una).
2. **Reintentos con backoff** ante errores de red/servidor.
3. **Caché de estudiantes ya resueltos**, persistente entre ejecuciones.
4. **Historial y tendencia** guardados en SQLite, también persistentes.
5. **Notificaciones opcionales** vía webhook cuando alguien paga.
6. **Modo headless/CLI** para correr sin interfaz gráfica.
7. **Log de respuestas no reconocidas** si el portal de la UNAD cambia su HTML.
8. **Código modular y organizado en carpetas** (`core/`, `ui/`, `setup/`).
9. **Dashboard fijo y persistente**: siempre el mismo `index.html`, con
   numeración de actualizaciones que continúa entre ejecuciones.
10. **Diseño renovado** (tipografía, modo oscuro, impresión, paginación,
    accesibilidad — ver sección de arriba).