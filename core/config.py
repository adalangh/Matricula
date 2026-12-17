"""
Configuracion centralizada del validador de matriculas UNAD.

Antes estas constantes vivian sueltas al inicio del script gigante.
Ahora quedan en un solo lugar facil de encontrar y de sobreescribir
(por ejemplo via variables de entorno) sin tocar el resto del codigo.
"""

import os
from pathlib import Path

# Raiz del proyecto (donde viven main.py e index.html), calculada a partir
# de la ubicacion de este archivo (core/config.py -> sube dos niveles).
BASE_DIR = Path(__file__).resolve().parent.parent

# --- Portal de la UNAD -------------------------------------------------
URL_BASE = os.environ.get(
    "UNAD_URL_BASE",
    "https://rca.unad.edu.co/moodle/ryc/reimpresion/resumen.php",
)
URL_GESTIONAR = os.environ.get(
    "UNAD_URL_GESTIONAR",
    "https://rca.unad.edu.co/moodle/preinscripcion/preinscripcion/home.php"
    "?Tan5UdE=872&nivel=1,2,5,7,10&asidAYa6tibaNU=1332",
)
PERIODO_DEFAULT = os.environ.get("UNAD_PERIODO_DEFAULT", "2204")

# --- Rutas de salida -----------------------------------------------------
# El dashboard SIEMPRE se guarda/actualiza en el mismo archivo, en la raiz
# del proyecto (junto a main.py). Ya no se pregunta una ruta nueva cada vez
# que se ejecuta el script: si "index.html" no existe, se crea; si ya
# existe, simplemente se sobrescribe con los datos mas recientes.
ARCHIVO_HTML_DASHBOARD = Path(os.environ.get("UNAD_RUTA_HTML", str(BASE_DIR / "index.html")))

# El resto de datos generados en tiempo de ejecucion (Excel de resultados,
# historial SQLite, log de respuestas no reconocidas) se guardan aparte en
# una carpeta "data/", para que la raiz del proyecto quede limpia.
DIR_DATOS = Path(os.environ.get("UNAD_DIR_DATOS", str(BASE_DIR / "data")))
ARCHIVO_EXCEL_SALIDA = DIR_DATOS / "validacion_resultados.xlsx"
ARCHIVO_BASE_DATOS = DIR_DATOS / "validacion_historial.sqlite3"
ARCHIVO_LOG_RESPUESTAS_DESCONOCIDAS = DIR_DATOS / "respuestas_no_reconocidas.log"

ESTADOS_PRIORITARIOS = ("Ya pagó", "Ya generó recibo", "No ha generado datos")

# --- Dependencias externas ------------------------------------------------
DEPENDENCIAS = [
    ("pandas", "pandas"),
    ("requests", "requests"),
    ("openpyxl", "openpyxl"),
]

# --- Rendimiento de la consulta al portal --------------------------------
# Cuantas solicitudes concurrentes se envian al portal de la UNAD.
# Subirlo acelera el proceso pero aumenta el riesgo de ser limitado/bloqueado
# por el servidor; 10-15 es un punto de partida razonable.
CONCURRENCIA_MAXIMA = int(os.environ.get("UNAD_CONCURRENCIA", "10"))
REINTENTOS_MAXIMOS = int(os.environ.get("UNAD_REINTENTOS", "3"))
TIMEOUT_SEGUNDOS = int(os.environ.get("UNAD_TIMEOUT", "20"))
BACKOFF_BASE_SEGUNDOS = float(os.environ.get("UNAD_BACKOFF_BASE", "1.5"))

# --- Notificaciones (opcional) --------------------------------------------
# Si se define, se envia un POST con JSON cada vez que un estudiante cambia
# a estado "Ya pagó" respecto a la corrida anterior. Compatible con webhooks
# de Slack/Discord/Teams o un endpoint propio.
WEBHOOK_NOTIFICACIONES = os.environ.get("UNAD_WEBHOOK_URL", "").strip()

# --- Cache: no volver a consultar estudiantes ya resueltos ----------------
# Si un estudiante ya salio como "Ya pagó" en una corrida anterior, no tiene
# sentido volver a golpear el portal por el cada ciclo. Se puede desactivar
# con UNAD_IGNORAR_CACHE=1 si se quiere forzar una revalidacion completa.
USAR_CACHE_RESUELTOS = os.environ.get("UNAD_IGNORAR_CACHE", "0") != "1"
ESTADOS_FINALES = ("Ya pagó",)


# --- Dependencias externas ------------------------------------------------
DEPENDENCIAS = [
    ("pandas", "pandas"),
    ("requests", "requests"),
    ("openpyxl", "openpyxl"),
]

# --- Rendimiento de la consulta al portal --------------------------------
# Cuantas solicitudes concurrentes se envian al portal de la UNAD.
# Subirlo acelera el proceso pero aumenta el riesgo de ser limitado/bloqueado
# por el servidor; 10-15 es un punto de partida razonable.
CONCURRENCIA_MAXIMA = int(os.environ.get("UNAD_CONCURRENCIA", "10"))
REINTENTOS_MAXIMOS = int(os.environ.get("UNAD_REINTENTOS", "3"))
TIMEOUT_SEGUNDOS = int(os.environ.get("UNAD_TIMEOUT", "20"))
BACKOFF_BASE_SEGUNDOS = float(os.environ.get("UNAD_BACKOFF_BASE", "1.5"))

# --- Notificaciones (opcional) --------------------------------------------
# Si se define, se envia un POST con JSON cada vez que un estudiante cambia
# a estado "Ya pagó" respecto a la corrida anterior. Compatible con webhooks
# de Slack/Discord/Teams o un endpoint propio.
WEBHOOK_NOTIFICACIONES = os.environ.get("UNAD_WEBHOOK_URL", "").strip()

# --- Cache: no volver a consultar estudiantes ya resueltos ----------------
# Si un estudiante ya salio como "Ya pagó" en una corrida anterior, no tiene
# sentido volver a golpear el portal por el cada ciclo. Se puede desactivar
# con UNAD_IGNORAR_CACHE=1 si se quiere forzar una revalidacion completa.
USAR_CACHE_RESUELTOS = os.environ.get("UNAD_IGNORAR_CACHE", "0") != "1"
ESTADOS_FINALES = ("Ya pagó",)
