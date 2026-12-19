"""
================================================================================
 VALIDADOR DE MATRICULAS - UNAD (v3, modularizado + persistente)
================================================================================
Punto de entrada. Unico archivo de codigo en la raiz del proyecto (junto a
"index.html", que es el dashboard generado).

Dos modos de uso:

  1. Modo grafico: doble clic / `python main.py` sin argumentos -> abre una
     unica ventana de configuracion (recordando el ultimo Excel usado) y
     luego un monitor no bloqueante con progreso, contadores en vivo,
     cuenta regresiva y botones para abrir el dashboard, pausar, ejecutar
     ahora o detener.

  2. Modo headless / CLI: util para servidores, cron o contenedores:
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
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

import core.almacenamiento as almacenamiento
import core.preferencias as preferencias
import setup.dependencias as dependencias
from core.config import (
    ARCHIVO_BASE_DATOS,
    ARCHIVO_HTML_DASHBOARD,
    DIR_DATOS,
    INTERVALO_DEFAULT_MINUTOS,
    PERIODO_DEFAULT,
    USAR_CACHE_RESUELTOS,
)
from core.dashboard import construir_resumen, generar_dashboard_html
from core.excel_io import generar_excel_salida, obtener_columna, obtener_columna_condicion, obtener_columna_programa
from core.procesamiento import construir_registros


def _parse_args():
    parser = argparse.ArgumentParser(description="Validador de matriculas UNAD")
    parser.add_argument("--excel", help="Ruta del Excel de estudiantes de entrada")
    parser.add_argument(
        "--html",
        help=f"Ruta del dashboard HTML (avanzado; por defecto siempre {ARCHIVO_HTML_DASHBOARD.name} en la raiz del proyecto)",
    )
    parser.add_argument("--periodo", help=f"Periodo academico a validar (default: {PERIODO_DEFAULT})")
    parser.add_argument(
        "--intervalo",
        type=int,
        help=f"Minutos entre actualizaciones (default: {INTERVALO_DEFAULT_MINUTOS})",
    )
    parser.add_argument("--una-vez", action="store_true", help="Ejecuta un solo ciclo y termina (no repite)")
    parser.add_argument("--sin-gui", action="store_true", help="No abre ninguna ventana grafica; todo por consola")
    parser.add_argument(
        "--reiniciar-conteo",
        action="store_true",
        help="Ignora el historial previo de este periodo y vuelve a numerar las actualizaciones desde 1",
    )
    parser.add_argument(
        "--ignorar-cache",
        action="store_true",
        help="Revalida a todos los estudiantes aunque ya hayan salido 'Ya pagó' en corridas previas",
    )
    parser.add_argument(
        "--abrir",
        action="store_true",
        help="Abre automaticamente el dashboard HTML en el navegador al completar la primera corrida",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="En modo consola, imprime una linea por cada estudiante consultado",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Valida el Excel y muestra un resumen previo sin consultar el portal ni escribir salidas",
    )
    return parser.parse_args()


def formatear_error_usuario(exc):
    """Traduce errores comunes a mensajes claros para el usuario final."""
    texto = str(exc)
    if "unable to open database file" in texto.lower():
        return (
            f"SQLite no pudo abrir la base de datos en:\n  {ARCHIVO_BASE_DATOS}\n\n"
            "Revisa permisos de escritura de la carpeta 'data/', que no este en un .zip "
            "ni bloqueada por OneDrive/antivirus, o define UNAD_DIR_DATOS.\n\n"
            f"Detalle: {texto}"
        )
    if isinstance(exc, PermissionError):
        return (
            "No fue posible escribir uno de los archivos de salida. "
            "Verifica que 'validacion_resultados.xlsx' no este abierto en Excel "
            f"y que tengas permisos en la carpeta.\n\nDetalle: {texto}"
        )
    if isinstance(exc, FileNotFoundError):
        return f"No se encontro el archivo indicado.\n\nDetalle: {texto}"
    if "Excel" in texto and "documentos validos" in texto:
        return texto
    if "ConnectionError" in type(exc).__name__ or "MaxRetryError" in texto:
        return f"No fue posible conectarse al portal de la UNAD. Revisa tu conexion a internet.\n\nDetalle: {texto}"
    return texto


def _abrir_dashboard(ruta_html):
    try:
        webbrowser.open(Path(ruta_html).resolve().as_uri())
    except Exception as exc:
        print(f"Aviso: no se pudo abrir el dashboard automaticamente: {exc}")


def _imprimir_resumen_ciclo(numero_actualizacion, meta, ruta_html):
    resumen = meta["resumen"]
    dur = meta.get("duracion_segundos", 0.0)
    print(f"\n--- Resumen actualizacion #{numero_actualizacion} ({dur:.1f}s) ---")
    print(
        f"  Pagados: {resumen['Ya pagó']} | Con recibo: {resumen['Ya generó recibo']} | "
        f"Pendientes: {resumen['No ha generado datos']} | Error/Revision: {resumen['Error / Revisión']}"
    )
    print(
        f"  Consultados: {meta.get('consultados', 0)} | Desde cache: {meta.get('desde_cache', 0)} | "
        f"Nuevos pagos: {len(meta.get('recien_pagados', []))}"
    )
    print(f"  Dashboard: {ruta_html}\n")


def _ejecutar_dry_run(pd_module, ruta_excel, periodo, ignorar_cache=False):
    df = pd_module.read_excel(ruta_excel, sheet_name=0)
    documentos = [d for d in obtener_columna(df, 0) if d.strip()]
    unicos = list(dict.fromkeys(documentos))
    duplicados = len(documentos) - len(unicos)
    programas = {p for p in obtener_columna_programa(df) if p}
    condiciones = {c for c in obtener_columna_condicion(df) if c}

    usar_cache = USAR_CACHE_RESUELTOS and not ignorar_cache
    cacheados = almacenamiento.obtener_estados_cacheados(periodo) if usar_cache else {}
    en_cache = sum(1 for d in unicos if d in cacheados)
    por_consultar = len(unicos) - en_cache

    print("\n=== Vista previa (--dry-run) ===")
    print(f"Archivo: {ruta_excel}")
    print(f"Periodo: {periodo}")
    print(f"Columnas detectadas: {list(df.columns)}")
    print(f"Filas con documento: {len(documentos)} ({len(unicos)} unicos, {duplicados} duplicados)")
    print(f"Programas distintos: {len(programas)} | Condiciones distintas: {len(condiciones)}")
    print(f"En cache ('Ya pagó'): {en_cache} | Pendientes de consulta: {por_consultar}")
    print("No se consulto el portal ni se modificaron archivos.")


def ejecutar_ciclo(
    requests_module,
    pd_module,
    ruta_excel,
    ruta_html,
    intervalo_minutos,
    periodo,
    numero_actualizacion,
    progreso=None,
    ignorar_cache=False,
    cancel_event=None,
    verbose=False,
):
    df = pd_module.read_excel(ruta_excel, sheet_name=0)
    documentos_validos = [d for d in df.iloc[:, 0].fillna("").astype(str).str.strip().tolist() if d]
    total_unicos = len(set(documentos_validos))
    if progreso and hasattr(progreso, "configurar_total"):
        progreso.configurar_total(total_unicos + 2)

    meta = {}
    registros = construir_registros(
        requests_module,
        df,
        periodo,
        progreso=progreso,
        ignorar_cache=ignorar_cache,
        cancel_event=cancel_event,
        verbose=verbose,
        meta_salida=meta,
    )

    if cancel_event and cancel_event.is_set():
        raise InterruptedError("Validacion cancelada por el usuario.")

    generar_excel_salida(df, registros, periodo, progreso=progreso)

    resumen = construir_resumen(registros)
    almacenamiento.registrar_corrida(periodo, numero_actualizacion, resumen)
    historial = almacenamiento.obtener_historial(periodo)

    if progreso:
        progreso.actualizar(total_unicos + 1, "Generando dashboard", "Escribiendo HTML...")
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
        progreso.actualizar(total_unicos + 2, "Proceso completado", "Dashboard y Excel actualizados correctamente.")

    meta["resumen"] = resumen
    meta["total"] = len(registros)
    return meta


def _resolver_parametros(args):
    """Combina argumentos CLI con la ventana unificada (modo GUI) o prompts
    de consola (modo --sin-gui)."""
    usar_gui = not args.sin_gui
    ruta_html = args.html or str(ARCHIVO_HTML_DASHBOARD)
    ignorar_cache = bool(args.ignorar_cache)
    abrir_dashboard = bool(args.abrir)

    faltan_params = not args.excel or not args.periodo or (not args.una_vez and args.intervalo is None)
    if usar_gui and faltan_params and not args.dry_run:
        try:
            from ui.gui import solicitar_configuracion_gui

            config_gui = solicitar_configuracion_gui(
                excel_inicial=args.excel or "",
                periodo_inicial=args.periodo,
                intervalo_inicial=args.intervalo,
                ignorar_cache_inicial=ignorar_cache,
                abrir_dashboard_inicial=True if args.abrir else None,
                una_vez=args.una_vez,
            )
            if config_gui is None:
                return None
            preferencias.guardar_preferencias(
                config_gui["excel"],
                config_gui["periodo"],
                config_gui["intervalo"],
                ignorar_cache=config_gui["ignorar_cache"],
                abrir_dashboard=config_gui["abrir_dashboard"],
            )
            return (
                config_gui["excel"],
                ruta_html,
                config_gui["periodo"],
                config_gui["intervalo"],
                True,
                config_gui["ignorar_cache"],
                config_gui["abrir_dashboard"],
            )
        except Exception as exc:
            print(f"Aviso: no se pudo abrir la ventana grafica ({exc}). Continuando por consola.")
            usar_gui = False

    ruta_excel = args.excel
    if not ruta_excel:
        ruta_excel = input("Ruta del archivo Excel: ").strip()

    periodo = args.periodo
    if not periodo:
        periodo = input(f"Periodo a validar [{PERIODO_DEFAULT}]: ").strip() or PERIODO_DEFAULT

    if args.intervalo is not None:
        intervalo_minutos = args.intervalo
    elif args.una_vez or args.dry_run:
        intervalo_minutos = INTERVALO_DEFAULT_MINUTOS
    else:
        valor = input(f"Minutos entre actualizaciones [{INTERVALO_DEFAULT_MINUTOS}]: ").strip()
        if not valor:
            intervalo_minutos = INTERVALO_DEFAULT_MINUTOS
        elif valor.isdigit() and int(valor) > 0:
            intervalo_minutos = int(valor)
        else:
            raise ValueError("El intervalo debe ser un numero entero mayor a 0.")

    if intervalo_minutos <= 0:
        raise ValueError("El intervalo debe ser un numero entero mayor a 0.")

    return ruta_excel, ruta_html, periodo, intervalo_minutos, usar_gui, ignorar_cache, abrir_dashboard


def main():
    args = _parse_args()
    usar_gui_error = not args.sin_gui
    try:
        DIR_DATOS.mkdir(parents=True, exist_ok=True)
        pd_module, requests_module = dependencias.cargar_dependencias(usar_gui=not args.sin_gui)

        params = _resolver_parametros(args)
        if params is None:
            print("Ejecucion cancelada por el usuario.")
            return

        ruta_excel, ruta_html, periodo, intervalo_minutos, usar_gui, ignorar_cache, abrir_dashboard = params
        usar_gui_error = usar_gui

        if not ruta_excel or not os.path.exists(ruta_excel):
            msg = "No se selecciono un archivo Excel valido."
            print(msg)
            if usar_gui:
                from ui.gui import mostrar_error_gui

                mostrar_error_gui("Archivo no valido", msg)
            return

        if args.dry_run:
            _ejecutar_dry_run(pd_module, ruta_excel, periodo, ignorar_cache=ignorar_cache)
            return

        if args.reiniciar_conteo:
            numero_actualizacion = 1
        else:
            numero_actualizacion = almacenamiento.obtener_siguiente_numero_actualizacion(periodo)

        print(f"Excel origen: {ruta_excel}")
        print(f"Dashboard HTML (fijo): {ruta_html}")
        print(f"Periodo configurado: {periodo}")
        print(f"Intervalo configurado: {intervalo_minutos} minuto(s)")
        if ignorar_cache:
            print("Modo sin cache activado: se revalidaran todos los estudiantes.")
        if numero_actualizacion > 1:
            print(f"Se encontro historial previo de este periodo: continuando desde la actualizacion #{numero_actualizacion}.")

        if usar_gui:
            try:
                from ui.gui import MonitorProcesoGUI

                def _runner(num, proxy, cancel_event):
                    meta = ejecutar_ciclo(
                        requests_module,
                        pd_module,
                        ruta_excel,
                        ruta_html,
                        intervalo_minutos,
                        periodo,
                        num,
                        progreso=proxy,
                        ignorar_cache=ignorar_cache,
                        cancel_event=cancel_event,
                        verbose=args.verbose,
                    )
                    _imprimir_resumen_ciclo(num, meta, ruta_html)
                    return meta

                monitor = MonitorProcesoGUI(
                    ruta_excel=ruta_excel,
                    ruta_html=ruta_html,
                    periodo=periodo,
                    intervalo_minutos=intervalo_minutos,
                    numero_inicial=numero_actualizacion,
                    ejecutar_ciclo_fn=_runner,
                    formatear_error_fn=formatear_error_usuario,
                    una_vez=args.una_vez,
                    abrir_al_terminar_primera=abrir_dashboard,
                )
                monitor.ejecutar()
                return
            except Exception as exc:
                print(f"Aviso: no se pudo iniciar el monitor grafico ({exc}). Continuando por consola.")

        if not args.una_vez:
            print("Presiona Ctrl+C para detener la ejecucion automatica.\n")

        primera_corrida = True
        while True:
            inicio = datetime.now()
            print(f"[{inicio.strftime('%Y-%m-%d %H:%M:%S')}] Ejecutando actualizacion #{numero_actualizacion}...")
            meta = ejecutar_ciclo(
                requests_module,
                pd_module,
                ruta_excel,
                ruta_html,
                intervalo_minutos,
                periodo,
                numero_actualizacion,
                ignorar_cache=ignorar_cache,
                verbose=args.verbose,
            )
            _imprimir_resumen_ciclo(numero_actualizacion, meta, ruta_html)

            if abrir_dashboard and primera_corrida:
                _abrir_dashboard(ruta_html)
            primera_corrida = False

            if args.una_vez:
                break

            proxima = datetime.now() + timedelta(minutes=intervalo_minutos)
            print(f"Proxima ejecucion estimada: {proxima.strftime('%Y-%m-%d %H:%M:%S')}\n")
            numero_actualizacion += 1
            time.sleep(intervalo_minutos * 60)

    except KeyboardInterrupt:
        print(
            "\nEjecucion detenida por el usuario. El historial y el dashboard quedan guardados: "
            "la proxima vez que corras el script, continua donde se quedo."
        )
    except Exception as exc:
        mensaje = formatear_error_usuario(exc)
        print("Error durante la ejecucion:", mensaje)
        if usar_gui_error:
            try:
                from ui.gui import mostrar_error_gui

                mostrar_error_gui("Error durante la ejecucion", mensaje)
            except Exception:
                pass


if __name__ == "__main__":
    main()
