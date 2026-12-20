
import sys
import os
import re


if getattr(sys, "frozen", False) and (sys.stdout is None or sys.stderr is None):
    os.environ.setdefault("KIVY_NO_CONSOLELOG", "1")
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

from kivy.factory import Factory
from kivymd.uix.tab import MDTabsBase
try:
    Factory.register('MDTabsBase', cls=MDTabsBase)
except Exception:
    pass

from kivy.lang import Builder
from kivymd.app import MDApp
from kivymd.uix.dialog import MDDialog
from kivymd.uix.button import MDFlatButton
from kivymd.uix.menu import MDDropdownMenu
from kivy.metrics import dp
from fpdf import FPDF
from kivy.core.window import Window

Window.size = (950, 650)

from kivy.utils import escape_markup

from motor_nlp import (analizar_requisito, analizar_conjunto, extraer_metadatos,
                       filtrar_por_id, precargar_modelo)
from db import BaseDatos, para_pdf


# El motor de análisis (spaCy + reglas heurísticas) vive en motor_nlp.py


# APLICACIÓN PRINCIPAL KIVYMD
class AsistenteApp(MDApp):


    def resource_path(relative_path):
        """ Obtiene la ruta absoluta al recurso, compatible con desarrollo y con PyInstaller """
        try:
            # PyInstaller crea una carpeta temporal y almacena la ruta en _MEIPASS
            base_path = sys._MEIPASS
        except Exception:
            base_path = os.path.abspath(".")

        return os.path.join(base_path, relative_path)
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.db = None                # BaseDatos (se abre en build)
        self.menu_proyectos = None    # menú desplegable con los proyectos del estudiante
        self.proyecto_actual = None   # {'id', 'nombre', 'codigo'}
        self.dialogo = None

    def build(self):
        self.theme_cls.primary_palette = "LightBlue"
        self.theme_cls.theme_style = "Light"
        os.makedirs(self.user_data_dir, exist_ok=True)
        self.db = BaseDatos(os.path.join(self.user_data_dir, "asistente.db"))
        try:
            precargar_modelo()
        except RuntimeError:
            pass  # el error se informa al analizar
        
        ruta_kv = os.path.join(os.path.dirname(__file__), "asistente.kv")
        with open(ruta_kv, "r", encoding="utf-8") as f:
            return Builder.load_string(f.read())

    # ------------------------------------------------------------------
    # PROYECTO
    # ------------------------------------------------------------------
    def mostrar_proyectos(self, *args):
        """Muestra un menú con los proyectos que el estudiante ya registró, para elegir uno."""
        codigo = self.root.ids.codigo_input.text.strip().upper()
        if not re.fullmatch(r"[A-Z0-9_\-]{2,20}", codigo):
            self.mostrar_mensaje(
                "Código no válido",
                "Ingresá un código anónimo de 2 a 20 caracteres (letras, números o guion), "
                "por ejemplo E-017. No uses tu nombre.")
            return
        est_id = self.db.obtener_o_crear_estudiante(codigo)
        nombres = self.db.proyectos_de(est_id)
        if not nombres:
            self.root.ids.estado_proyecto.text = (
                f"[i]{escape_markup(codigo)} todavía no tiene proyectos. "
                "Escribí un nombre para crear el primero y presioná 'Abrir / Crear'.[/i]")
            self.root.ids.proyecto_input.focus = True
            return
        self._cerrar_menu_proyectos()
        items = [{"viewclass": "OneLineListItem", "text": n,
                  "on_release": lambda x=n: self._elegir_proyecto(x)} for n in nombres]
        self.menu_proyectos = MDDropdownMenu(
            caller=self.root.ids.proyecto_input, items=items, width_mult=6, max_height=dp(240))
        self.menu_proyectos.open()
        self.root.ids.estado_proyecto.text = (
            f"[i]Elegí uno de los proyectos de {escape_markup(codigo)}, o escribí un nombre nuevo "
            "para crear otro.[/i]")

    def _cerrar_menu_proyectos(self):
        if self.menu_proyectos:
            try:
                self.menu_proyectos.dismiss()
            except Exception:
                pass
            self.menu_proyectos = None

    def _elegir_proyecto(self, nombre):
        self._cerrar_menu_proyectos()
        self.root.ids.proyecto_input.text = nombre
        self.abrir_proyecto()

    def abrir_proyecto(self):
        codigo = self.root.ids.codigo_input.text.strip().upper()
        nombre = self.root.ids.proyecto_input.text.strip()

        if not re.fullmatch(r"[A-Z0-9_\-]{2,20}", codigo):
            self.mostrar_mensaje(
                "Código no válido",
                "Ingresá un código anónimo de 2 a 20 caracteres (letras, números o guion), "
                "por ejemplo E-017. No uses tu nombre.")
            return

        est_id = self.db.obtener_o_crear_estudiante(codigo)
        if not nombre:
            self.mostrar_proyectos()
            return

        pid, nombre_guardado, creado = self.db.abrir_proyecto(est_id, nombre)
        self.proyecto_actual = {"id": pid, "nombre": nombre_guardado, "codigo": codigo}
        self.root.ids.resultado.text = ""
        self.refrescar_proyecto("Proyecto creado." if creado else "Proyecto abierto.")
        self.refrescar_conjunto()

    def pedir_descartar(self):
        """Pide confirmación y descarta (baja lógica) el requisito indicado."""
        if not self.proyecto_actual:
            self.mostrar_mensaje("Atención", "Abrí un proyecto antes de descartar un requisito.")
            return
        valor = self.root.ids.descartar_input.text.strip()
        resto, ident = extraer_metadatos(valor)
        if not ident or resto:
            self.mostrar_mensaje("Identificador no válido",
                                 "Escribí solo el identificador del requisito, por ejemplo RF-05.")
            return
        req = self.db.buscar_requisito(self.proyecto_actual["id"], ident)
        if req is None:
            self.mostrar_mensaje("No encontrado",
                                 f"El proyecto no tiene un requisito activo con el identificador {ident}.")
            return
        self.dialogo_descartar = MDDialog(
            title="Descartar requisito",
            text=(f"¿Descartar [b]{ident}[/b]?\n\n«{escape_markup(req['texto'])}»\n\n"
                  "Dejará de aparecer en el proyecto y en el análisis de consistencia. "
                  "Su identificador no se vuelve a usar."),
            buttons=[
                MDFlatButton(text="CANCELAR",
                             on_release=lambda x: self.dialogo_descartar.dismiss()),
                MDFlatButton(text="DESCARTAR", theme_text_color="Custom",
                             text_color=(0.83, 0.18, 0.18, 1),
                             on_release=lambda x: self._confirmar_descarte(ident)),
            ],
        )
        self.dialogo_descartar.open()

    def _confirmar_descarte(self, ident):
        self.dialogo_descartar.dismiss()
        if self.db.descartar_requisito(self.proyecto_actual["id"], ident):
            self.root.ids.descartar_input.text = ""
            self.root.ids.resultado.text = ""
            self.refrescar_proyecto(f"{ident} descartado.")
            self.refrescar_conjunto()

    def refrescar_conjunto(self, conjunto=None):
        """Actualiza la pestaña Conjunto con la consistencia de TODOS los requisitos activos."""
        destino = self.root.ids.resultado_conjunto
        if not self.proyecto_actual:
            destino.text = "[i][color=757575]Abrí un proyecto en la pestaña 'Proyecto'.[/color][/i]"
            return
        reqs = self.db.requisitos(self.proyecto_actual["id"])
        n = len(reqs)
        if n < 2:
            destino.text = (f"[i][color=757575]Se necesitan al menos 2 requisitos activos para analizar "
                            f"la consistencia (el proyecto tiene {n}).[/color][/i]")
            return
        if conjunto is None:
            try:
                conjunto = analizar_conjunto(reqs)
            except RuntimeError as e:
                destino.text = f"[color=D32F2F]{e}[/color]"
                return
        nombre = escape_markup(self.proyecto_actual["nombre"])
        txt = (f"[b][color=4B5563]{nombre}: {n} requisitos activos, "
               f"{len(conjunto)} observación(es)[/color][/b]\n\n")
        if conjunto:
            txt += self._formatear_obs(conjunto)
        else:
            txt += ("[color=388E3C]No se detectaron repeticiones ni inconsistencias entre los "
                    "requisitos con las reglas actuales.[/color]")
        destino.text = txt

    def refrescar_proyecto(self, aviso=""):
        p = self.proyecto_actual
        if not p:
            return
        reqs = self.db.requisitos(p["id"])
        txt = f"[color=388E3C]{aviso}[/color]\n\n" if aviso else ""
        txt += (f"[b]Proyecto:[/b] {escape_markup(p['nombre'])}    "
                f"[b]Estudiante:[/b] {escape_markup(p['codigo'])}\n\n")
        if not reqs:
            txt += "[i]Todavía no hay requisitos. Analizá el primero en la pestaña 'Análisis'.[/i]"
        else:
            total_intentos = sum(r["intento"] for r in reqs)
            txt += (f"[b]Requisitos activos:[/b] {len(reqs)}    "
                    f"[b]Intentos registrados:[/b] {total_intentos}\n\n"
                    "[i][color=757575]Consultá la consistencia entre requisitos en la pestaña 'Conjunto' "
                    "y la lista completa en 'Descartar'.[/color][/i]")
        self.root.ids.estado_proyecto.text = txt

        # lista de referencia en la pestaña Descartar
        if reqs:
            self.root.ids.lista_descartar.text = "\n\n".join(
                f"• [b]{escape_markup(r['id'])}[/b]: {escape_markup(r['texto'])}"
                for r in reqs)
        else:
            self.root.ids.lista_descartar.text = "[i]El proyecto no tiene requisitos activos.[/i]"

    # ------------------------------------------------------------------
    # ANÁLISIS
    # ------------------------------------------------------------------
    def _formatear_obs(self, observaciones):
        pantalla, cat_actual = "", ""
        for obs in observaciones:
            if obs["categoria"] != cat_actual:
                cat_actual = obs["categoria"]
                pantalla += f"[b][color=1976D2]>> {cat_actual}[/color][/b]\n"
            pantalla += f"  • [b]{obs['tipo']}:[/b] {obs['explicacion']}\n"
            pantalla += f"    [color=757575][i]Sugerencia: {obs['sugerencia']}[/i][/color]\n"
            if obs.get("ejemplo"):
                pantalla += f"    [color=757575]Ejemplo: {obs['ejemplo']}[/color]\n"
            pantalla += "\n"
        return pantalla

    def analizar_texto(self):
        if not self.proyecto_actual:
            self.root.ids.resultado.text = (
                "[i][color=D97706]Primero abrí o creá un proyecto en la pestaña 'Proyecto'.[/color][/i]")
            return

        texto_usuario = self.root.ids.texto_input.text.strip()
        if not texto_usuario:
            self.root.ids.resultado.text = "[i][color=D97706]Por favor, ingresá un requerimiento para analizar.[/color][/i]"
            return

        try:
            r = analizar_requisito(texto_usuario)
        except RuntimeError as e:
            self.root.ids.resultado.text = f"[color=D32F2F]{e}[/color]"
            return

        pid = self.proyecto_actual["id"]
        ident, estado, existente = self.db.resolver_identificador(pid, r["id"], r["texto"])
        if estado == "conflicto":
            # Mismo identificador pero texto muy distinto: que decida el estudiante
            self._preguntar_conflicto(r, ident, existente)
            return
        self._mostrar_resultado(r, ident, estado, existente)

    def _preguntar_conflicto(self, r, ident, existente):
        siguiente = self.db.siguiente_id(self.proyecto_actual["id"])
        self.root.ids.resultado.text = (
            f"[i][color=757575]Elegí qué hacer con el identificador {ident}...[/color][/i]")
        self.dialogo_conflicto = MDDialog(
            title=f"{ident} ya está en uso",
            text=(f"[b]{ident}[/b] ya corresponde a:\n«{escape_markup(existente['texto'])}»\n\n"
                  f"El texto que ingresaste es bastante distinto:\n«{escape_markup(r['texto'])}»\n\n"
                  f"¿Es una reformulación de {ident} o un requisito diferente?"),
            buttons=[
                MDFlatButton(text="CANCELAR",
                             on_release=lambda x: self.dialogo_conflicto.dismiss()),
                MDFlatButton(text=f"ES OTRO ({siguiente})",
                             on_release=lambda x: self._resolver_conflicto(r, siguiente, "nuevo")),
                MDFlatButton(text=f"VERSIÓN DE {ident}", theme_text_color="Custom",
                             text_color=(0.12, 0.47, 0.75, 1),
                             on_release=lambda x: self._resolver_conflicto(r, ident, "version")),
            ],
        )
        self.dialogo_conflicto.open()

    def _resolver_conflicto(self, r, ident, estado):
        self.dialogo_conflicto.dismiss()
        if estado == "nuevo":      # se muestra el identificador nuevo en el campo de texto
            self.root.ids.texto_input.text = f"{ident}: {r['texto']}"
        self._mostrar_resultado(r, ident, estado, None)

    def _mostrar_resultado(self, r, ident, estado, existente):
        pid = self.proyecto_actual["id"]
        observaciones = r["observaciones"]
        pantalla = ""
        guardado = None

        if estado == "descartado":
            siguiente = self.db.siguiente_id(pid)
            pantalla += (
                f"[b][color=D32F2F]IDENTIFICADOR DESCARTADO:[/color][/b] [b]{ident}[/b] pertenece a un "
                f"requisito que fue descartado y su identificador no se reutiliza. "
                f"Usá uno libre, por ejemplo [b]{siguiente}[/b]. [b]Este intento no se guardó.[/b]\n\n")
        else:
            guardado = self.db.guardar_version(pid, ident, r["texto"], observaciones)
            pantalla += (f"[color=757575]Identificador: {ident}  |  "
                         f"Intento n.º {guardado['intento']}[/color]\n")
            if estado == "asignado":
                pantalla += (f"[color=757575]No indicaste identificador: se le asignó [b]{ident}[/b]. "
                             "Para reformular este requisito, escribilo con ese mismo identificador.[/color]\n")
            if not guardado["nueva"]:
                pantalla += ("[color=757575]El texto no cambió desde el último intento, "
                             "por eso no se registró una nueva versión.[/color]\n")
            pantalla += "\n"

        if observaciones:
            pantalla += "[b][color=4B5563]ANÁLISIS PEDAGÓGICO SEGÚN ISO/IEC/IEEE 29148:[/color][/b]\n\n"
            pantalla += self._formatear_obs(observaciones)
        else:
            pantalla += "[b][color=388E3C]ESTADO GENERAL: SIN OBSERVACIONES[/color][/b]\n\n"
            pantalla += ("[size=15]No se detectaron observaciones con las reglas actuales del asistente "
                         "(Estructura, Características de Calidad y Criterios Lingüísticos de la "
                         "ISO/IEC/IEEE 29148).[/size]\n\n")

        # Consistencia: aquí solo lo que involucra a este requisito; el análisis
        # completo del proyecto está en la pestaña "Conjunto".
        conjunto_total = None
        if guardado:
            reqs = self.db.requisitos(pid)
            n = len(reqs)
            if n >= 2:
                conjunto_total = analizar_conjunto(reqs)
                propias = filtrar_por_id(conjunto_total, ident)
                if guardado["nueva"]:
                    self.db.guardar_observaciones(guardado["version_id"], "conjunto", propias)
                pantalla += (f"[b][color=4B5563]CONSISTENCIA DE {ident} CON LOS DEMÁS REQUISITOS "
                             f"({n} en el proyecto):[/color][/b]\n\n")
                if propias:
                    pantalla += self._formatear_obs(propias)
                else:
                    pantalla += (f"[color=388E3C]No se detectaron repeticiones ni inconsistencias que "
                                 f"involucren a {ident} con las reglas actuales.[/color]\n\n")
                otras = len(conjunto_total) - len(propias)
                if otras:
                    pantalla += (f"[i][color=757575]Hay {otras} observación(es) de consistencia que "
                                 "involucran a otros requisitos. Revisalas en la pestaña 'Conjunto'."
                                 "[/color][/i]\n")
            else:
                pantalla += ("[i][color=757575]Cargá más requisitos en este proyecto para verificar "
                             "la consistencia entre ellos.[/color][/i]\n")
            self.refrescar_proyecto()
            self.refrescar_conjunto(conjunto_total)

        self.root.ids.resultado.text = pantalla

    def navegar(self, nombre_pestaña):
        """Cambia de pestaña utilizando los IDs directos de la interfaz y cierra el menú lateral."""
        tabs_widget = self.root.ids.tabs
        
        # 
        if nombre_pestaña == "analisis":
            titulo = "Análisis"
        elif nombre_pestaña == "criterios":
            titulo = "Criterios"
        elif nombre_pestaña == "ayuda":
            titulo = "Ayuda"
        elif nombre_pestaña == "proyecto":
            titulo = "Proyecto"
        elif nombre_pestaña == "conjunto":
            titulo = "Conjunto"
        elif nombre_pestaña == "descartar":
            titulo = "Descartar"
        else:
            return
        
        # Recorremos las pestañas por su texto de etiqueta y cambiamos
        for item in tabs_widget.get_tab_list():
            if item.text == titulo:
                tabs_widget.switch_tab(item)
                break
                
        # Cierra el menú lateral
        self.root.ids.nav_drawer.set_state("close") 

    def abrir_menu(self):
        self.root.ids.nav_drawer.set_state("open")

    def limpiar(self):
        self.root.ids.texto_input.text = ""
        self.root.ids.resultado.text = ""

    def mostrar_acerca_de(self, *args):
        info_tfi = (
            "[b]Asistente Inteligente para el Aprendizaje y Corrección de la Redacción de Requerimientos de Software en Estudiantes en Etapa de Formación[/b]\n\n"
            "[b]Trabajo Final (TFI) - Especialización en Tecnologías de la Información[/b]\n"
            "Facultad de Ciencias Exactas y Naturales y Agrimensura\n"
            "Universidad Nacional del Nordeste (UNNE)\n\n"
            "[b]Autor:[/b] Pared, Laura Rosana\n"
            "[b]Directora:[/b] Mgter. Elizabet Alejandra Matoso\n"
            "[b]Co-Director:[/b] Dr. Emanuel Irrazábal\n"
            "[b]Año:[/b] 2026\n\n"
            "[i]Prototipo orientado al análisis pedagógico de requerimientos de software según el estándar ISO/IEC/IEEE 29148.[/i]"
        )
        
        # 
        self.dialog = MDDialog(
            title="Acerca del Trabajo Final",
            text=info_tfi,
            md_bg_color=(0.95, 0.97, 1, 1),  # Fondo azul pastel 
            radius=[16, 16, 16, 16],          # Bordes redondeados elegantes
            buttons=[
                MDFlatButton(
                    text="CERRAR",
                    theme_text_color="Custom",
                    text_color=(0.12, 0.47, 0.75, 1),
                    on_release=lambda x: self.dialog.dismiss()
                ),
            ],
        )
        self.dialog.open()

    def salir(self):
        self.stop()

    def on_stop(self):
        if self.db:
            self.db.cerrar()

    def exportar_analisis(self):
        """PDF del proyecto abierto (para el estudiante)."""
        if not self.proyecto_actual:
            self.mostrar_mensaje("Atención", "Abrí un proyecto en la pestaña 'Proyecto' para exportarlo.")
            return
        p = self.proyecto_actual
        detalle = self.db.detalle_proyecto(p["id"])
        if not detalle:
            self.mostrar_mensaje("Atención", "Este proyecto todavía no tiene requisitos analizados.")
            return

        pdf = FPDF()
        pdf.set_auto_page_break(True, 15)
        pdf.add_page()

        def parrafo(texto, estilo="", tam=10, alto=5.5):
            pdf.set_font("Helvetica", estilo, tam)
            pdf.multi_cell(0, alto, para_pdf(texto), new_x="LMARGIN", new_y="NEXT")

        pdf.set_font("Helvetica", "B", 15)
        pdf.cell(0, 10, para_pdf("Reporte de Proyecto - Asistente de Requisitos"),
                 new_x="LMARGIN", new_y="NEXT", align="C")
        pdf.ln(4)
        parrafo(f"Estudiante: {p['codigo']}    Proyecto: {p['nombre']}", "B", 11)
        parrafo(f"Norma de referencia: ISO/IEC/IEEE 29148")

        # False: los intentos anteriores muestran solo qué se observó; el último, el detalle completo.
        # True: todos los intentos muestran también la sugerencia y el ejemplo.
        detalle_completo = False

        for r in detalle:
            pdf.ln(3)
            parrafo(f"{r['id']}  |  Intentos: {r['intento']}", "B", 11)
            if len(r["evolucion"]) > 1:
                parrafo("Observaciones por intento: " + " -> ".join(str(x) for x in r["evolucion"]))
            for v in r["versiones"]:
                es_ultimo = v["intento"] == r["versiones"][-1]["intento"]
                n = v["n_observaciones"]
                estado = "sin observaciones" if n == 0 else f"{n} observación" if n == 1 else f"{n} observaciones"
                parrafo(f"Intento {v['intento']} - {estado}" + (" - versión actual" if es_ultimo else ""),
                        "B", 10)
                parrafo(f"Texto: {v['texto']}")
                for o in v["observaciones"]:
                    parrafo(f"- [{o['categoria']}] {o['tipo']}: {o['explicacion']}")
                    if es_ultimo or detalle_completo:
                        parrafo(f"   Sugerencia: {o['sugerencia']}", "I")
                        if o["ejemplo"]:
                            parrafo(f"   Ejemplo: {o['ejemplo']}", "I")
                if not v["observaciones"]:
                    parrafo("Sin observaciones con las reglas actuales.")
                if v["consistencia"]:
                    parrafo("Consistencia con otros requisitos:", "I")
                    for o in v["consistencia"]:
                        parrafo(f"- {o['tipo']}: {o['explicacion']}")

        try:
            conjunto = analizar_conjunto(self.db.requisitos(p["id"]))
        except RuntimeError:
            conjunto = []
        pdf.ln(4)
        parrafo("Consistencia entre requisitos del proyecto", "B", 12)
        if conjunto:
            for o in conjunto:
                parrafo(f"- {o['tipo']}: {o['explicacion']}")
                parrafo(f"   Sugerencia: {o['sugerencia']}", "I")
        else:
            parrafo("No se detectaron repeticiones ni inconsistencias con las reglas actuales.")

        nombre_seguro = re.sub(r"\W+", "_", p["nombre"])
        nombre_pdf = f"reporte_{p['codigo']}_{nombre_seguro}.pdf"
        try:
            pdf.output(nombre_pdf)
            self.mostrar_mensaje("Éxito", f"Reporte guardado con éxito:\n{os.path.abspath(nombre_pdf)}")
        except Exception as e:
            self.mostrar_mensaje("Error", f"No se pudo crear el PDF: {str(e)}")

    def exportar_csv(self):
        """CSV con todos los datos de la base (para la investigación)."""
        try:
            ruta_v, ruta_o = self.db.exportar_csv(os.getcwd())
            self.mostrar_mensaje(
                "Datos exportados",
                f"Se generaron:\n{ruta_v}\n{ruta_o}\n\nBase de datos:\n{self.db.ruta}")
        except Exception as e:
            self.mostrar_mensaje("Error", f"No se pudo exportar: {str(e)}")

    def mostrar_mensaje(self, titulo, mensaje):
        if not self.dialogo:
            self.dialogo = MDDialog(
                title=titulo,
                text=mensaje,
                buttons=[MDFlatButton(text="Aceptar", on_release=lambda x: self.dialogo.dismiss())],
            )
        else:
            self.dialogo.title = titulo
            self.dialogo.text = mensaje
        self.dialogo.open()


if __name__ == "__main__":
    AsistenteApp().run()