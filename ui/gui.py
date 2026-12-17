"""
Interfaz grafica (Tkinter): ventanas de progreso y cuadros de dialogo.

Todo lo que abre una ventana vive aqui. El resto del programa nunca importa
Tkinter directamente, asi que puede ejecutarse en modo consola/CLI sin
depender de que haya un entorno grafico disponible (por ejemplo en un
servidor o un contenedor).
"""

import sys
from tkinter import Tk, filedialog, simpledialog, ttk

from core.config import PERIODO_DEFAULT


class InstaladorDependenciasGUI:
    """Ventana de progreso mostrada solo si falta instalar alguna libreria."""

    def __init__(self, total):
        self.root = Tk()
        self.root.title("Preparando asistente")
        self.root.geometry("520x180")
        self.root.resizable(False, False)

        self.status_var = ttk.Label(self.root, text="Verificando dependencias...", anchor="center")
        self.status_var.pack(fill="x", padx=20, pady=(20, 10))

        self.progress = ttk.Progressbar(self.root, orient="horizontal", length=460, mode="determinate", maximum=total)
        self.progress.pack(fill="x", padx=20, pady=10)

        self.detail_var = ttk.Label(self.root, text="Iniciando...", anchor="center")
        self.detail_var.pack(fill="x", padx=20, pady=(8, 0))

        self.root.update()

    def actualizar(self, paso, estado, detalle):
        self.progress["value"] = paso
        self.status_var.config(text=estado)
        self.detail_var.config(text=detalle)
        self.root.update()

    def cerrar(self):
        self.root.update()
        self.root.destroy()


class ProgresoProcesoGUI:
    """Ventana de progreso mientras se consultan los estudiantes."""

    def __init__(self, total, numero_actualizacion=1):
        self.root = Tk()
        self.root.title("Procesando dashboard")
        self.root.geometry("560x250")
        self.root.resizable(False, False)
        self.total = max(total, 1)
        self.numero_actualizacion = numero_actualizacion

        self.update_var = ttk.Label(
            self.root,
            text=f"Actualizacion #{self.numero_actualizacion}",
            anchor="center",
            font=("Segoe UI", 13, "bold"),
        )
        self.update_var.pack(fill="x", padx=20, pady=(18, 4))
        self.percent_var = ttk.Label(
            self.root,
            text="0%",
            anchor="center",
            font=("Segoe UI", 34, "bold"),
        )
        self.percent_var.pack(fill="x", padx=20, pady=(8, 12))
        self.progress = ttk.Progressbar(self.root, orient="horizontal", length=500, mode="determinate", maximum=self.total)
        self.progress.pack(fill="x", padx=20, pady=10)
        self.detail_var = ttk.Label(self.root, text="", anchor="center")
        self.detail_var.pack(fill="x", padx=20, pady=(0, 6))
        self.root.update()

    def actualizar(self, paso, estado, detalle):
        self.progress["value"] = paso
        porcentaje = int((max(0, min(paso, self.total)) / self.total) * 100)
        self.percent_var.config(text=f"{porcentaje}%")
        self.detail_var.config(text=detalle)
        self.root.update()

    def cerrar(self):
        self.root.update()
        self.root.destroy()


def crear_root_tk():
    root = Tk()
    root.withdraw()
    root.update()
    return root


def solicitar_texto_tk(titulo, mensaje, valor_inicial=""):
    root = None
    try:
        root = crear_root_tk()
        return simpledialog.askstring(titulo, mensaje, initialvalue=valor_inicial, parent=root)
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


def obtener_ruta_excel():
    """Ruta del Excel de entrada: argumento CLI > file dialog > input()."""
    if len(sys.argv) > 1:
        return sys.argv[1].strip()

    try:
        root = crear_root_tk()
        ruta_excel = filedialog.askopenfilename(
            title="Selecciona el archivo Excel",
            filetypes=[("Archivos Excel", "*.xlsx *.xls")],
        )
        root.destroy()
        return ruta_excel.strip()
    except Exception:
        return input("Ruta del archivo Excel: ").strip()


def obtener_intervalo_minutos():
    try:
        valor = solicitar_texto_tk(
            "Intervalo de ejecucion",
            "Cada cuantos minutos quieres ejecutar el script?",
            "5",
        )
    except Exception:
        valor = input("Cada cuantos minutos quieres ejecutar el script? [5]: ").strip()

    if not valor:
        return 5
    try:
        minutos = int(valor)
    except ValueError:
        print("Intervalo invalido. Se usara 5 minutos.")
        return 5
    if minutos <= 0:
        print("Intervalo invalido. Se usara 5 minutos.")
        return 5
    return minutos


def obtener_periodo():
    try:
        valor = solicitar_texto_tk("Periodo", "Ingresa el periodo a validar:", PERIODO_DEFAULT)
    except Exception:
        valor = input(f"Ingresa el periodo a validar [{PERIODO_DEFAULT}]: ").strip()

    if not valor:
        return PERIODO_DEFAULT
    return valor.strip()
