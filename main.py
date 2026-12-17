"""
================================================================================
 VALIDADOR DE MATRICULAS - UNAD (v3, modularizado + persistente)
================================================================================
Punto de entrada. Unico archivo de codigo en la raiz del proyecto (junto a
"index.html", que es el dashboard generado). Todo lo demas vive organizado
en subcarpetas:

    main.py
    index.html          <- dashboard, se crea la primera vez y luego se
                             actualiza siempre en el mismo archivo
    core/               <- logica de negocio (config, consultas, excel,
                             dashboard, almacenamiento, notificaciones)
    ui/                 <- ventanas Tkinter (solo se usan en modo grafico)
    setup/              <- instalacion de dependencias + requirements.txt
    data/               <- se crea sola: Excel de resultados, historial
                             SQLite y logs (no es codigo, se regenera)

PERSISTENCIA ENTRE EJECUCIONES
El dashboard ("index.html") y el historial (SQLite en data/) NO se pierden
si detienes el script y lo vuelves a correr otro dia: "index.html" siempre
es el mismo archivo (no se pregunta una ruta nueva cada vez), y el numero
de actualizacion sigue contando donde se quedo la ultima vez que corrio,
en vez de reiniciar en #1.

Dos modos de uso:

  1. Modo grafico: doble clic / `python main.py` sin argumentos -> solo
     pide el Excel de estudiantes, el periodo y el intervalo (ya NO
     pregunta donde guardar el HTML: siempre es "index.html" en la raiz).

  2. Modo headless / CLI: util para correr en un servidor, cron o
     contenedor sin interfaz grafica.
         python main.py --excel ruta.xlsx --periodo 2204 --intervalo 5 \
             --sin-gui --una-vez

Ver `python main.py --help` para todas las opciones.

CREDITOS
Idea original:  Escuela de Ciencias Básicas, Tecnología e Ingeniería - ECBTI UNAD
Adaptaciones, mejoras y diseño: Adalberto Lang Henao, estudiante de Ingenieria - UNAD
================================================================================
"""

import argparse
import os
import time
from datetime import datetime, timedelta

import core.almacenamiento as almacenamiento
import setup.dependencias as dependencias
from core.config import ARCHIVO_HTML_DASHBOARD, DIR_DATOS, PERIODO_DEFAULT
from core.dashboard import generar_dashboard_html
from core.excel_io import generar_excel_salida
from core.procesamiento import construir_registros


def _parse_args():
    parser = argparse.ArgumentParser(description="Validador de matriculas UNAD")
    parser.add_argument("--excel", help="Ruta del Excel de estudiantes de entrada")
    parser.add_argument(
        "--html",
        help=f"Ruta del dashboard HTML (avanzado; por defecto siempre {ARCHIVO_HTML_DASHBOARD.name} en la raiz del proyecto)",
    )
    parser.add_argument("--periodo", help=f"Periodo academico a validar (default: {PERIODO_DEFAULT})")
    parser.add_argument("--intervalo", type=int, help="Minutos entre actualizaciones (default: 5)")
    parser.add_argument("--una-vez", action="store_true", help="Ejecuta un solo ciclo y termina (no repite)")
    parser.add_argument("--sin-gui", action="store_true", help="No abre ninguna ventana grafica; todo por consola")
    parser.add_argument(
        "--reiniciar-conteo",
        action="store_true",
        help="Ignora el historial previo de este periodo y vuelve a numerar las actualizaciones desde 1",
    )
    return parser.parse_args()


def ejecutar_ciclo(requests_module, pd_module, ruta_excel, ruta_html, intervalo_minutos, periodo,
                    numero_actualizacion, usar_gui=True):
    df = pd_module.read_excel(ruta_excel, sheet_name=0)
    documentos_validos = df.iloc[:, 0].fillna("").astype(str).str.strip()
    total_validos = int((documentos_validos != "").sum())
    progreso = None

    if usar_gui:
        try:
            from ui.gui import ProgresoProcesoGUI

            progreso = ProgresoProcesoGUI(total_validos + 2, numero_actualizacion=numero_actualizacion)
        except Exception:
            progreso = None

    try:
        registros = construir_registros(requests_module, df, periodo, progreso=progreso)
        generar_excel_salida(df, registros, periodo, progreso=progreso)

        resumen = {
            "Ya pagó": sum(1 for r in registros if r["estado"] == "Ya pagó"),
            "Ya generó recibo": sum(1 for r in registros if r["estado"] == "Ya generó recibo"),
            "No ha generado datos": sum(1 for r in registros if r["estado"] == "No ha generado datos"),
        }
        # Se guarda en SQLite (data/validacion_historial.sqlite3), que persiste
        # en disco aunque el script se detenga y se vuelva a correr despues.
        almacenamiento.registrar_corrida(periodo, numero_actualizacion, resumen)
        historial = almacenamiento.obtener_historial(periodo)

        if progreso:
            progreso.actualizar(len(registros), "Generando dashboard", "Escribiendo HTML...")
        # Siempre el MISMO archivo: lo crea si no existe, lo actualiza si ya existe.
        generar_dashboard_html(
            registros,
            ruta_html,
            intervalo_minutos,
            datetime.now(),
            periodo,
            numero_actualizacion,
            progreso=progreso,
            historial=historial,
        )

        if progreso:
            progreso.actualizar(total_validos + 2, "Proceso completado", "Dashboard y Excel actualizados correctamente.")
            time.sleep(0.8)
    finally:
        if progreso:
            progreso.cerrar()


