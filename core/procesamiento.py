"""
Orquesta la logica de negocio: lee las columnas del Excel, decide que
estudiantes hace falta consultar (usando la cache de SQLite), dispara las
consultas en paralelo contra el portal de la UNAD y arma la lista de
"registros" que alimenta tanto el Excel de salida como el dashboard.
"""

import sys
import time

import core.almacenamiento as almacenamiento
import core.notificaciones as notificaciones
from core.config import URL_GESTIONAR, USAR_CACHE_RESUELTOS
from core.excel_io import obtener_columna, obtener_columna_condicion, obtener_columna_programa
from core.unad_client import codificar_base64, consultar_lote


def estado_visual(estado):
    if estado == "Ya pagó":
        return "pagado"
    if estado == "Ya generó recibo":
        return "generado"
    if estado == "No ha generado datos":
        return "pendiente"
    return "otro"


def _formatear_eta(segundos):
    seg = max(0, int(round(segundos)))
    if seg < 60:
        return f"{seg}s"
    minutos, resto = divmod(seg, 60)
    return f"{minutos}m {resto:02d}s"


def _imprimir_barra_cli(avance, total, tiempo_transcurrido, conteos, ancho=24):
    fraccion = min(1.0, avance / max(1, total))
    llenos = int(round(fraccion * ancho))
    barra = "#" * llenos + "-" * (ancho - llenos)
    pct = int(fraccion * 100)
    eta_txt = ""
    if avance > 0 and avance < total and tiempo_transcurrido > 0:
        restante = (tiempo_transcurrido / avance) * (total - avance)
        eta_txt = f" | ETA {_formatear_eta(restante)}"
    linea = (
        f"\r[{barra}] {avance}/{total} ({pct}%) | {int(tiempo_transcurrido)}s{eta_txt} | "
        f"P:{conteos['pagado']} R:{conteos['generado']} S:{conteos['pendiente']} E:{conteos['otro']}"
    )
    sys.stdout.write(linea.ljust(92))
    sys.stdout.flush()


