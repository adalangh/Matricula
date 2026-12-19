"""
Interfaz grafica (Tkinter / ttk):
  - ConfiguracionDialogGUI: ventana unica para elegir Excel, periodo,
    intervalo y opciones (recordando la ultima configuracion usada).
  - MonitorProcesoGUI: panel no bloqueante (hilo secundario + cola) con
    progreso en vivo, contadores, cuenta regresiva entre ciclos y botones
    "Abrir dashboard", "Carpeta datos", "Ejecutar ahora", "Pausar" y
    "Detener".
  - InstaladorDependenciasGUI: ventana de progreso si falta instalar paquetes.

Todo lo que abre una ventana vive aqui. El resto del programa nunca importa
Tkinter directamente, asi que puede ejecutarse en modo headless/CLI sin
depender de un entorno grafico.
"""

import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import (
    BooleanVar,
    END,
    Frame,
    Label,
    Scrollbar,
    StringVar,
    Text,
    Tk,
    filedialog,
    messagebox,
    simpledialog,
    ttk,
)

from core.config import DIR_DATOS, INTERVALO_DEFAULT_MINUTOS, PERIODO_DEFAULT
from core.preferencias import cargar_preferencias

AZUL_UNAD = "#003366"
AZUL_OSCURO = "#001f3f"
NARANJA_UNAD = "#F7941D"
FONDO = "#f2f5f9"
PANEL = "#ffffff"
BORDE = "#c7d5e6"
TEXTO = "#172233"
MUTED = "#5b6b80"
VERDE = "#1E8449"
ROJO = "#c0392b"


def _fuente_ui(size=10, weight="normal"):
    return ("Segoe UI", size, weight)