def _resolver_parametros(args):
    """Combina argumentos de linea de comandos con dialogos graficos: si un
    parametro llego por CLI se usa tal cual; si no, se pregunta (grafico o
    consola, segun --sin-gui). La ruta del HTML YA NO se pregunta: siempre
    es la fija de core.config.ARCHIVO_HTML_DASHBOARD, salvo que se pase
    --html explicitamente (uso avanzado)."""
    usar_gui = not args.sin_gui

    ruta_excel = args.excel
    if not ruta_excel:
        if usar_gui:
            from ui.gui import obtener_ruta_excel

            ruta_excel = obtener_ruta_excel()
        else:
            ruta_excel = input("Ruta del archivo Excel: ").strip()

    ruta_html = args.html or str(ARCHIVO_HTML_DASHBOARD)

    periodo = args.periodo
    if not periodo:
        if usar_gui:
            from ui.gui import obtener_periodo

            periodo = obtener_periodo()
        else:
            periodo = input(f"Periodo a validar [{PERIODO_DEFAULT}]: ").strip() or PERIODO_DEFAULT

    intervalo_minutos = args.intervalo
    if not intervalo_minutos:
        if usar_gui:
            from ui.gui import obtener_intervalo_minutos

            intervalo_minutos = obtener_intervalo_minutos()
        else:
            valor = input("Minutos entre actualizaciones [5]: ").strip()
            intervalo_minutos = int(valor) if valor.isdigit() and int(valor) > 0 else 5

    return ruta_excel, ruta_html, periodo, intervalo_minutos, usar_gui


def main():
    args = _parse_args()
    try:
        DIR_DATOS.mkdir(parents=True, exist_ok=True)
        pd_module, requests_module = dependencias.cargar_dependencias(usar_gui=not args.sin_gui)

        ruta_excel, ruta_html, periodo, intervalo_minutos, usar_gui = _resolver_parametros(args)

        if not ruta_excel or not os.path.exists(ruta_excel):
            print("No se selecciono un archivo Excel valido.")
            return

        # CONTINUIDAD ENTRE EJECUCIONES: si ayer se corrio hasta la
        # actualizacion #12 y hoy se vuelve a lanzar el script, se sigue
        # en #13 (no se reinicia en #1), y el dashboard fijo se actualiza
        # sobre el mismo historial ya guardado en SQLite.
        if args.reiniciar_conteo:
            numero_actualizacion = 1
        else:
            numero_actualizacion = almacenamiento.obtener_siguiente_numero_actualizacion(periodo)

        print(f"Excel origen: {ruta_excel}")
        print(f"Dashboard HTML (fijo): {ruta_html}")
        print(f"Periodo configurado: {periodo}")
        print(f"Intervalo configurado: {intervalo_minutos} minuto(s)")
        if numero_actualizacion > 1:
            print(f"Se encontro historial previo de este periodo: continuando desde la actualizacion #{numero_actualizacion}.")
        if not args.una_vez:
            print("Presiona Ctrl+C para detener la ejecucion automatica.\n")

        while True:
            inicio = datetime.now()
            print(f"[{inicio.strftime('%Y-%m-%d %H:%M:%S')}] Ejecutando actualizacion #{numero_actualizacion}...")
            ejecutar_ciclo(
                requests_module, pd_module, ruta_excel, ruta_html, intervalo_minutos, periodo,
                numero_actualizacion, usar_gui=usar_gui,
            )

            if args.una_vez:
                break

            proxima = datetime.now() + timedelta(minutes=intervalo_minutos)
            print(f"Proxima ejecucion estimada: {proxima.strftime('%Y-%m-%d %H:%M:%S')}\n")
            numero_actualizacion += 1
            time.sleep(intervalo_minutos * 60)

    except KeyboardInterrupt:
        print("\nEjecucion detenida por el usuario. El historial y el dashboard quedan guardados: "
              "la proxima vez que corras el script, continua donde se quedo.")
    except Exception as exc:
        print("Error durante la ejecucion:", str(exc))


if __name__ == "__main__":
    main()