def construir_registros(
    requests_module,
    df,
    periodo,
    progreso=None,
    ignorar_cache=False,
    cancel_event=None,
    verbose=False,
    meta_salida=None,
):
    documentos = obtener_columna(df, 0)
    nombres = obtener_columna(df, 1)
    programas = obtener_columna_programa(df)
    condiciones = obtener_columna_condicion(df)
    periodo_base64 = codificar_base64(periodo)

    filas = []
    for i, doc in enumerate(documentos):
        doc = doc.strip()
        if not doc:
            continue
        filas.append({
            "documento": doc,
            "nombre": nombres[i] if i < len(nombres) else "",
            "programa": programas[i] if i < len(programas) else "",
            "condicion": condiciones[i] if i < len(condiciones) else "",
        })

    if not filas:
        raise ValueError("El Excel cargado no contiene documentos validos en la primera columna.")

    # --- CACHE: separa quienes ya quedaron en un estado final en una
    # corrida anterior de quienes necesitan consulta nueva. ---
    usar_cache = USAR_CACHE_RESUELTOS and not ignorar_cache
    estados_cacheados = almacenamiento.obtener_estados_cacheados(periodo) if usar_cache else {}

    docs_unicos = list(dict.fromkeys(fila["documento"] for fila in filas))
    documentos_a_consultar = [doc for doc in docs_unicos if doc not in estados_cacheados]
    duplicados_omitidos = len(filas) - len(docs_unicos)
    unicos_en_cache = len(docs_unicos) - len(documentos_a_consultar)

    conteos_vivo = {"pagado": 0, "generado": 0, "pendiente": 0, "otro": 0, "cache": 0}
    for doc in docs_unicos:
        if doc in estados_cacheados:
            conteos_vivo["cache"] += 1
            conteos_vivo[estado_visual(estados_cacheados[doc])] += 1

    total_unicos = len(docs_unicos)
    print(f"\nIniciando validacion de {len(filas)} fila(s) ({total_unicos} documento(s) unicos) en periodo {periodo}...")
    if duplicados_omitidos:
        print(f"Aviso: {duplicados_omitidos} fila(s) con documento duplicado (se consultara una sola vez cada uno).")
    if unicos_en_cache:
        print(f"{unicos_en_cache} estudiante(s) reutilizados desde cache ({len(documentos_a_consultar)} por consultar).")

    tiempo_inicio = time.time()

    if progreso:
        if hasattr(progreso, "actualizar_conteos"):
            progreso.actualizar_conteos(dict(conteos_vivo))
        progreso.actualizar(unicos_en_cache, "Validando documentos", f"Preparando {len(documentos_a_consultar)} consulta(s)...")

    def _reportar_progreso(completados, total_consultas, doc, estado):
        avance = unicos_en_cache + completados
        transcurrido = time.time() - tiempo_inicio
        conteos_vivo[estado_visual(estado)] += 1

        eta_txt = ""
        if completados > 0 and completados < total_consultas and transcurrido > 0:
            restante = (transcurrido / completados) * (total_consultas - completados)
            eta_txt = f" | ETA {_formatear_eta(restante)}"

        if progreso:
            if hasattr(progreso, "actualizar_conteos"):
                progreso.actualizar_conteos(dict(conteos_vivo))
            progreso.actualizar(
                avance,
                "Validando documentos",
                f"Documento {avance} de {total_unicos} | {estado}{eta_txt}",
            )

        if verbose:
            pct = int((avance / max(1, total_unicos)) * 100)
            print(
                f"[{avance}/{total_unicos}] Documento: {doc} | periodo {periodo}: {estado} | "
                f"{pct}% | {int(transcurrido)}s{eta_txt}"
            )
        elif not progreso and sys.stdout.isatty():
            _imprimir_barra_cli(avance, total_unicos, transcurrido, conteos_vivo)

    resultados_frescos = consultar_lote(
        requests_module,
        documentos_a_consultar,
        periodo_base64,
        progreso_callback=_reportar_progreso,
        cancel_event=cancel_event,
    )

    if not verbose and not progreso and sys.stdout.isatty() and documentos_a_consultar:
        sys.stdout.write("\n")
        sys.stdout.flush()

    if cancel_event and cancel_event.is_set():
        raise InterruptedError("Validacion cancelada por el usuario.")

    # --- Ensambla los registros finales combinando cache + resultados nuevos. ---
    registros = []
    estados_para_guardar = {}
    for fila in filas:
        doc = fila["documento"]
        if doc in estados_cacheados:
            estado = estados_cacheados[doc]
            doc_base64 = codificar_base64(doc)
            url = ""
            desde_cache = True
        else:
            estado, url, doc_base64 = resultados_frescos.get(doc, ("Sin datos detectables", "", codificar_base64(doc)))
            desde_cache = False

        estados_para_guardar[doc] = estado
        registros.append({
            "documento": doc,
            "nombre": fila["nombre"],
            "programa": fila["programa"],
            "condicion": fila["condicion"],
            "estado": estado,
            "estado_visual": estado_visual(estado),
            "documento_base64": doc_base64,
            "periodo_base64": periodo_base64,
            "url_consulta": url,
            "desde_cache": desde_cache,
            "url_gestionar": URL_GESTIONAR if estado == "No ha generado datos" else "",
        })

    # --- Notificaciones + persistencia de estado/historial ---
    registros_por_doc = {r["documento"]: r for r in registros}
    recien_pagados = almacenamiento.detectar_cambios_a_pagado(periodo, estados_para_guardar)
    if recien_pagados:
        notificaciones.notificar_recien_pagados(requests_module, periodo, registros_por_doc, recien_pagados)

    almacenamiento.guardar_estados(periodo, estados_para_guardar)

    if isinstance(meta_salida, dict):
        meta_salida.update({
            "duracion_segundos": time.time() - tiempo_inicio,
            "consultados": len(documentos_a_consultar),
            "desde_cache": unicos_en_cache,
            "duplicados_omitidos": duplicados_omitidos,
            "recien_pagados": list(recien_pagados),
        })

    return registros