def _aplicar_estilo_ttk(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("UNAD.Horizontal.TProgressbar", troughcolor="#dde6f0", background=NARANJA_UNAD, thickness=16)
    style.configure("TFrame", background=FONDO)
    style.configure("Card.TFrame", background=PANEL)
    style.configure("TLabel", background=FONDO, foreground=TEXTO)
    style.configure("Card.TLabel", background=PANEL, foreground=TEXTO)
    style.configure("TCheckbutton", background=PANEL, foreground=TEXTO, font=_fuente_ui(9))


def _centrar_ventana(root, ancho, alto):
    root.update_idletasks()
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    x = max(0, (sw - ancho) // 2)
    y = max(0, (sh - alto) // 2)
    root.geometry(f"{ancho}x{alto}+{x}+{y}")


def abrir_archivo_navegador(ruta):
    try:
        uri = Path(ruta).resolve().as_uri()
        webbrowser.open(uri)
    except Exception as exc:
        mostrar_error_gui("No se pudo abrir el dashboard", f"Abre manualmente el archivo:\n{ruta}\n\nDetalle: {exc}")


def abrir_carpeta_sistema(ruta):
    try:
        ruta_obj = Path(ruta).resolve()
        ruta_obj.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(str(ruta_obj))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(ruta_obj)])
        else:
            subprocess.Popen(["xdg-open", str(ruta_obj)])
    except Exception as exc:
        mostrar_error_gui("No se pudo abrir la carpeta", f"Ruta:\n{ruta}\n\nDetalle: {exc}")


def mostrar_error_gui(titulo, mensaje):
    root = None
    try:
        root = Tk()
        root.withdraw()
        messagebox.showerror(titulo, mensaje, parent=root)
    except Exception:
        print(f"[ERROR] {titulo}: {mensaje}")
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


def _resumen_rapido_excel(ruta_excel):
    """Devuelve un resumen corto del archivo Excel sin cargar todo pandas."""
    ruta = Path(ruta_excel)
    if not ruta.exists() or not ruta.is_file():
        return "El archivo no existe.", False
    tam_kb = max(1, ruta.stat().st_size // 1024)
    try:
        import openpyxl

        wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
        ws = wb.active
        filas = 0
        for row in ws.iter_rows(min_row=2, max_col=1, values_only=True):
            if row and row[0] is not None and str(row[0]).strip() != "":
                filas += 1
        wb.close()
        return f"{ruta.name} · {filas} estudiante(s) aprox. ({tam_kb} KB)", True
    except Exception:
        return f"{ruta.name} ({tam_kb} KB)", True


class InstaladorDependenciasGUI:
    """Ventana de progreso mostrada solo si falta instalar alguna libreria."""

    def __init__(self, total):
        self.root = Tk()
        self.root.title("Preparando validador UNAD")
        self.root.configure(bg=FONDO)
        self.root.resizable(False, False)
        _aplicar_estilo_ttk(self.root)
        _centrar_ventana(self.root, 520, 190)

        header = Frame(self.root, bg=AZUL_UNAD, height=48)
        header.pack(fill="x")
        header.pack_propagate(False)
        Label(
            header,
            text="Preparando dependencias necesarias",
            bg=AZUL_UNAD,
            fg="#ffffff",
            font=_fuente_ui(11, "bold"),
        ).pack(side="left", padx=18)

        Frame(self.root, bg=NARANJA_UNAD, height=3).pack(fill="x")

        self.status_var = Label(self.root, text="Verificando dependencias...", bg=FONDO, fg=TEXTO, font=_fuente_ui(10, "bold"))
        self.status_var.pack(fill="x", padx=20, pady=(18, 8))

        self.progress = ttk.Progressbar(
            self.root,
            orient="horizontal",
            length=470,
            mode="determinate",
            maximum=max(1, total),
            style="UNAD.Horizontal.TProgressbar",
        )
        self.progress.pack(fill="x", padx=20, pady=6)

        self.detail_var = Label(self.root, text="Iniciando...", bg=FONDO, fg=MUTED, font=_fuente_ui(9))
        self.detail_var.pack(fill="x", padx=20, pady=(4, 0))

        self.root.update()

    def actualizar(self, paso, estado, detalle):
        self.progress["value"] = paso
        self.status_var.config(text=estado)
        self.detail_var.config(text=detalle)
        self.root.update()

    def cerrar(self):
        try:
            self.root.update()
            self.root.destroy()
        except Exception:
            pass


def solicitar_configuracion_gui(
    excel_inicial="",
    periodo_inicial=None,
    intervalo_inicial=None,
    ignorar_cache_inicial=False,
    abrir_dashboard_inicial=None,
    una_vez=False,
):
    """Muestra una sola ventana con toda la configuracion inicial.
    Devuelve un dict con los parametros elegidos, o None si el usuario cancela.
    """
    prefs = cargar_preferencias()
    ruta_default = excel_inicial or (prefs["excel"] if prefs["excel"] and os.path.exists(prefs["excel"]) else "")
    periodo_default = periodo_inicial or prefs["periodo"] or PERIODO_DEFAULT
    intervalo_default = str(intervalo_inicial if intervalo_inicial else prefs["intervalo"])
    ignorar_default = bool(ignorar_cache_inicial or prefs["ignorar_cache"])
    abrir_default = prefs["abrir_dashboard"] if abrir_dashboard_inicial is None else bool(abrir_dashboard_inicial)

    resultado = {"cancelado": True}

    root = Tk()
    root.title("Validador de Matrículas UNAD")
    root.configure(bg=FONDO)
    root.resizable(False, False)
    _aplicar_estilo_ttk(root)
    _centrar_ventana(root, 600, 460)

    # Header institucional
    header = Frame(root, bg=AZUL_OSCURO, height=70)
    header.pack(fill="x")
    header.pack_propagate(False)
    Label(
        header,
        text="Validador de Matrículas — UNAD",
        bg=AZUL_OSCURO,
        fg="#ffffff",
        font=_fuente_ui(15, "bold"),
    ).pack(anchor="w", padx=24, pady=(14, 2))
    Label(
        header,
        text="Configura el archivo Excel, el período académico y las opciones de seguimiento",
        bg=AZUL_OSCURO,
        fg="#c7d5e6",
        font=_fuente_ui(9),
    ).pack(anchor="w", padx=24)
    Frame(root, bg=NARANJA_UNAD, height=4).pack(fill="x")

    # Tarjeta central
    card = Frame(root, bg=PANEL, highlightbackground=BORDE, highlightthickness=1)
    card.pack(fill="both", expand=True, padx=22, pady=18)

    excel_var = StringVar(value=ruta_default)
    periodo_var = StringVar(value=periodo_default)
    intervalo_var = StringVar(value=intervalo_default)
    ignorar_var = BooleanVar(value=ignorar_default)
    abrir_var = BooleanVar(value=abrir_default)
    preview_var = StringVar(value="Selecciona un archivo Excel para comenzar.")
    error_var = StringVar(value="")

    # Campo Excel
    Label(card, text="Archivo Excel de estudiantes", bg=PANEL, fg=TEXTO, font=_fuente_ui(10, "bold")).pack(
        anchor="w", padx=20, pady=(16, 4)
    )
    fila_excel = Frame(card, bg=PANEL)
    fila_excel.pack(fill="x", padx=20)
    entry_excel = ttk.Entry(fila_excel, textvariable=excel_var, font=_fuente_ui(9))
    entry_excel.pack(side="left", fill="x", expand=True, ipady=4)

    preview_lbl = Label(card, textvariable=preview_var, bg=PANEL, fg=MUTED, font=_fuente_ui(8))
    preview_lbl.pack(anchor="w", padx=20, pady=(4, 10))

    def actualizar_preview(*_args):
        ruta = excel_var.get().strip()
        if not ruta:
            preview_var.set("Selecciona un archivo Excel (.xlsx o .xls).")
            preview_lbl.config(fg=MUTED)
            return
        texto, ok = _resumen_rapido_excel(ruta)
        preview_var.set(texto)
        preview_lbl.config(fg=VERDE if ok else ROJO)

    def examinar():
        ruta = filedialog.askopenfilename(
            parent=root,
            title="Selecciona el archivo Excel de estudiantes",
            filetypes=[("Archivos Excel", "*.xlsx *.xls"), ("Todos los archivos", "*.*")],
        )
        if ruta:
            excel_var.set(ruta)
            actualizar_preview()

    ttk.Button(fila_excel, text="Examinar...", command=examinar).pack(side="left", padx=(8, 0), ipady=2)

    # Fila Periodo + Intervalo
    fila_params = Frame(card, bg=PANEL)
    fila_params.pack(fill="x", padx=20, pady=(2, 10))

    col_periodo = Frame(fila_params, bg=PANEL)
    col_periodo.pack(side="left", fill="x", expand=True, padx=(0, 12))
    Label(col_periodo, text="Período académico", bg=PANEL, fg=TEXTO, font=_fuente_ui(10, "bold")).pack(anchor="w", pady=(0, 4))
    ttk.Entry(col_periodo, textvariable=periodo_var, font=_fuente_ui(10)).pack(fill="x", ipady=4)

    col_intervalo = Frame(fila_params, bg=PANEL)
    col_intervalo.pack(side="left", fill="x", expand=True)
    etiqueta_int = "Intervalo (minutos)" if not una_vez else "Intervalo (modo 1 corrida)"
    Label(col_intervalo, text=etiqueta_int, bg=PANEL, fg=TEXTO, font=_fuente_ui(10, "bold")).pack(anchor="w", pady=(0, 4))
    spin = ttk.Spinbox(col_intervalo, from_=1, to=240, textvariable=intervalo_var, font=_fuente_ui(10))
    spin.pack(fill="x", ipady=4)
    if una_vez:
        spin.state(["disabled"])

    # Opciones
    opciones_frame = Frame(card, bg=PANEL)
    opciones_frame.pack(fill="x", padx=20, pady=(4, 6))
    ttk.Checkbutton(
        opciones_frame,
        text="Ignorar caché y revalidar todos los estudiantes (incluso los ya pagados)",
        variable=ignorar_var,
    ).pack(anchor="w", pady=2)
    ttk.Checkbutton(
        opciones_frame,
        text="Abrir el dashboard (index.html) automáticamente al terminar la primera corrida",
        variable=abrir_var,
    ).pack(anchor="w", pady=2)

    Label(
        card,
        text="El dashboard se guarda siempre en index.html y el historial en data/.",
        bg=PANEL,
        fg=MUTED,
        font=_fuente_ui(8),
    ).pack(anchor="w", padx=20, pady=(6, 0))

    # Mensaje de validacion inline
    Label(card, textvariable=error_var, bg=PANEL, fg=ROJO, font=_fuente_ui(9, "bold")).pack(anchor="w", padx=20, pady=(6, 2))

    # Botones inferiores
    botones = Frame(card, bg=PANEL)
    botones.pack(fill="x", padx=20, pady=(8, 16))

    def iniciar():
        ruta = excel_var.get().strip()
        periodo = periodo_var.get().strip()
        intervalo_txt = intervalo_var.get().strip()

        if not ruta or not os.path.isfile(ruta):
            error_var.set("Debes seleccionar un archivo Excel válido.")
            return
        if not periodo:
            error_var.set("Ingresa el período académico a validar.")
            return
        try:
            intervalo = int(intervalo_txt)
            if intervalo <= 0:
                raise ValueError()
        except ValueError:
            error_var.set("El intervalo debe ser un número entero mayor a 0.")
            return

        resultado.clear()
        resultado.update({
            "cancelado": False,
            "excel": ruta,
            "periodo": periodo,
            "intervalo": intervalo,
            "ignorar_cache": bool(ignorar_var.get()),
            "abrir_dashboard": bool(abrir_var.get()),
        })
        root.destroy()

    def cancelar():
        resultado["cancelado"] = True
        root.destroy()

    btn_iniciar = Label(
        botones,
        text="  Iniciar validación  ",
        bg=AZUL_UNAD,
        fg="#ffffff",
        font=_fuente_ui(10, "bold"),
        padx=14,
        pady=8,
        cursor="hand2",
    )
    btn_iniciar.pack(side="right")
    btn_iniciar.bind("<Button-1>", lambda _e: iniciar())
    btn_iniciar.bind("<Enter>", lambda _e: btn_iniciar.config(bg=AZUL_OSCURO))
    btn_iniciar.bind("<Leave>", lambda _e: btn_iniciar.config(bg=AZUL_UNAD))

    btn_cancelar = ttk.Button(botones, text="Cancelar", command=cancelar)
    btn_cancelar.pack(side="right", padx=(0, 10), ipady=4)

    root.bind("<Return>", lambda _e: iniciar())
    root.bind("<Escape>", lambda _e: cancelar())
    root.protocol("WM_DELETE_WINDOW", cancelar)

    excel_var.trace_add("write", actualizar_preview)
    if ruta_default:
        actualizar_preview()
    else:
        entry_excel.focus_set()

    root.mainloop()
    return None if resultado.get("cancelado") else resultado


class _ProgresoProxy:
    """Adaptador thread-safe que reenvia eventos de progreso al MonitorProcesoGUI."""

    def __init__(self, event_queue, total):
        self._queue = event_queue
        self.total = max(1, total)

    def configurar_total(self, total):
        self.total = max(1, total)
        self._queue.put(("total", self.total))

    def actualizar(self, paso, estado, detalle):
        self._queue.put(("progreso", paso, self.total, estado, detalle))

    def actualizar_conteos(self, conteos):
        self._queue.put(("conteos", dict(conteos)))

    def cerrar(self):
        # El monitor permanece abierto entre ciclos; no destruir aqui.
        pass


class MonitorProcesoGUI:
    """Ventana persistente y no bloqueante que ejecuta los ciclos en un hilo
    secundario y mantiene al usuario informado con contadores, cuenta regresiva
    y controles para abrir el dashboard, pausar, ejecutar ya o detener."""

    def __init__(
        self,
        ruta_excel,
        ruta_html,
        periodo,
        intervalo_minutos,
        numero_inicial,
        ejecutar_ciclo_fn,
        formatear_error_fn=None,
        una_vez=False,
        abrir_al_terminar_primera=True,
    ):
        self.ruta_excel = ruta_excel
        self.ruta_html = ruta_html
        self.periodo = periodo
        self.intervalo_minutos = max(1, int(intervalo_minutos))
        self.numero_actualizacion = numero_inicial
        self.ejecutar_ciclo_fn = ejecutar_ciclo_fn
        self.formatear_error_fn = formatear_error_fn or (lambda exc: str(exc))
        self.una_vez = una_vez
        self.abrir_al_terminar_primera = abrir_al_terminar_primera

        self._queue = queue.Queue()
        self._cancel_event = threading.Event()
        self._ejecutar_ahora_event = threading.Event()
        self._pausado = False
        self._worker_finalizado = False
        self._en_espera = False
        self._segundos_espera = 0
        self._primera_abierta = False

        self.root = Tk()
        self.root.title(f"Monitor UNAD — Período {periodo}")
        self.root.configure(bg=FONDO)
        self.root.minsize(640, 520)
        _aplicar_estilo_ttk(self.root)
        _centrar_ventana(self.root, 690, 560)

        self._construir_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._al_cerrar_ventana)

        self._worker = threading.Thread(target=self._bucle_trabajo, daemon=True)
        self._worker.start()
        self.root.after(100, self._procesar_cola)

    def _construir_ui(self):
        # Header
        header = Frame(self.root, bg=AZUL_OSCURO, height=68)
        header.pack(fill="x")
        header.pack_propagate(False)

        izq = Frame(header, bg=AZUL_OSCURO)
        izq.pack(side="left", padx=20, pady=12)
        Label(
            izq,
            text=f"Seguimiento de Matrículas · Período {self.periodo}",
            bg=AZUL_OSCURO,
            fg="#ffffff",
            font=_fuente_ui(13, "bold"),
        ).pack(anchor="w")
        Label(
            izq,
            text=f"Archivo: {Path(self.ruta_excel).name}",
            bg=AZUL_OSCURO,
            fg="#c7d5e6",
            font=_fuente_ui(9),
        ).pack(anchor="w")

        self.chip_estado = Label(
            header,
            text="Iniciando...",
            bg=NARANJA_UNAD,
            fg=AZUL_OSCURO,
            font=_fuente_ui(9, "bold"),
            padx=12,
            pady=5,
        )
        self.chip_estado.pack(side="right", padx=20)
        Frame(self.root, bg=NARANJA_UNAD, height=4).pack(fill="x")

        # Tarjeta progreso principal
        prog_card = Frame(self.root, bg=PANEL, highlightbackground=BORDE, highlightthickness=1)
        prog_card.pack(fill="x", padx=18, pady=(14, 10))

        top_prog = Frame(prog_card, bg=PANEL)
        top_prog.pack(fill="x", padx=18, pady=(14, 2))
        self.lbl_actualizacion = Label(
            top_prog,
            text=f"Actualización #{self.numero_actualizacion}",
            bg=PANEL,
            fg=AZUL_UNAD,
            font=_fuente_ui(11, "bold"),
        )
        self.lbl_actualizacion.pack(side="left")

        self.lbl_porcentaje = Label(
            top_prog,
            text="0%",
            bg=PANEL,
            fg=TEXTO,
            font=_fuente_ui(22, "bold"),
        )
        self.lbl_porcentaje.pack(side="right")

        self.progress = ttk.Progressbar(
            prog_card,
            orient="horizontal",
            mode="determinate",
            maximum=100,
            style="UNAD.Horizontal.TProgressbar",
        )
        self.progress.pack(fill="x", padx=18, pady=(4, 8))

        self.lbl_detalle = Label(
            prog_card,
            text="Preparando ciclo...",
            bg=PANEL,
            fg=MUTED,
            font=_fuente_ui(9),
            anchor="w",
        )
        self.lbl_detalle.pack(fill="x", padx=18, pady=(0, 12))

        # Contadores en vivo
        cont_frame = Frame(self.root, bg=FONDO)
        cont_frame.pack(fill="x", padx=18, pady=(0, 10))
        self._cont_vars = {}
        tarjetas = (
            ("pagado", "Pagados", VERDE),
            ("generado", "Con recibo", AZUL_UNAD),
            ("pendiente", "Pendientes", "#d97706"),
            ("otro", "Revisión", ROJO),
            ("cache", "Desde caché", "#0a5ca8"),
        )
        for i, (clave, titulo, color) in enumerate(tarjetas):
            c = Frame(cont_frame, bg=PANEL, highlightbackground=BORDE, highlightthickness=1)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 5, 0))
            cont_frame.columnconfigure(i, weight=1)
            Frame(c, bg=color, height=3).pack(fill="x")
            Label(c, text=titulo.upper(), bg=PANEL, fg=MUTED, font=_fuente_ui(7, "bold")).pack(pady=(6, 0))
            var = StringVar(value="0")
            self._cont_vars[clave] = var
            Label(c, textvariable=var, bg=PANEL, fg=TEXTO, font=_fuente_ui(16, "bold")).pack(pady=(0, 6))

        # Log compacto de actividad
        log_card = Frame(self.root, bg=PANEL, highlightbackground=BORDE, highlightthickness=1)
        log_card.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        Label(log_card, text="Actividad reciente", bg=PANEL, fg=AZUL_UNAD, font=_fuente_ui(9, "bold")).pack(
            anchor="w", padx=14, pady=(10, 4)
        )
        log_inner = Frame(log_card, bg=PANEL)
        log_inner.pack(fill="both", expand=True, padx=14, pady=(0, 12))

        scroll = Scrollbar(log_inner)
        scroll.pack(side="right", fill="y")
        self.txt_log = Text(
            log_inner,
            height=7,
            wrap="word",
            bg="#f7fafd",
            fg=TEXTO,
            relief="flat",
            font=("Consolas", 9),
            yscrollcommand=scroll.set,
            state="disabled",
            padx=8,
            pady=6,
        )
        self.txt_log.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.txt_log.yview)

        # Barra de acciones inferior
        barra_btns = Frame(self.root, bg=FONDO)
        barra_btns.pack(fill="x", padx=18, pady=(0, 16))

        ttk.Button(
            barra_btns,
            text="Abrir dashboard",
            command=lambda: abrir_archivo_navegador(self.ruta_html),
        ).pack(side="left", ipady=3)
        ttk.Button(
            barra_btns,
            text="Carpeta datos",
            command=lambda: abrir_carpeta_sistema(DIR_DATOS),
        ).pack(side="left", padx=(8, 0), ipady=3)

        self.btn_detener = ttk.Button(barra_btns, text="Detener", command=self._accion_detener)
        self.btn_detener.pack(side="right", ipady=3)

        self.btn_pausa = ttk.Button(barra_btns, text="Pausar", command=self._accion_pausar)
        self.btn_ejecutar_ahora = ttk.Button(barra_btns, text="Ejecutar ahora", command=self._accion_ejecutar_ahora)
        if not self.una_vez:
            self.btn_pausa.pack(side="right", padx=(0, 8), ipady=3)
            self.btn_ejecutar_ahora.pack(side="right", padx=(0, 8), ipady=3)
            self.btn_ejecutar_ahora.state(["disabled"])

    def _agregar_log(self, texto):
        hora = datetime.now().strftime("%H:%M:%S")
        self.txt_log.config(state="normal")
        self.txt_log.insert(END, f"[{hora}] {texto}\n")
        self.txt_log.see(END)
        self.txt_log.config(state="disabled")

    def _set_chip(self, texto, bg, fg="#ffffff"):
        self.chip_estado.config(text=texto, bg=bg, fg=fg)

    def _accion_pausar(self):
        self._pausado = not self._pausado
        self.btn_pausa.config(text="Reanudar" if self._pausado else "Pausar")
        if self._en_espera:
            if self._pausado:
                self._set_chip("Pausado", "#6b7a90")
                self._agregar_log("Recarga automática pausada.")
            else:
                self._set_chip("En espera", "#0a5ca8")
                self._agregar_log("Recarga automática reanudada.")

    def _accion_ejecutar_ahora(self):
        if self._en_espera:
            self._pausado = False
            self.btn_pausa.config(text="Pausar")
            self._ejecutar_ahora_event.set()
            self._agregar_log("Ejecución manual solicitada.")

    def _accion_detener(self):
        if self._worker_finalizado:
            self.root.destroy()
            return
        self._cancel_event.set()
        self._ejecutar_ahora_event.set()
        self.btn_detener.state(["disabled"])
        self._set_chip("Deteniendo...", "#d97706", "#ffffff")
        self._agregar_log("Cancelación solicitada; finalizando tareas en curso...")

    def _al_cerrar_ventana(self):
        if self._worker_finalizado:
            self.root.destroy()
            return
        self._cancel_event.set()
        self._ejecutar_ahora_event.set()
        self._set_chip("Cerrando...", "#d97706", "#ffffff")
        self.root.after(250, self._esperar_y_cerrar)

    def _esperar_y_cerrar(self):
        if not self._worker.is_alive():
            self.root.destroy()
        else:
            self.root.after(150, self._esperar_y_cerrar)

    def _bucle_trabajo(self):
        num = self.numero_actualizacion
        while not self._cancel_event.is_set():
            proxy = _ProgresoProxy(self._queue, 100)
            self._queue.put(("ciclo_inicio", num))
            try:
                meta = self.ejecutar_ciclo_fn(num, proxy, self._cancel_event)
                self._queue.put(("ciclo_ok", num, meta))
            except InterruptedError:
                self._queue.put(("cancelado", num))
                break
            except Exception as exc:
                msg = self.formatear_error_fn(exc)
                self._queue.put(("error", num, msg))
                break

            if self.una_vez or self._cancel_event.is_set():
                break

            num += 1
            self._ejecutar_ahora_event.clear()
            restante = self.intervalo_minutos * 60
            self._queue.put(("espera_inicio", restante, num))
            while restante > 0 and not self._cancel_event.is_set() and not self._ejecutar_ahora_event.is_set():
                time.sleep(1)
                if not self._pausado:
                    restante -= 1
                    self._queue.put(("espera_tick", restante))

        self._queue.put(("finalizado",))

    def _procesar_cola(self):
        try:
            while True:
                evento = self._queue.get_nowait()
                tipo = evento[0]

                if tipo == "ciclo_inicio":
                    num = evento[1]
                    self._en_espera = False
                    self.numero_actualizacion = num
                    self.lbl_actualizacion.config(text=f"Actualización #{num}")
                    self.progress["value"] = 0
                    self.lbl_porcentaje.config(text="0%")
                    self._set_chip("Consultando...", NARANJA_UNAD, AZUL_OSCURO)
                    if not self.una_vez:
                        self.btn_ejecutar_ahora.state(["disabled"])
                    self._agregar_log(f"Iniciando actualización #{num}...")

                elif tipo == "total":
                    self.progress["maximum"] = max(1, evento[1])

                elif tipo == "progreso":
                    _, paso, total, _estado, detalle = evento
                    self.progress["maximum"] = max(1, total)
                    self.progress["value"] = max(0, min(paso, total))
                    pct = int((max(0, min(paso, total)) / max(1, total)) * 100)
                    self.lbl_porcentaje.config(text=f"{pct}%")
                    self.lbl_detalle.config(text=detalle)

                elif tipo == "conteos":
                    conteos = evento[1]
                    for clave, var in self._cont_vars.items():
                        if clave in conteos:
                            var.set(str(conteos[clave]))

                elif tipo == "ciclo_ok":
                    _, num, meta = evento
                    resumen = meta.get("resumen", {})
                    dur = meta.get("duracion_segundos", 0.0)
                    nuevos = len(meta.get("recien_pagados", []))
                    otros = resumen.get("Error / Revisión", 0)
                    self.progress["value"] = self.progress["maximum"]
                    self.lbl_porcentaje.config(text="100%")
                    self._cont_vars["pagado"].set(str(resumen.get("Ya pagó", 0)))
                    self._cont_vars["generado"].set(str(resumen.get("Ya generó recibo", 0)))
                    self._cont_vars["pendiente"].set(str(resumen.get("No ha generado datos", 0)))
                    self._cont_vars["otro"].set(str(otros))
                    self._cont_vars["cache"].set(str(meta.get("desde_cache", 0)))
                    msg = (
                        f"#{num} completada en {dur:.1f}s — Pagados: {resumen.get('Ya pagó', 0)} | "
                        f"Recibo: {resumen.get('Ya generó recibo', 0)} | "
                        f"Pendientes: {resumen.get('No ha generado datos', 0)}"
                    )
                    if otros:
                        msg += f" | Revisión: {otros}"
                    if nuevos:
                        msg += f" (+{nuevos} nuevo(s) pago(s))"
                    self._agregar_log(msg)
                    self.lbl_detalle.config(text="Dashboard y Excel actualizados correctamente.")

                    if self.abrir_al_terminar_primera and not self._primera_abierta:
                        self._primera_abierta = True
                        abrir_archivo_navegador(self.ruta_html)

                elif tipo == "espera_inicio":
                    _, restante, _sig_num = evento
                    self._en_espera = True
                    self._segundos_espera = restante
                    if not self.una_vez:
                        self.btn_ejecutar_ahora.state(["!disabled"])
                    self._set_chip("Pausado" if self._pausado else "En espera", "#6b7a90" if self._pausado else "#0a5ca8")

                elif tipo == "espera_tick":
                    restante = evento[1]
                    mins, segs = divmod(max(0, restante), 60)
                    self.lbl_detalle.config(text=f"Próxima actualización automática en {mins:02d}:{segs:02d}")

                elif tipo == "cancelado":
                    self._set_chip("Detenido", "#6b7a90")
                    self.lbl_detalle.config(text="Ejecución detenida por el usuario.")
                    self._agregar_log("Proceso detenido limpiamente.")

                elif tipo == "error":
                    _, num, msg = evento
                    self._set_chip("Error", ROJO)
                    self.lbl_detalle.config(text="Se produjo un error durante la validación.")
                    self._agregar_log(f"ERROR en #{num}: {msg}")
                    messagebox.showerror("Error durante la validación", msg, parent=self.root)

                elif tipo == "finalizado":
                    self._worker_finalizado = True
                    self._en_espera = False
                    if self.chip_estado.cget("text") not in ("Error", "Detenido"):
                        self._set_chip("Completado", VERDE)
                    self.btn_detener.state(["!disabled"])
                    self.btn_detener.config(text="Cerrar")
                    if not self.una_vez:
                        self.btn_pausa.state(["disabled"])
                        self.btn_ejecutar_ahora.state(["disabled"])

        except queue.Empty:
            pass

        if self.root.winfo_exists():
            self.root.after(100, self._procesar_cola)

    def ejecutar(self):
        self.root.mainloop()


