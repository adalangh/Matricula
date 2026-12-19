"""
Preferencias ligeras del usuario (ultimo Excel usado, periodo, intervalo y
opciones de ejecucion), guardadas en data/preferencias.json.
"""

import json

from core.config import ARCHIVO_PREFERENCIAS, INTERVALO_DEFAULT_MINUTOS, PERIODO_DEFAULT


def cargar_preferencias():
    defaults = {
        "excel": "",
        "periodo": PERIODO_DEFAULT,
        "intervalo": INTERVALO_DEFAULT_MINUTOS,
        "ignorar_cache": False,
        "abrir_dashboard": True,
    }
    try:
        if not ARCHIVO_PREFERENCIAS.exists():
            return defaults
        datos = json.loads(ARCHIVO_PREFERENCIAS.read_text(encoding="utf-8"))
        if not isinstance(datos, dict):
            return defaults
        resultado = dict(defaults)
        if isinstance(datos.get("excel"), str):
            resultado["excel"] = datos["excel"].strip()
        if isinstance(datos.get("periodo"), str) and datos["periodo"].strip():
            resultado["periodo"] = datos["periodo"].strip()
        intervalo = datos.get("intervalo")
        if isinstance(intervalo, int) and intervalo > 0:
            resultado["intervalo"] = intervalo
        if isinstance(datos.get("ignorar_cache"), bool):
            resultado["ignorar_cache"] = datos["ignorar_cache"]
        if isinstance(datos.get("abrir_dashboard"), bool):
            resultado["abrir_dashboard"] = datos["abrir_dashboard"]
        return resultado
    except Exception:
        return defaults


def guardar_preferencias(excel, periodo, intervalo, ignorar_cache=False, abrir_dashboard=True):
    try:
        ARCHIVO_PREFERENCIAS.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "excel": str(excel).strip(),
            "periodo": str(periodo).strip() or PERIODO_DEFAULT,
            "intervalo": int(intervalo) if int(intervalo) > 0 else INTERVALO_DEFAULT_MINUTOS,
            "ignorar_cache": bool(ignorar_cache),
            "abrir_dashboard": bool(abrir_dashboard),
        }
        ARCHIVO_PREFERENCIAS.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        # Las preferencias son solo comodidad; nunca deben detener la ejecucion.
        pass
