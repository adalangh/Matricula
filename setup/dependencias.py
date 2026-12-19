"""
Instalacion y carga perezosa de dependencias externas (pandas, requests,
openpyxl).

Mejora respecto al script original: si existe un entorno donde instalar
paquetes al vuelo no es deseable (servidores, contenedores, CI), se puede
saltar la instalacion automatica y usar `pip install -r requirements.txt`
de antemano; el modulo detecta que ya estan instalados y no hace nada.
"""

import importlib
import subprocess
import sys
import time

from core.config import DEPENDENCIAS

# pandas y requests se cargan de forma diferida: solo se importan (y se
# instalan si hace falta) cuando efectivamente se van a usar.
pd = None
requests = None


def instalar_paquete(nombre_paquete):
    comando = [sys.executable, "-m", "pip", "install", nombre_paquete]
    proceso = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    salida = []
    for linea in proceso.stdout:
        salida.append(linea.rstrip())
    codigo = proceso.wait()
    return codigo, "\n".join(salida)


def asegurar_dependencias(usar_gui=True):
    """Instala las dependencias que falten. Si usar_gui=False (modo headless
    / CLI) todo el progreso se imprime por consola en vez de abrir Tkinter.
    """
    faltantes = []
    for modulo, paquete in DEPENDENCIAS:
        try:
            importlib.import_module(modulo)
        except ImportError:
            faltantes.append((modulo, paquete))

    if not faltantes:
        return

    gui = None
    if usar_gui:
        try:
            from ui.gui import InstaladorDependenciasGUI

            gui = InstaladorDependenciasGUI(len(faltantes))
        except Exception:
            gui = None

    for indice, (modulo, paquete) in enumerate(faltantes, start=1):
        estado = f"Instalando dependencia {indice} de {len(faltantes)}"
        detalle = f"Descargando {paquete}..."
        if gui:
            gui.actualizar(indice - 1, estado, detalle)
        else:
            print(f"{estado}: {detalle}")

        codigo, salida = instalar_paquete(paquete)
        if codigo != 0:
            if gui:
                gui.cerrar()
                try:
                    from ui.gui import mostrar_error_gui

                    mostrar_error_gui(
                        "Error al instalar dependencias",
                        f"No fue posible instalar {paquete}.\n\nDetalle:\n{salida[:600]}",
                    )
                except Exception:
                    pass
            raise RuntimeError(f"No fue posible instalar {paquete}.\n{salida}")

        if gui:
            gui.actualizar(indice, estado, f"{paquete} instalado correctamente.")
        else:
            print(f"{paquete} instalado correctamente.")

    if gui:
        gui.actualizar(len(faltantes), "Instalacion completada", "Todas las dependencias quedaron listas.")
        time.sleep(0.8)
        gui.cerrar()


def cargar_dependencias(usar_gui=True):
    """Deja pandas y requests listos como atributos del modulo."""
    global pd, requests
    asegurar_dependencias(usar_gui=usar_gui)
    pd = importlib.import_module("pandas")
    requests = importlib.import_module("requests")
    return pd, requests