# --- Helpers compatibles para usos puntuales / consola -----------------------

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
    """Dialogo de seleccion de Excel (ya no confunde flags CLI con rutas)."""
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
            str(INTERVALO_DEFAULT_MINUTOS),
        )
    except Exception:
        valor = input(f"Cada cuantos minutos quieres ejecutar el script? [{INTERVALO_DEFAULT_MINUTOS}]: ").strip()

    if not valor:
        return INTERVALO_DEFAULT_MINUTOS
    try:
        minutos = int(valor)
    except ValueError:
        print(f"Intervalo invalido. Se usara {INTERVALO_DEFAULT_MINUTOS} minutos.")
        return INTERVALO_DEFAULT_MINUTOS
    if minutos <= 0:
        print(f"Intervalo invalido. Se usara {INTERVALO_DEFAULT_MINUTOS} minutos.")
        return INTERVALO_DEFAULT_MINUTOS
    return minutos


def obtener_periodo():
    try:
        valor = solicitar_texto_tk("Periodo", "Ingresa el periodo a validar:", PERIODO_DEFAULT)
    except Exception:
        valor = input(f"Ingresa el periodo a validar [{PERIODO_DEFAULT}]: ").strip()

    if not valor:
        return PERIODO_DEFAULT
    return valor.strip()
