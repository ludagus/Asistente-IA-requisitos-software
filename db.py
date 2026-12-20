import csv
import difflib
import os
import re
import shutil
import sqlite3
import unicodedata
from datetime import datetime

UMBRAL_REVISION = 0.5   # mismo ID y texto parecido => reformulación del mismo requisito

PREFIJOS = {"proyecto": "P", "requisito": "R", "version": "V", "observacion": "O"}

TABLAS = [
    """CREATE TABLE IF NOT EXISTS estudiante (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        codigo  TEXT NOT NULL UNIQUE COLLATE NOCASE
    )""",
    """CREATE TABLE IF NOT EXISTS proyecto (
        id             TEXT PRIMARY KEY,
        estudiante_id  INTEGER NOT NULL REFERENCES estudiante(id),
        nombre         TEXT NOT NULL COLLATE NOCASE,
        nombre_clave   TEXT NOT NULL,
        creado_en      TEXT NOT NULL,
        UNIQUE (estudiante_id, nombre)
    )""",
    """CREATE TABLE IF NOT EXISTS requisito (
        id             TEXT PRIMARY KEY,
        proyecto_id    TEXT NOT NULL REFERENCES proyecto(id),
        identificador  TEXT NOT NULL COLLATE NOCASE,
        descartado_en  TEXT,
        UNIQUE (proyecto_id, identificador)
    )""",
    """CREATE TABLE IF NOT EXISTS version (
        id               TEXT PRIMARY KEY,
        requisito_id     TEXT NOT NULL REFERENCES requisito(id),
        intento          INTEGER NOT NULL,
        texto            TEXT NOT NULL,
        fecha            TEXT NOT NULL,
        n_observaciones  INTEGER NOT NULL,
        UNIQUE (requisito_id, intento)
    )""",
    """CREATE TABLE IF NOT EXISTS observacion (
        id           TEXT PRIMARY KEY,
        version_id   TEXT NOT NULL REFERENCES version(id),
        ambito       TEXT NOT NULL,          -- 'requisito' o 'conjunto'
        categoria    TEXT,
        tipo         TEXT,
        explicacion  TEXT,
        sugerencia   TEXT,
        ejemplo      TEXT
    )""",
]
# El número del código (P07 -> 7) da el orden de creación; se usa para ordenar.
def _num(col):
    return f"CAST(SUBSTR({col}, 2) AS INTEGER)"


# ---------------------------------------------------------------------------
# Utilidades de texto
# ---------------------------------------------------------------------------
def _norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _similitud(a, b):
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def _clave(nombre):
    """Clave de comparación de nombres: sin mayúsculas, tildes ni espacios repetidos."""
    return " ".join(_norm(nombre).split())


def _igual(a, b):
    """Mismo texto (ignora solo espacios; las tildes sí cuentan como cambio)."""
    return " ".join(a.split()) == " ".join(b.split())


_RE_MARKUP = re.compile(r"\[/?(?:b|i|color(?:=[^\]]*)?|size(?:=[^\]]*)?)\]")


def quitar_markup(texto):
    return _RE_MARKUP.sub("", texto or "")


def para_pdf(texto):
    """Texto plano compatible con las fuentes base de FPDF (latin-1)."""
    texto = quitar_markup(texto)
    for a, b in (("…", "..."), ("→", "->"), ("–", "-"), ("—", "-"), ("•", "-"),
                 ("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'")):
        texto = texto.replace(a, b)
    return texto.encode("latin-1", "replace").decode("latin-1")


