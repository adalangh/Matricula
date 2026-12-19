"""
Persistencia ligera en SQLite (sin dependencias externas nuevas: sqlite3
viene incluido en la libreria estandar de Python).

Resuelve dos cosas que el script original no hacia:

  1. CACHE: si un estudiante ya salio "Ya pagó" en una corrida anterior,
     no tiene sentido volver a consultarlo cada ciclo -> ahorra tiempo y
     carga sobre el portal de la UNAD.
  2. HISTORIAL: cada corrida queda registrada (fecha, periodo, conteos por
     estado) para poder mostrar una tendencia en el dashboard, en vez de
     ver solo la "foto" del momento actual.
"""

import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from core.config import ARCHIVO_BASE_DATOS, ESTADOS_FINALES


def _conectar():
    ruta_db = Path(ARCHIVO_BASE_DATOS).expanduser().resolve()
    try:
        ruta_db.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(
            f"No se pudo crear la carpeta de datos '{ruta_db.parent}'. "
            f"Verifica permisos de escritura o define UNAD_DIR_DATOS con otra carpeta.\n\nDetalle: {exc}"
        ) from exc

    if ruta_db.exists() and ruta_db.is_dir():
        raise RuntimeError(
            f"La ruta de la base de datos '{ruta_db}' es una carpeta, no un archivo. "
            "Renombrala o eliminala antes de volver a ejecutar."
        )

    try:
        conn = sqlite3.connect(str(ruta_db), timeout=15)
    except sqlite3.OperationalError as exc:
        if "unable to open database file" in str(exc).lower():
            escribible_dir = os.access(ruta_db.parent, os.W_OK)
            escribible_archivo = os.access(ruta_db, os.W_OK) if ruta_db.exists() else None
            diag = [
                f"carpeta escribible: {'si' if escribible_dir else 'no'}",
            ]
            if escribible_archivo is not None:
                diag.append(f"archivo existente escribible: {'si' if escribible_archivo else 'no'}")
            raise RuntimeError(
                f"SQLite no pudo abrir la base de datos:\n  {ruta_db}\n"
                f"Diagnostico: {', '.join(diag)}.\n\n"
                "Causas frecuentes:\n"
                "  1. El script se ejecuto desde un .zip sin descomprimir o una carpeta de solo lectura.\n"
                "  2. OneDrive / Google Drive / antivirus esta bloqueando la carpeta 'data/'.\n"
                "  3. El archivo o la carpeta no tienen permisos de escritura para tu usuario.\n"
                "  4. Otra instancia del script o un visor SQLite tiene bloqueada la base de datos.\n\n"
                "Solucion rapida: mueve el proyecto a una carpeta local escribible (ej. Documentos) "
                "o define la variable de entorno UNAD_DIR_DATOS apuntando a otra carpeta."
            ) from exc
        raise

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS estado_estudiante (
            documento TEXT NOT NULL,
            periodo TEXT NOT NULL,
            estado TEXT NOT NULL,
            actualizado_en TEXT NOT NULL,
            PRIMARY KEY (documento, periodo)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS historial_corridas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            periodo TEXT NOT NULL,
            numero_actualizacion INTEGER NOT NULL,
            fecha TEXT NOT NULL,
            total INTEGER NOT NULL,
            pagados INTEGER NOT NULL,
            generados INTEGER NOT NULL,
            pendientes INTEGER NOT NULL,
            otros INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    columnas = {fila[1] for fila in conn.execute("PRAGMA table_info(historial_corridas)").fetchall()}
    if "otros" not in columnas:
        conn.execute("ALTER TABLE historial_corridas ADD COLUMN otros INTEGER NOT NULL DEFAULT 0")
    return conn


def obtener_estados_cacheados(periodo):
    """Devuelve {documento: estado} solo para estudiantes cuyo estado ya
    quedo en un estado final (ej. "Ya pagó") en una corrida anterior."""
    placeholders = ",".join("?" for _ in ESTADOS_FINALES)
    with closing(_conectar()) as conn:
        filas = conn.execute(
            f"SELECT documento, estado FROM estado_estudiante "
            f"WHERE periodo = ? AND estado IN ({placeholders})",
            (periodo, *ESTADOS_FINALES),
        ).fetchall()
    return {documento: estado for documento, estado in filas}


def guardar_estados(periodo, estados_por_documento):
    """estados_por_documento: {documento: estado}. Sobrescribe el estado
    guardado para cada documento+periodo (upsert)."""
    ahora = datetime.now().isoformat(timespec="seconds")
    with closing(_conectar()) as conn:
        conn.executemany(
            """
            INSERT INTO estado_estudiante (documento, periodo, estado, actualizado_en)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(documento, periodo) DO UPDATE SET
                estado = excluded.estado,
                actualizado_en = excluded.actualizado_en
            """,
            [(doc, periodo, estado, ahora) for doc, estado in estados_por_documento.items()],
        )
        conn.commit()


def detectar_cambios_a_pagado(periodo, estados_por_documento):
    """Compara contra lo guardado previamente y devuelve la lista de
    documentos que ACABAN de pasar a un estado final (ej. "Ya pagó") en
    esta corrida. Util para disparar notificaciones."""
    with closing(_conectar()) as conn:
        filas = conn.execute(
            "SELECT documento, estado FROM estado_estudiante WHERE periodo = ?",
            (periodo,),
        ).fetchall()
    estado_previo = dict(filas)

    recien_pagados = []
    for doc, estado_nuevo in estados_por_documento.items():
        if estado_nuevo in ESTADOS_FINALES and estado_previo.get(doc) != estado_nuevo:
            recien_pagados.append(doc)
    return recien_pagados


def obtener_siguiente_numero_actualizacion(periodo):
    """Consulta cual fue la ultima actualizacion guardada para este periodo
    y devuelve el siguiente numero. Esto es lo que permite que, si el
    script se detiene hoy y se vuelve a correr mañana, la numeracion (y el
    dashboard) continuen donde se quedaron en vez de reiniciar en #1."""
    with closing(_conectar()) as conn:
        fila = conn.execute(
            "SELECT MAX(numero_actualizacion) FROM historial_corridas WHERE periodo = ?",
            (periodo,),
        ).fetchone()
    ultimo = fila[0] if fila and fila[0] is not None else 0
    return ultimo + 1


def registrar_corrida(periodo, numero_actualizacion, resumen):
    with closing(_conectar()) as conn:
        conn.execute(
            """
            INSERT INTO historial_corridas
                (periodo, numero_actualizacion, fecha, total, pagados, generados, pendientes, otros)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                periodo,
                numero_actualizacion,
                datetime.now().isoformat(timespec="seconds"),
                sum(resumen.values()),
                resumen.get("Ya pagó", 0),
                resumen.get("Ya generó recibo", 0),
                resumen.get("No ha generado datos", 0),
                resumen.get("Error / Revisión", 0),
            ),
        )
        conn.commit()


def obtener_historial(periodo, limite=100):
    """Devuelve las ultimas `limite` corridas del periodo, en orden
    cronologico, como lista de dicts listos para graficar."""
    with closing(_conectar()) as conn:
        filas = conn.execute(
            """
            SELECT fecha, numero_actualizacion, total, pagados, generados, pendientes, otros
            FROM historial_corridas
            WHERE periodo = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (periodo, limite),
        ).fetchall()

    columnas = ("fecha", "numero_actualizacion", "total", "pagados", "generados", "pendientes", "otros")
    return [dict(zip(columnas, fila)) for fila in reversed(filas)]