# ---------------------------------------------------------------------------
# Base de datos
# ---------------------------------------------------------------------------
class BaseDatos:
    def __init__(self, ruta):
        self.ruta = ruta
        self.con = sqlite3.connect(ruta)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        for sentencia in TABLAS:
            self.con.execute(sentencia)
        self._migrar()
        self.con.commit()
        self._migrar_a_codigos()
        self._crear_indices()
        self.con.commit()

    # ---- migraciones ------------------------------------------------------
    def _migrar(self):
        """Agrega columnas a bases creadas con versiones anteriores del programa."""
        columnas = {f["name"] for f in self.con.execute("PRAGMA table_info(proyecto)")}
        if "nombre_clave" not in columnas:
            self.con.execute("ALTER TABLE proyecto ADD COLUMN nombre_clave TEXT")
        columnas_req = {f["name"] for f in self.con.execute("PRAGMA table_info(requisito)")}
        if "descartado_en" not in columnas_req:     # baja lógica de requisitos
            self.con.execute("ALTER TABLE requisito ADD COLUMN descartado_en TEXT")
        for f in self.con.execute("SELECT id, nombre FROM proyecto "
                                  "WHERE nombre_clave IS NULL OR nombre_clave = ''").fetchall():
            self.con.execute("UPDATE proyecto SET nombre_clave = ? WHERE id = ?",
                             (_clave(f["nombre"]), f["id"]))

    def _requiere_codigos(self):
        """True si alguna tabla todavía usa ids numéricos (versión 1) o UUID (prueba intermedia)."""
        for tabla, pref in PREFIJOS.items():
            tipo = {f["name"]: (f["type"] or "").upper() for f in self.con.execute(f"PRAGMA table_info({tabla})")}
            if tipo.get("id") == "INTEGER":
                return True
            if self.con.execute(f"SELECT 1 FROM {tabla} WHERE id NOT GLOB ? LIMIT 1", (f"{pref}[0-9]*",)).fetchone():
                return True
        return False

    def _migrar_a_codigos(self):
        """Convierte los ids numéricos (o UUID) a códigos P01, R01, V01, O01.
        Conserva todos los datos, el orden de creación y las relaciones, y deja una copia del archivo."""
        if not self._requiere_codigos():
            return
        respaldo = self.ruta + ".respaldo_antes_de_codigos"
        if not os.path.exists(respaldo):
            shutil.copy2(self.ruta, respaldo)

        def leer(tabla):                                 # rowid = orden de inserción en ambos formatos
            return [dict(f) for f in self.con.execute(f"SELECT * FROM {tabla} ORDER BY rowid").fetchall()]
        datos = {t: leer(t) for t in PREFIJOS}
        nuevo = {t: {fila["id"]: f"{PREFIJOS[t]}{i:02d}" for i, fila in enumerate(datos[t], 1)} for t in PREFIJOS}

        self.con.execute("PRAGMA foreign_keys = OFF")
        try:
            self.con.execute("BEGIN")
            for tabla in ("observacion", "version", "requisito", "proyecto"):
                self.con.execute(f"DROP TABLE {tabla}")
            for sentencia in TABLAS[1:]:                 # estudiante se conserva tal cual
                self.con.execute(sentencia)
            for p in datos["proyecto"]:
                self.con.execute(
                    "INSERT INTO proyecto (id, estudiante_id, nombre, nombre_clave, creado_en) VALUES (?, ?, ?, ?, ?)",
                    (nuevo["proyecto"][p["id"]], p["estudiante_id"], p["nombre"],
                     p.get("nombre_clave") or _clave(p["nombre"]), p["creado_en"]))
            for r in datos["requisito"]:
                if r["proyecto_id"] in nuevo["proyecto"]:
                    self.con.execute(
                        "INSERT INTO requisito (id, proyecto_id, identificador, descartado_en) VALUES (?, ?, ?, ?)",
                        (nuevo["requisito"][r["id"]], nuevo["proyecto"][r["proyecto_id"]],
                         r["identificador"], r.get("descartado_en")))
            for v in datos["version"]:
                if v["requisito_id"] in nuevo["requisito"]:
                    self.con.execute(
                        "INSERT INTO version (id, requisito_id, intento, texto, fecha, n_observaciones) VALUES (?, ?, ?, ?, ?, ?)",
                        (nuevo["version"][v["id"]], nuevo["requisito"][v["requisito_id"]], v["intento"],
                         v["texto"], v["fecha"], v["n_observaciones"]))
            for o in datos["observacion"]:
                if o["version_id"] in nuevo["version"]:
                    self.con.execute(
                        "INSERT INTO observacion (id, version_id, ambito, categoria, tipo, explicacion, sugerencia, ejemplo) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (nuevo["observacion"][o["id"]], nuevo["version"][o["version_id"]], o["ambito"], o["categoria"],
                         o["tipo"], o["explicacion"], o["sugerencia"], o["ejemplo"]))
            self.con.commit()
        except Exception:
            self.con.rollback()
            raise
        finally:
            self.con.execute("PRAGMA foreign_keys = ON")

    def _crear_indices(self):
        for sql in ("CREATE INDEX IF NOT EXISTS ix_proyecto_estudiante ON proyecto (estudiante_id)",
                    "CREATE INDEX IF NOT EXISTS ix_requisito_proyecto ON requisito (proyecto_id)",
                    "CREATE INDEX IF NOT EXISTS ix_version_requisito ON version (requisito_id)",
                    "CREATE INDEX IF NOT EXISTS ix_observacion_version ON observacion (version_id)"):
            self.con.execute(sql)
        try:   # puede fallar si una base vieja ya tenía proyectos repetidos
            self.con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_proyecto_clave "
                             "ON proyecto (estudiante_id, nombre_clave)")
        except sqlite3.IntegrityError:
            pass

    # ---- generación de códigos --------------------------------------------
    def _ultimo_numero(self, tabla):
        fila = self.con.execute(f"SELECT MAX({_num('id')}) FROM {tabla}").fetchone()
        return fila[0] or 0

    def _nuevo_codigo(self, tabla):
        return f"{PREFIJOS[tabla]}{self._ultimo_numero(tabla) + 1:02d}"

    def cerrar(self):
        self.con.close()

    # ---- estudiantes y proyectos ------------------------------------------
    def obtener_o_crear_estudiante(self, codigo):
        fila = self.con.execute("SELECT id FROM estudiante WHERE codigo = ?", (codigo,)).fetchone()
        if fila:
            return fila["id"]
        cur = self.con.execute("INSERT INTO estudiante (codigo) VALUES (?)", (codigo,))
        self.con.commit()
        return cur.lastrowid

    def proyectos_de(self, estudiante_id):
        filas = self.con.execute(
            f"SELECT nombre, nombre_clave FROM proyecto WHERE estudiante_id = ? ORDER BY {_num('id')}",
            (estudiante_id,)).fetchall()
        vistos, nombres = set(), []
        for f in filas:
            if f["nombre_clave"] not in vistos:
                vistos.add(f["nombre_clave"])
                nombres.append(f["nombre"])
        return nombres

    def abrir_proyecto(self, estudiante_id, nombre):
        """Devuelve (proyecto_id, nombre_guardado, creado)."""
        nombre = " ".join(nombre.split())
        clave = _clave(nombre)
        fila = self.con.execute(
            "SELECT id, nombre FROM proyecto WHERE estudiante_id = ? AND nombre_clave = ? "
            f"ORDER BY {_num('id')} LIMIT 1", (estudiante_id, clave)).fetchone()
        if fila:
            return fila["id"], fila["nombre"], False
        pid = self._nuevo_codigo("proyecto")
        self.con.execute(
            "INSERT INTO proyecto (id, estudiante_id, nombre, nombre_clave, creado_en) VALUES (?, ?, ?, ?, ?)",
            (pid, estudiante_id, nombre, clave, datetime.now().isoformat(timespec="seconds")))
        self.con.commit()
        return pid, nombre, True

    # ---- requisitos -------------------------------------------------------
    def _consulta_requisitos(self, proyecto_id, identificador=None, incluir_descartados=False):
        sql = """
            SELECT r.id AS req_id, r.identificador AS id, r.descartado_en,
                   v.id AS version_id, v.texto, v.intento, v.n_observaciones
            FROM requisito r JOIN version v ON v.requisito_id = r.id
            WHERE r.proyecto_id = ?
              AND v.intento = (SELECT MAX(intento) FROM version WHERE requisito_id = r.id)
        """
        params = [proyecto_id]
        if not incluir_descartados:
            sql += " AND r.descartado_en IS NULL"
        if identificador is not None:
            sql += " AND r.identificador = ?"
            params.append(identificador)
        sql += f" ORDER BY {_num('r.id')}"
        return [dict(f) for f in self.con.execute(sql, params).fetchall()]

    def requisitos(self, proyecto_id):
        """Última versión de cada requisito ACTIVO. Claves: id, texto, intento, n_observaciones."""
        return self._consulta_requisitos(proyecto_id)

    def buscar_requisito(self, proyecto_id, identificador, incluir_descartados=False):
        filas = self._consulta_requisitos(proyecto_id, identificador, incluir_descartados)
        return filas[0] if filas else None

    def descartar_requisito(self, proyecto_id, identificador):
        """Baja lógica: el requisito deja de verse y de analizarse, pero se conserva
        con todas sus versiones. Devuelve True si había un requisito activo."""
        cur = self.con.execute(
            "UPDATE requisito SET descartado_en = ? "
            "WHERE proyecto_id = ? AND identificador = ? AND descartado_en IS NULL",
            (datetime.now().isoformat(timespec="seconds"), proyecto_id, identificador))
        self.con.commit()
        return cur.rowcount > 0

    def siguiente_id(self, proyecto_id, prefijo="RF"):
        mayor = 0
        for f in self.con.execute("SELECT identificador FROM requisito WHERE proyecto_id = ?",
                                  (proyecto_id,)).fetchall():
            m = re.fullmatch(rf"{prefijo}-(\d+)", f["identificador"], re.I)
            if m:
                mayor = max(mayor, int(m.group(1)))
        return f"{prefijo}-{mayor + 1:02d}"

    def resolver_identificador(self, proyecto_id, id_escrito, texto):
        """Decide a qué requisito corresponde el texto analizado.
        Devuelve (identificador, estado, existente) con estado en:
          'nuevo'     : ID escrito que todavía no existe
          'version'   : nueva versión de un requisito existente
          'asignado'  : no traía ID; se le asignó el siguiente libre
          'conflicto' : el ID ya pertenece a OTRO requisito (texto muy distinto)
          'descartado': el ID pertenece a un requisito descartado (no se reutiliza)
        """
        if id_escrito:
            existente = self.buscar_requisito(proyecto_id, id_escrito, incluir_descartados=True)
            if existente is None:
                return id_escrito, "nuevo", None
            if existente["descartado_en"]:
                return existente["id"], "descartado", existente
            if _similitud(existente["texto"], texto) >= UMBRAL_REVISION:
                return existente["id"], "version", None
            return existente["id"], "conflicto", existente
        for ex in self.requisitos(proyecto_id):
            if _igual(ex["texto"], texto):
                return ex["id"], "version", None      # mismo enunciado analizado otra vez
        return self.siguiente_id(proyecto_id), "asignado", None

    # ---- versiones y observaciones ---------------------------------------
    def guardar_version(self, proyecto_id, identificador, texto, observaciones):
        """Guarda un intento. Devuelve {version_id, intento, nueva}.
        Si el texto no cambió respecto del último intento, no crea otra versión."""
        fila = self.con.execute(
            "SELECT id FROM requisito WHERE proyecto_id = ? AND identificador = ?",
            (proyecto_id, identificador)).fetchone()
        if fila is None:
            req_id = self._nuevo_codigo("requisito")
            self.con.execute(
                "INSERT INTO requisito (id, proyecto_id, identificador) VALUES (?, ?, ?)",
                (req_id, proyecto_id, identificador))
        else:
            req_id = fila["id"]

        ultima = self.con.execute(
            "SELECT id, intento, texto FROM version WHERE requisito_id = ? ORDER BY intento DESC LIMIT 1",
            (req_id,)).fetchone()
        if ultima and _igual(ultima["texto"], texto):
            self.con.commit()
            return {"version_id": ultima["id"], "intento": ultima["intento"], "nueva": False}

        intento = (ultima["intento"] if ultima else 0) + 1
        version_id = self._nuevo_codigo("version")
        self.con.execute(
            "INSERT INTO version (id, requisito_id, intento, texto, fecha, n_observaciones) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (version_id, req_id, intento, texto, datetime.now().isoformat(timespec="seconds"), len(observaciones)))
        self._insertar_observaciones(version_id, "requisito", observaciones)
        self.con.commit()
        return {"version_id": version_id, "intento": intento, "nueva": True}

    def _insertar_observaciones(self, version_id, ambito, observaciones):
        inicio = self._ultimo_numero("observacion")
        self.con.executemany(
            "INSERT INTO observacion (id, version_id, ambito, categoria, tipo, explicacion, sugerencia, ejemplo) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(f"{PREFIJOS['observacion']}{inicio + i:02d}", version_id, ambito, o["categoria"], o["tipo"],
              o["explicacion"], o["sugerencia"], o.get("ejemplo")) for i, o in enumerate(observaciones, 1)])

    def guardar_observaciones(self, version_id, ambito, observaciones):
        self._insertar_observaciones(version_id, ambito, observaciones)
        self.con.commit()

    def detalle_proyecto(self, proyecto_id):
        """Requisitos con su evolución y las observaciones de su última versión."""
        res = []
        for r in self._consulta_requisitos(proyecto_id):
            vers = self.con.execute(
                "SELECT n_observaciones FROM version WHERE requisito_id = ? ORDER BY intento",
                (r["req_id"],)).fetchall()
            obs = self.con.execute(
                "SELECT categoria, tipo, explicacion, sugerencia, ejemplo FROM observacion "
                f"WHERE version_id = ? AND ambito = 'requisito' ORDER BY {_num('id')}",
                (r["version_id"],)).fetchall()
            r["evolucion"] = [v["n_observaciones"] for v in vers]
            r["observaciones"] = [dict(o) for o in obs]
            r["versiones"] = self.versiones_de(r["req_id"])
            res.append(r)
        return res

    def versiones_de(self, requisito_id):
        """Todos los intentos de un requisito, con las observaciones que recibió cada uno.
        'observaciones' son las del propio requisito y 'consistencia' las del conjunto."""
        campos = "categoria, tipo, explicacion, sugerencia, ejemplo"
        res = []
        for v in self.con.execute(
                "SELECT id, intento, texto, fecha, n_observaciones FROM version "
                "WHERE requisito_id = ? ORDER BY intento", (requisito_id,)).fetchall():
            def observaciones(ambito, version_id=v["id"]):
                filas = self.con.execute(
                    f"SELECT {campos} FROM observacion WHERE version_id = ? AND ambito = ? "
                    f"ORDER BY {_num('id')}", (version_id, ambito)).fetchall()
                return [dict(o) for o in filas]
            res.append({"intento": v["intento"], "fecha": v["fecha"], "texto": v["texto"],
                        "n_observaciones": v["n_observaciones"],
                        "observaciones": observaciones("requisito"),
                        "consistencia": observaciones("conjunto")})
        return res

    # ---- exportación para investigación ----------------------------------
    def exportar_csv(self, carpeta, prefijo=None):
        """Exporta toda la base a dos CSV (versiones y observaciones). Devuelve las rutas.
        Si no se indica prefijo, se usa 'datos_AAAAMMDD_HHMMSS'."""
        if not prefijo:
            prefijo = datetime.now().strftime("datos_%Y%m%d_%H%M%S")
        base = """
            FROM version v
            JOIN requisito r ON r.id = v.requisito_id
            JOIN proyecto p ON p.id = r.proyecto_id
            JOIN estudiante e ON e.id = p.estudiante_id
        """
        versiones = self.con.execute(f"""
            SELECT e.codigo AS estudiante, p.nombre AS proyecto, r.identificador, r.descartado_en,
                   v.intento, v.fecha, v.texto, v.n_observaciones,
                   (SELECT group_concat(o.tipo, ' | ') FROM observacion o
                    WHERE o.version_id = v.id AND o.ambito = 'requisito') AS reglas_incumplidas
            {base} ORDER BY e.codigo, p.nombre, r.identificador, v.intento
        """).fetchall()
        observaciones = self.con.execute(f"""
            SELECT e.codigo AS estudiante, p.nombre AS proyecto, r.identificador, v.intento,
                   o.ambito, o.categoria, o.tipo, o.explicacion
            {base} JOIN observacion o ON o.version_id = v.id
            ORDER BY e.codigo, p.nombre, r.identificador, v.intento, (o.ambito = 'conjunto'), {_num('o.id')}
        """).fetchall()

        ruta_v = os.path.join(carpeta, f"{prefijo}_versiones.csv")
        ruta_o = os.path.join(carpeta, f"{prefijo}_observaciones.csv")
        for ruta, filas, limpiar in ((ruta_v, versiones, ("reglas_incumplidas",)),
                                     (ruta_o, observaciones, ("explicacion",))):
            with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                columnas = filas[0].keys() if filas else []
                w.writerow(columnas)
                for fila in filas:
                    w.writerow([quitar_markup(fila[c]) if c in limpiar else fila[c] for c in columnas])
        return ruta_v, ruta_o
