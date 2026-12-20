import difflib
import re
import unicodedata

import spacy

MODELO = "es_core_news_sm"
MIN_PALABRAS = 4  
_NLP = None


def precargar_modelo():
    """Carga el modelo una sola vez. Lanza RuntimeError con un mensaje claro si falta."""
    global _NLP
    if _NLP is None:
        try:
            _NLP = spacy.load(MODELO, disable=["ner"])
        except OSError as e:
            raise RuntimeError(
                f"No se encontró el modelo de spaCy '{MODELO}'.\n"
                f"Instalalo con:  python -m spacy download {MODELO}"
            ) from e
    return _NLP

def _norm(s):
    """Minúsculas y sin tildes, para comparar sin depender de la ortografía del estudiante."""
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _forma(t):
    return _norm(t.text)


def _lema(t):
    return _norm(t.lemma_)


def _obs(categoria, tipo, explicacion, sugerencia, ejemplo=None, ids=None):
    return {
        "categoria": categoria,
        "tipo": tipo,
        "explicacion": explicacion,
        "sugerencia": sugerencia,
        "ejemplo": ejemplo,
        "ids": list(ids) if ids else [],   # requisitos involucrados (análisis del conjunto)
    }


CAT_ESTRUCTURA = "ESTRUCTURA"
CAT_CALIDAD = "CARACTERÍSTICAS DE CALIDAD"
CAT_LINGUISTICOS = "CRITERIOS LINGÜÍSTICOS"
CAT_TRAZ = "TRAZABILIDAD"
CAT_CONJUNTO = "CONSISTENCIA ENTRE REQUISITOS"
_ORDEN_CAT = {CAT_ESTRUCTURA: 0, CAT_CALIDAD: 1, CAT_LINGUISTICOS: 2, CAT_TRAZ: 3, CAT_CONJUNTO: 4}



# Léxicos# ---------------------------------------------------------------------------
ACTORES = {"sistema", "aplicacion", "software", "usuario", "cliente",
           "administrador", "plataforma"}

MODALES_FUERTES_FORMA = {"debera", "deberan"}
MODALES_DEBILES_FORMA = {"deberia", "deberian", "podria", "podrian", "debe",
                         "deben", "puede", "pueden", "podra", "podran"}

VERBOS_INFORMALES = {"arrojar", "tirar", "mandar", "traer", "poner", "chequear"}

def _plural(p):
    return p + ("s" if p[-1] in "aeiou" else "es")


def _variantes(en_o=(), otros=(), fijos=()):
    """Genera género y número: 'rapido' -> rapido, rapida, rapidos, rapidas."""
    r = set(fijos)
    for a in en_o:
        r |= {a, a[:-1] + "a", a + "s", a[:-1] + "as"}
    for a in otros:
        r |= {a, _plural(a)}
    return r


# Todo en minúscula y sin tildes (el texto se normaliza antes de comparar).
TERMINOS_AMBIGUOS = _variantes(
    # adjetivos terminados en -o  (se agregan -a, -os, -as)
    en_o=[
        "rapido", "lento", "inmediato", "bueno", "optimo", "optimizado", "mejorado",
        "correcto", "adecuado", "apropiado", "seguro", "robusto", "automatico",
        "sencillo", "intuitivo", "claro", "comodo", "agradable", "atractivo", "bonito", "moderno",
        "mucho", "poco", "demasiado", "alguno", "cierto", "numeroso", "pequeno",
        "todo", "significativo", "avanzado", "antelacion","urgente", "inteligente", "oportuna",
        "anomalia", "alta disponibilidad", "en todo momento","grandes volumenes", "rendimiento habitual",
        "moderno", "atractivo", "agradable", "altamente escalable", "crecimiento futuro",
        "minimo", "pocos recursos", "imprevistos", "fluidamente", "mayoria", "superior",
        "etcetera", "etc", 
        "personalizado",  
    ],
    # adjetivos terminados en -e o consonante  (se agrega -s / -es)
    otros=[
        "eficiente", "facil", "flexible", "amigable", "estable", "potente", "confiable",
        "fiable", "escalable", "mantenible", "extensible", "usable", "suficiente",
        "razonable", "aceptable", "grande", "similar", "normal", "habitual", "usual",
        "relevante", "bastante","mejor","mas","superior",
    ],
    # adverbios, verbos y palabras que no varían
    fijos=[
        # adverbios de modo
        "rapidamente", "eficientemente", "eficazmente", "facilmente", "automaticamente",
        "adecuadamente", "apropiadamente", "correctamente", "claramente", "optimamente",
        "razonablemente", "suficientemente",
        # adverbios de tiempo y frecuencia
        "inmediatamente", "pronto", "normalmente", "habitualmente", "usualmente",
        "generalmente", "frecuentemente", "periodicamente", "regularmente",
        "ocasionalmente", "eventualmente", "oportunamente", "aproximadamente",
        # absolutos y cuantificadores
        "siempre", "nunca", "jamas", "cualquier", "cualquiera", "varios", "varias",
        "algun", "buen", "gran", "cosa", "cosas",
        # verbos de mejora vaga
        "optimizar", "minimizar", "maximizar", "agilizar", "mejorar",
        # otros
        "eficaz", "eficaces", "etc", "etcetera", "tbd", "tbc",
    ],
)

# Frases ambiguas
FRASES_AMBIGUAS = [
    r"sin (errores|fallos|problemas|inconvenientes|demoras?|retrasos?)",
    r"lo (mas|antes) \w+ posible", r"tan \w+ como sea posible",
    r"de (forma|manera|modo) (adecuada|correcta|eficiente|eficaz|apropiada|optima|segura|rapida|facil|sencilla|intuitiva|amigable|transparente)",
    r"facil de usar", r"user.?friendly",
    r"(buena|alta|buen|alto|optima|optimo|excelente) (calidad|rendimiento|desempeno|performance)",
    r"en tiempo real",
    r"tiempo (razonable|prudencial|adecuado|aceptable|prudente|corto|minimo)",
    r"a la brevedad", r"cuanto antes", r"en breve", r"en poco tiempo",
    r"con (cierta )?frecuencia", r"con regularidad", r"de vez en cuando", r"a veces",
    # ... tus otras frases actuales ...
    r"(por agotarse|sin stock|poco stock|escaso|faltante)",
    r"(cuando|si) (el stock|la mercaderia|el producto) (este|sea|baje)",
    
]

# Frases escapatoria y marcadores de requisito abierto o sin definir
FRASES_ESCAPATORIA = [
    r"si es posible", r"de ser posible", r"cuando corresponda", r"segun corresponda",
    r"segun sea necesario", r"cuando sea necesario", r"si fuera necesario",
    r"si es necesario", r"de ser necesario", r"en la medida de lo posible",
    r"y/o", r"entre otros", r"u otros", r"y otros", r"y demas", r"y similares",
    r"y asi sucesivamente", r"tales como", r"por ejemplo", r"no limitado a",
    r"sin limitarse a", r"a definir", r"por definir", r"a determinar",
    r"por determinar", r"a confirmar", r"entre otros", r"tales como", r"tbd", r"casos especiales",
]
FRASES_REDUNDANTES = r"\b(capaz de|capaces de|capacidad de|capacidad para)\b"
DEMOSTRATIVOS = {"esto", "eso", "aquello", "ello", "este", "esta", "ese", "esa",
                 "estos", "estas", "esos", "esas", "aquel", "aquella"}
OBJETOS_GENERICOS = {"archivo", "fichero", "documento", "informe", "reporte", "dato",
                     "informacion", "registro", "mensaje", "notificacion", "resultado"}
ESPECIFICADORES = {"de", "del", "que", "con", "para", "segun", "en"}   # "archivo de pagos", "datos del cliente"
CONSTRUCCIONES_DEBILES = {"contar": "con", "disponer": "de", "poseer": None}   # verbo -> preposición
OBJETIVOS_NEGATIVOS = {"evitar", "prevenir", "impedir"}
RE_MEDIBLE = re.compile(
    r"\d|\b(dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|cien|ciento|mil|medio|media|"
    r"diari[oa]s?|semanal(?:es)?|mensual(?:es)?|trimestral(?:es)?|anual(?:es)?|"
    r"cada (?:hora|dia|semana|mes|ano)|todos los (?:dias|meses|anos))\b")
UNIDADES_TIEMPO = {"dia", "dias", "semana", "semanas", "mes", "meses", "ano", "anos", "hora", "horas",
                   "minuto", "minutos", "segundo", "segundos", "noche", "noches", "lunes", "martes",
                   "miercoles", "jueves", "viernes", "sabado", "sabados", "domingo", "domingos"}
# Verbos que habilitan o introducen la acción real: "permitir al usuario MODIFICAR ..."
VERBOS_HABILITADORES = {"permitir", "posibilitar", "dejar", "lograr", "intentar", "pretender", "soler"}
# Sustantivos de "salida" (reportes, resultados)
REPORTE_SUSTANTIVOS = _variantes(otros=["estadistica", "reporte", "informe", "metrica", "indicador",
                                         "listado", "grafico", "consulta", "tablero", "resumen", "ranking"])
POSESIVOS = {"su", "sus", "suyo", "suya", "suyos", "suyas"}
ACTORES_SISTEMA = {"sistema", "aplicacion", "software", "plataforma"}
COMPARATIVOS = {"mejor", "mejores", "peor", "peores"}
CONECTORES_COMPUESTOS = r"\b(ademas|asi como|posteriormente|luego|despues)\b"

GRUPOS_SINONIMOS = [
    ({"usuario", "cliente"}, "el rol de la persona que usa el sistema"),
    ({"sistema", "aplicacion", "software", "plataforma"}, "el software"),
]
COPULATIVOS = {"ser", "estar"}
DEPS_COMPLEMENTO = {"obj", "iobj", "obl", "obl:arg", "xcomp", "ccomp", "advcl"}


CREDENCIALES = {"contrasena", "clave", "password", "pin"}


def _lemas_sin_credencial(doc):
    """Conjunto de lemas del enunciado, sin contar 'usuario' cuando es una credencial
    ('usuario y contraseña', 'nombre de usuario') y no el rol de una persona."""
    toks = list(doc)
    lemas = set()
    for i, t in enumerate(toks):
        lema = _lema(t)
        if lema == "usuario":
            if i >= 2 and _forma(toks[i - 2]) == "nombre" and _forma(toks[i - 1]) == "de":
                continue                                      # "nombre de usuario"
            j = i + 1
            while j < len(toks) and (toks[j].is_punct or _forma(toks[j]) in ("y", "o", "e", "u", "con")):
                j += 1
            if j < len(toks) and _lema(toks[j]) in CREDENCIALES:
                continue                                      # "usuario y contraseña"
            if (i >= 2 and _forma(toks[i - 1]) in ("y", "o", "e", "u")
                    and _lema(toks[i - 2]) in CREDENCIALES):
                continue                                      # "contraseña y usuario"
        lemas.add(lema)
    return lemas


def _objetos_genericos(doc):
    """Objeto directo genérico (archivo, datos, informe...) sin nada que lo especifique."""
    toks = list(doc)
    hallados = []
    for i, t in enumerate(toks):
        if t.pos_ != "NOUN" or _lema(t) not in OBJETOS_GENERICOS:
            continue
        if t.dep_ not in ("obj", "dobj"):
            continue                                   # solo el objeto directo de la acción
        if any(c.dep_ in ("amod", "acl", "appos") for c in t.children):
            continue                                   # tiene adjetivo, oración o aposición
        sig = toks[i + 1] if i + 1 < len(toks) else None
        if sig is not None:
            # En "datos de contacto", el complemento no siempre precisa
            # qué información debe almacenarse.
            complemento_no_precisa_datos = (
                _lema(t) == "dato" and _forma(sig) in ("de", "del")
            )
            if (sig.pos_ in ("ADJ", "VERB") or
                    (_forma(sig) in ESPECIFICADORES and not complemento_no_precisa_datos)):
                continue
        hallados.append(t.text)
    return hallados


def _construcciones_debiles(doc):
    """'contar con', 'disponer de', 'poseer': dicen que algo existe, no qué hace el sistema."""
    toks = list(doc)
    hallados = []
    for i, t in enumerate(toks):
        lema = _lema(t)
        if lema not in CONSTRUCCIONES_DEBILES or t.pos_ not in ("VERB", "AUX"):
            continue
        prep = CONSTRUCCIONES_DEBILES[lema]
        sig = toks[i + 1] if i + 1 < len(toks) else None
        if prep is None:
            hallados.append(t.text)
        elif sig is not None and _forma(sig) == prep:
            hallados.append(f"{t.text} {sig.text}")
    return hallados


def _objetivos_negativos(doc):
    """'evitar', 'prevenir', 'impedir': objetivos en negativo, imposibles de comprobar por completo."""
    return [t.text for t in doc if _lema(t) in OBJETIVOS_NEGATIVOS and t.pos_ in ("VERB", "AUX")]


RE_ACRONIMO = re.compile(r"\b[A-Z]{2,}[A-Z0-9\-]*\b")      # RSA, AES, HTTPS, SHA-256...
RE_MECANISMO = re.compile(r"\b(cifrad[oa]s?|encriptad[oa]s?|hash|bcrypt|token|certificad[oa]s?|https|ssl|tls)\b")


def _tiene_mecanismo(texto):
    """Nombra un mecanismo o estándar concreto (RSA, cifrado, hash...): se verifica por inspección."""
    return bool(RE_ACRONIMO.search(texto)) or bool(RE_MECANISMO.search(_norm(texto)))


def _tiene_valor_medible(texto):
    """Hay un número, una cantidad o una frecuencia (diaria, mensual, cada hora...)."""
    return bool(RE_MEDIBLE.search(_norm(texto)))


def _es_frecuencia(toks, i):
    """'todos los días', 'todas las noches': es una frecuencia concreta y no un cuantificador vago."""
    if _lema(toks[i]) != "todo":
        return False
    j = i + 1
    if j < len(toks) and _forma(toks[j]) in ("los", "las", "el", "la"):
        j += 1
    return j < len(toks) and _forma(toks[j]) in UNIDADES_TIEMPO


def _posesivos_ambiguos(doc):
    """Devuelve (posesivos, actores) si 'su/sus' no tiene un antecedente claro:
    ningún actor en el enunciado, más de uno, o un único actor que es el propio sistema."""
    posesivos = [t.text for t in doc if _forma(t) in POSESIVOS]
    if not posesivos:
        return [], []
    actores = sorted({_lema(t) for t in doc if _lema(t) in ACTORES})
    ambiguo = (len(actores) == 0 or len(actores) >= 2
               or (len(actores) == 1 and actores[0] in ACTORES_SISTEMA))
    return (posesivos, actores) if ambiguo else ([], actores)


# Clasificación de modales
def _clasificar_modal(t):
    """Devuelve 'fuerte', 'debil' o None."""
    forma, lema = _forma(t), _lema(t)
    if forma in MODALES_FUERTES_FORMA:
        return "fuerte"
    if lema in ("deber", "poder") and t.pos_ in ("VERB", "AUX"):
        if lema == "deber" and "Fut" in t.morph.get("Tense") and "Ind" in t.morph.get("Mood"):
            return "fuerte"
        return "debil"
    if forma in MODALES_DEBILES_FORMA:
        return "debil"
    return None


# Motor principal
def _analizar_enunciado(texto):
    """Reglas sobre el enunciado ya sin el identificador."""
    nlp = precargar_modelo()
    doc = nlp(texto)
    texto_norm = _norm(texto)
    res = []

    palabras = [t for t in doc if not t.is_punct and not t.is_space]

    # ---- 1. ESTRUCTURA -----------------------------------------------------
    if len(palabras) < MIN_PALABRAS:
        res.append(_obs(
            CAT_ESTRUCTURA, "Estructura Sintáctica (El enunciado no cumple la estructura requerida)",
            f"El enunciado tiene solo [b]{len(palabras)} palabras[/b] y no completa la estructura formal "
            "de un requisito: [b]Actor + 'deberá' + verbo de acción + objeto + condición/restricción[/b].",
            "Reformular el enunciado completando cada componente de la estructura.",
            "Mal: «Login de usuarios» -> Mejor: «El sistema (actor) deberá (obligación) permitir "
            "(acción) al usuario iniciar sesión (objeto) con correo y contraseña (restricción)»."))

    # Actor: se busca el sujeto sintáctico
    sujetos = [t for t in doc if t.dep_.startswith("nsubj")]
    actor_en_sujeto = any(_lema(t) in ACTORES for t in sujetos)
    actor_en_texto = any(_lema(t) in ACTORES for t in doc)
    if not actor_en_texto:
        res.append(_obs(
            CAT_ESTRUCTURA, "Estructura Sintáctica (Falta de Actor)",
            "No se identifica la entidad responsable de ejecutar la acción.",
            "Iniciar el enunciado con el sujeto (por ejemplo 'El sistema…' o 'El usuario…').",
            "Mal: «Deberá enviar un correo de confirmación al registrarse» -> "
            "Mejor: «El sistema deberá enviar un correo de confirmación al registrarse»."))
    elif not actor_en_sujeto:
        res.append(_obs(
            CAT_ESTRUCTURA, "Estructura Sintáctica (El actor no es el sujeto)",
            "Se menciona un actor, pero no aparece como sujeto de la oración "
            "(posible voz pasiva o construcción impersonal).",
            "Redactar en voz activa, con el actor como sujeto de la acción.",
            "Mal: «Se deberá permitir al usuario cambiar la clave» -> "
            "Mejor: «El sistema deberá permitir al usuario cambiar la clave»."))

    # Modales y verbo de acción
    modales = [(t, _clasificar_modal(t)) for t in doc]
    modales = [(t, c) for t, c in modales if c]
    debiles = [t.text for t, c in modales if c == "debil"]
    hay_fuerte = any(c == "fuerte" for _, c in modales)

    if debiles and not hay_fuerte:
        res.append(_obs(
            CAT_ESTRUCTURA, "Estructura Sintáctica (Verbo Modal Débil)",
            f"Utiliza verbos condicionales o débiles: [b]{', '.join(sorted(set(debiles)))}[/b].",
            "La norma exige el verbo de obligación formal: 'El sistema [b]deberá[/b]…'.",
            "Mal: «El sistema debería guardar los datos» -> Mejor: «El sistema deberá guardar los datos»."))
    elif not hay_fuerte:
        res.append(_obs(
            CAT_ESTRUCTURA, "Estructura Sintáctica (Ausencia de Verbo Obligatorio)",
            "No se encuentra el verbo de obligación 'deberá' que establece qué debe cumplir el sistema.",
            "Incluir 'deberá' seguido de un verbo en infinitivo.",
            "Mal: «El sistema guarda los datos del cliente» -> Mejor: «El sistema deberá guardar los datos del cliente»."))

    # Verbos de acción: infinitivos distintos del modal. Se incluyen los copulativos
    acciones = [t for t in doc
                if t.pos_ in ("VERB", "AUX") and "Inf" in t.morph.get("VerbForm")
                and _lema(t) not in ("deber", "poder")]
    hay_copulativo = any(_lema(v) in COPULATIVOS for v in acciones)

    if hay_fuerte and not acciones:
        res.append(_obs(
            CAT_ESTRUCTURA, "Estructura Sintáctica (Falta verbo de acción)",
            "Se usa 'deberá', pero no se detecta un verbo en infinitivo que indique qué acción realiza el sistema.",
            "Completar con el verbo que expresa la capacidad requerida.",
            "Mal: «El sistema deberá la lista de productos» -> "
            "Mejor: «El sistema deberá mostrar la lista de productos»."))
    elif (acciones and not hay_copulativo
          and all(not ({c.dep_ for c in v.children} & DEPS_COMPLEMENTO) for v in acciones)):
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Completo' (Posible falta de objeto o condición)",
            f"El verbo [b]{acciones[0].text}[/b] no tiene objeto ni complemento asociado: "
            "no queda claro sobre qué actúa el sistema.",
            "Indicar el objeto de la acción y, si corresponde, la condición o restricción.",
            "Mal: «El sistema deberá notificar» -> "
            "Mejor: «El sistema deberá notificar al docente cuando un estudiante entregue una tarea»."))
   
   # ---- REGLA: Verbos informales o coloquiales ----
    verbos_encontrados = [t.text for t in doc if t.pos_ == "VERB" and _lema(t) in VERBOS_INFORMALES]
    if verbos_encontrados:
        res.append(_obs(
            CAT_LINGUISTICOS, "Vocabulario Informal / Poco Técnico",
            f"Se utiliza un verbo informal o coloquial: [b]{', '.join(set(verbos_encontrados))}[/b].",
            "Emplear terminología técnica formal y precisa acorde a la especificación de software.",
            "Mal: «El sistema deberá arrojar avisos» -> Mejor: «El sistema deberá generar notificaciones»."
        )) 
    # ---- REGLA: Detección de verbos soporte con nominalizaciones ----
    verbos_soporte = {"realizar", "efectuar", "hacer", "llevar"}
    sustantivos_accion = {
        "almacenamiento", "registro", "calculo", "procesamiento", 
        "gestion", "actualizacion", "obtencion", "generacion", "emision"
    }
    
    hallazgos_soporte = []
    for t in doc:
        if _lema(t) in verbos_soporte:
            hijos_sustantivos = [child for child in t.children if _lema(child) in sustantivos_accion]
            if hijos_sustantivos:
                hallazgos_soporte.append(f"{t.text} {hijos_sustantivos[0].text}")
                
    if hallazgos_soporte:
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Singular / Precisión' (Verbo Soporte con Nominalización)",
            f"Se detectó el uso de un verbo soporte junto a un sustantivo de acción: [b]{', '.join(hallazgos_soporte)}[/b]. "
            "Esto suele ocultar la acción real detrás de un sustantivo.",
            "Reemplazar por el verbo de acción directo correspondiente (ej. cambiar 'realizar obtención' por 'obtener' o 'generar').",
            "Mal: «El sistema deberá realizar obtención de datos» -> "
            "Mejor: «El sistema deberá obtener los datos»."
        ))

    # Acciones coordinadas expresadas como sustantivos: "realizar almacenamiento de X y registro de Y"
    if hallazgos_soporte:
        nominales = [t for t in doc if _lema(t) in sustantivos_accion]
        coordinadas = []
        for a, b in zip(nominales, nominales[1:]):
            entre = doc[a.i + 1:b.i]                   # lo que hay entre las dos acciones
            if any(_forma(x) in ("y", "e") for x in entre) and not any(x.pos_ == "VERB" for x in entre):
                coordinadas.append(f"{a.text} y {b.text}")
        if coordinadas:
            res.append(_obs(
                CAT_CALIDAD, "Característica 'Singular' (Requisito compuesto: acciones coordinadas)",
                f"El enunciado junta dos acciones expresadas como sustantivos: [b]{', '.join(coordinadas)}[/b]. "
                "Cada una es una capacidad distinta que se prueba por separado.",
                "Dividir en requisitos atómicos, uno por acción, usando el verbo directo en cada uno.",
                "Mal: «El sistema deberá realizar almacenamiento de datos de contacto y registro de compras» -> "
                "Mejor: (1) «El sistema deberá almacenar los datos de contacto del cliente» y "
                "(2) «El sistema deberá registrar las compras del cliente»."))

    # Enumeración de reportes o resultados distintos (solo si lo enumerado son salidas, no atributos de un dato)
    if (texto_norm.count(",") >= 1 and re.search(r",.*?\s+y\s+", texto_norm)
            and any(_forma(t) in REPORTE_SUSTANTIVOS or _lema(t) in REPORTE_SUSTANTIVOS for t in doc)):
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Singular' (Requisito Multi-temático / Enumeración oculta)",
            "El enunciado agrupa múltiples temas, métricas o reportes distintos en un solo requisito utilizando una enumeración.",
            "Dividir el requisito en varios puntos atómicos, uno por cada temática o reporte que se deba generar.",
            "Mal: «El sistema deberá generar estadísticas de ventas, demanda y movimientos» -> "
            "Mejor: Separar en requisitos independientes para cada tipo de estadística."
        ))
    # ---- 2. CARACTERÍSTICAS DE CALIDAD ------------------------------------

    # Objeto genérico: "el archivo", "los datos", "la información" sin especificar
    genericos = _objetos_genericos(doc)
    if genericos:
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Completo' (Objeto genérico sin especificar)",
            f"[b]{', '.join(dict.fromkeys(genericos))}[/b] es un término genérico: no queda claro "
            "cuál es, qué contiene ni de dónde proviene.",
            "Especificar el objeto: cuál es, su contenido o formato y, si corresponde, "
            "cuándo y en qué condiciones se realiza la acción.",
            "Mal: «El sistema deberá transferir el archivo al banco» -> Mejor: «El sistema deberá "
            "transferir al banco el archivo de pagos en formato CSV todos los días a las 18:00»."))

    # A. Sin ambigüedad
    ambiguas = []
    toks_amb = list(doc)
    for i, t in enumerate(toks_amb):
        if t.is_punct:
            continue
        if _forma(t) in TERMINOS_AMBIGUOS or _lema(t) in TERMINOS_AMBIGUOS:
            if _es_frecuencia(toks_amb, i):
                continue                               # "todos los días" no es vago
            ambiguas.append(t.text)
    for patron in FRASES_AMBIGUAS:
        m = re.search(rf"\b{patron}\b", texto_norm)
        if m:
            ambiguas.append(m.group(0))
    if ambiguas:
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Sin Ambigüedad' (Incumplida)",
            f"Contiene términos subjetivos o vagos: [b]{', '.join(dict.fromkeys(ambiguas))}[/b].",
            "Reemplazar por criterios objetivos, medibles y verificables (tiempos, cantidades, porcentajes).",
            "Mal: «El sistema deberá responder rápido» -> "
            "Mejor: «El sistema deberá responder las consultas en un máximo de 2 segundos»."))

    # B. Verificable: términos de calidad sin ningún valor medible
    tiene_numero = any(t.like_num or re.search(r"\d", t.text) for t in doc)
    if ambiguas and not tiene_numero:
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Verificable' (Sin valor medible)",
            "El requisito expresa un atributo de calidad pero no incluye ningún número, "
            "unidad o umbral que permita comprobarlo.",
            "Agregar un criterio de aceptación cuantificable que pueda verificarse con una prueba.",
            "Mal: «El sistema deberá ser eficiente» -> "
            "Mejor: «El sistema deberá soportar 200 usuarios concurrentes sin superar 3 segundos de respuesta»."))

# C. Singular / atómico: detección de múltiples acciones principales (evitando falsos positivos en subordinadas)
    verbos_conj = [t for t in doc
                   if t.pos_ == "VERB" and t.dep_ == "conj" and t.head.pos_ in ("VERB", "AUX")]
    hay_conector = re.search(CONECTORES_COMPUESTOS, texto_norm) and len(
        [v for v in acciones if _lema(v) not in VERBOS_HABILITADORES]) >= 2
    
    # Filtro de infinitivos que sean parte de cláusulas subordinadas (ej: "por expirar", "para validar")
    infinitivos_principales = []
    for t in doc:
        if _lema(t) in VERBOS_HABILITADORES or _forma(t) in VERBOS_HABILITADORES:
            continue                                   # "permitir ... modificar": la acción es el verbo que sigue
        if (t.pos_ == "VERB" and "Inf" in t.morph.get("VerbForm") and _lema(t) not in ("deber", "poder")) or \
           (re.search(r"[aei]r$", _forma(t)) and _forma(t) not in ("deber", "poder", "ser", "tener", "hacer")):
            # Verificamos que no esté precedido inmediatamente por preposiciones o nexos subordinantes
            antecesor = doc[t.i - 1] if t.i > 0 else None
            if antecesor and antecesor.text.lower() in ("por", "para", "de", "a", "con", "sin"):
                continue
            infinitivos_principales.append(t)
            
    todos_infinitivos = sorted(list({t.text.lower() for t in infinitivos_principales}))

    # Detectar nominalizaciones de acción coordinadas con el objeto principal.
    sustantivos_accion_atomicidad = {
        "almacenamiento", "registro", "calculo", "procesamiento",
        "gestion", "actualizacion", "obtencion", "generacion", "emision"
    }
    nominalizaciones_coordinadas = []
    for t in doc:
        if t.pos_ != "NOUN" or _lema(t) not in sustantivos_accion_atomicidad:
            continue

       
        coordinado_por_dependencia = (
            t.dep_ == "conj"
            and t.head.pos_ in ("NOUN", "PROPN")
            and t.head.dep_ in ("obj", "dobj", "obj:patient")
            and t.head.head.pos_ in ("VERB", "AUX")
        )

        coordinado_por_patron = False
        if t.i >= 2:
            nexo = _forma(doc[t.i - 1])
            objeto_previo = doc[t.i - 2]
            coordinado_por_patron = (
                nexo in ("y", "e")
                and objeto_previo.pos_ in ("NOUN", "PROPN")
                and objeto_previo.dep_ not in ("nsubj", "nsubj:pass")
                and any(v.i < objeto_previo.i and v.pos_ in ("VERB", "AUX")
                        and "Inf" in v.morph.get("VerbForm")
                        for v in doc)
            )

        if coordinado_por_dependencia or coordinado_por_patron:
            nominalizaciones_coordinadas.append(
                f"{doc[t.i - 2].text} / {t.text}" if coordinado_por_patron
                else f"{t.head.text} / {t.text}"
            )
    
    if (len(todos_infinitivos) > 1 or verbos_conj or hay_conector
            or nominalizaciones_coordinadas):
        if len(todos_infinitivos) > 1 and not verbos_conj:
            detalle = f"Se detectan múltiples acciones principales en un mismo enunciado: [b]{', '.join(todos_infinitivos)}[/b]."
        elif verbos_conj:
            pares = ", ".join(f"{v.head.text} / {v.text}" for v in verbos_conj)
            detalle = f"Se coordinan acciones distintas: [b]{pares}[/b]."
        elif nominalizaciones_coordinadas:
            detalle = (
                "Se detectan sustantivos de acción coordinados con el objeto "
                f"principal: [b]{', '.join(nominalizaciones_coordinadas)}[/b]."
            )
        else:
            detalle = "Se encadenan varias acciones mediante conectores."
            
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Singular' (Requisito Compuesto Detectado)",
            detalle,
            "Dividir en requisitos atómicos: cada uno debe expresar una sola capacidad o función.",
            "Mal: «El sistema deberá registrar el ingreso y pesar la carga» -> Mejor: "
            "(1) «El sistema deberá registrar el ingreso» y (2) «El sistema deberá pesar la carga»."))       
    
    # C2. Verbo de acción repetido: finalidad circular o acciones mezcladas
    usados = {}
    for t in doc:
        if (t.pos_ == "VERB" and _lema(t) not in ("deber", "poder", "ser", "estar", "haber")
                and set(t.morph.get("VerbForm")) & {"Inf", "Fin"}):
            usados.setdefault(_lema(t), []).append(t.lemma_)
    repetidos = {k: v for k, v in usados.items() if len(v) >= 2}
    if repetidos:
        verbo, formas = next(iter(repetidos.items()))
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Singular' (Verbo de acción repetido)",
            f"El verbo [b]{formas[0]}[/b] aparece [b]{len(formas)} veces[/b] en el mismo enunciado. "
            "Suele indicar una finalidad circular (se hace algo para hacer lo mismo) o dos acciones "
            "mezcladas en un solo requisito.",
            "Separar la acción de su finalidad. Si son dos capacidades, escribir dos requisitos; "
            "si es una sola, reformular para que la finalidad aporte información distinta.",
            "Mal: «El sistema deberá registrar un producto para registrar el listado» -> Mejor: "
            "(1) «El sistema deberá registrar un producto con código, descripción y stock inicial» y "
            "(2) «El sistema deberá mostrar el listado de productos registrados»."))

    # C3. Construcción débil: "contar con", "disponer de"
    debiles_c = _construcciones_debiles(doc)
    if debiles_c:
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Sin Ambigüedad' (Construcción débil)",
            f"[b]{', '.join(dict.fromkeys(debiles_c))}[/b] indica que algo existe, pero no qué hace el sistema "
            "ni cómo se comprueba.",
            "Reemplazar por un verbo de acción que describa el comportamiento que se puede verificar.",
            "Mal: «El sistema deberá contar con mecanismos de respaldo» -> Mejor: «El sistema deberá "
            "generar una copia de seguridad de la base de datos todos los días a las 02:00»."))

    # C4. Objetivo en negativo: "evitar", "prevenir", "impedir"
    negativos = _objetivos_negativos(doc)
    if negativos:
        res.append(_obs(
            CAT_CALIDAD, "Característica 'Verificable' (Objetivo en negativo)",
            f"[b]{', '.join(dict.fromkeys(negativos))}[/b] expresa algo que no debe ocurrir. "
            "Ninguna prueba puede demostrar que algo no ocurrirá nunca.",
            "Describir la medida concreta que toma el sistema y un valor que se pueda medir "
            "(frecuencia, tiempo, cantidad).",
            "Mal: «...para evitar la pérdida de información» -> Mejor: «...una copia de seguridad diaria "
            "que permita recuperar los datos en un máximo de 60 minutos»."))

    # D. Consistencia terminológica (dentro del enunciado)
    lemas = _lemas_sin_credencial(doc)
    for grupo, descripcion in GRUPOS_SINONIMOS:
        usados = sorted(grupo & lemas)
        if len(usados) > 1:
            res.append(_obs(
                CAT_CALIDAD, "Característica 'Consistente' (Terminología alternada)",
                f"Se usan [b]{' y '.join(usados)}[/b] para referirse a {descripcion}.",
                "Elegir un único término y mantenerlo en todo el documento.",
                "Mal: «El sistema deberá avisar al cliente; el usuario podrá…» -> usar siempre el mismo rol."))

    # ---- 3. CRITERIOS LINGÜÍSTICOS ----------------------------------------

    # E. Negación: 'no' que modifica a un verbo
    negaciones = [t.text for t in doc
                  if (_forma(t) == "no" and t.head.pos_ in ("VERB", "AUX"))
                  or _forma(t) in ("nunca", "jamas")]
    if negaciones:
        res.append(_obs(
            CAT_LINGUISTICOS, "Formulación Negativa",
            "La norma recomienda afirmaciones positivas en lugar de restricciones negativas.",
            "Reformular indicando qué debe hacer el sistema en lugar de lo que no debe hacer.",
            "Mal: «El sistema no deberá permitir contraseñas cortas» -> "
            "Mejor: «El sistema deberá exigir contraseñas de al menos 8 caracteres»."))

    # F. Redundancia ('capaz de', 'capacidad de')
    m = re.search(FRASES_REDUNDANTES, texto_norm)
    if m:
        res.append(_obs(
            CAT_LINGUISTICOS, "Redundancia Estructural",
            f"Se detecta la expresión [b]'{m.group(0)}'[/b], que agrega palabras sin aportar significado.",
            "Conectar directamente el sujeto con el verbo de acción.",
            "Mal: «El sistema deberá ser capaz de exportar reportes» -> "
            "Mejor: «El sistema deberá exportar reportes»."))

    # G. Frases escapatoria y 'y/o', 'etc.'
    escapes = [m.group(0) for p in FRASES_ESCAPATORIA
               if (m := re.search(rf"(?<!\w){p}(?!\w)", texto_norm))]
    if escapes:
        res.append(_obs(
            CAT_LINGUISTICOS, "Frases Escapatoria / Expresiones Abiertas",
            f"Expresiones que dejan el requisito abierto: [b]{', '.join(escapes)}[/b].",
            "Eliminarlas o reemplazarlas por la condición exacta o la lista completa.",
            "Mal: «El sistema deberá notificar por correo y/o SMS» -> "
            "Mejor: «El sistema deberá notificar por correo electrónico»."))

    # H. Pronombres demostrativos usados como pronombre (referencia vaga)
    pronombres = [t.text for t in doc if t.pos_ == "PRON" and _forma(t) in DEMOSTRATIVOS]
    if pronombres:
        res.append(_obs(
            CAT_LINGUISTICOS, "Referencia Ambigua (Pronombre)",
            f"El pronombre [b]{', '.join(pronombres)}[/b] no deja claro a qué elemento se refiere.",
            "Repetir el sustantivo al que se hace referencia.",
            "Mal: «El sistema deberá validar el formulario y guardarlo si esto es correcto» -> "
            "Mejor: «…si los datos del formulario son válidos»."))

    # H2. Posesivos (su, sus) sin antecedente claro
    posesivos, actores_pos = _posesivos_ambiguos(doc)
    if posesivos:
        if actores_pos:
            detalle = f"En el enunciado aparece {' / '.join(actores_pos)}"
        else:
            detalle = "El enunciado no nombra a ninguna entidad"
        res.append(_obs(
            CAT_LINGUISTICOS, "Referencia Ambigua (posesivo)",
            f"El posesivo [b]{', '.join(dict.fromkeys(posesivos))}[/b] no deja claro de quién es. "
            f"{detalle}, y no se sabe a cuál pertenece lo que se menciona.",
            "Reemplazar el posesivo por el sustantivo concreto, nombrando de quién se trata.",
            "Mal: «El sistema deberá verificar su límite crediticio» -> "
            "Mejor: «El sistema deberá verificar el límite crediticio del cliente»."))

    # I. Comparativos y superlativos
    comp = []
    for i, t in enumerate(doc):
        f = _forma(t)
        sig = doc[i + 1] if i + 1 < len(doc) else None
        if f in COMPARATIVOS:
            comp.append(t.text)
        elif f in ("mas", "menos") and sig is not None and sig.pos_ in ("ADJ", "ADV"):
            comp.append(f"{t.text} {sig.text}")
        elif "Abs" in t.morph.get("Degree") or re.search(r"[aeo]?(isim)[oa]s?$", f):
            comp.append(t.text)
    if comp:
        res.append(_obs(
            CAT_LINGUISTICOS, "Comparativos / Superlativos",
            f"Expresiones comparativas sin punto de referencia: [b]{', '.join(dict.fromkeys(comp))}[/b].",
            "Indicar contra qué se compara o dar un valor concreto.",
            "Mal: «El sistema deberá ser más rápido» -> "
            "Mejor: «El sistema deberá responder en menos de 2 segundos»."))

    res.sort(key=lambda o: _ORDEN_CAT[o["categoria"]])  # estable: agrupa por categoría
    return res


# Trazabilidad: identificador
RE_ID = re.compile(
    r"^\s*[\[\(]?\s*(RNF|RF|REQ)\s*[#\-_:.]?\s*0*(\d+)\s*[\]\)]?\s*[:\-.]?\s*", re.I)


def extraer_metadatos(texto):
    """Separa el identificador (RF#1, RF-01, RNF 2...) del enunciado.
    Devuelve (texto_limpio, id_normalizado | None)."""
    id_req = None
    m = RE_ID.match(texto)
    if m:
        id_req = f"{m.group(1).upper()}-{int(m.group(2)):02d}"
        texto = texto[m.end():]
    texto = re.sub(r"\s+", " ", texto).strip(" ,;-\"“”«»")
    return texto, id_req


def analizar_requisito(texto):
    """Analiza un requisito completo. Devuelve:
    {"id", "texto" (limpio), "observaciones"}"""
    limpio, id_req = extraer_metadatos(texto)
    obs = _analizar_enunciado(limpio)

    # Un requisito no funcional (RNF) suele necesitar un valor medible
    if (id_req and id_req.startswith("RNF") and not _tiene_valor_medible(limpio)
            and not _tiene_mecanismo(limpio)
            and not any("Sin valor medible" in o["tipo"] for o in obs)):
        obs.append(_obs(
            CAT_CALIDAD, "Característica 'Verificable' (Requisito no funcional sin valor medible)",
            "Es un requisito no funcional (RNF) y no incluye ningún número, cantidad o frecuencia "
            "que permita comprobarlo.",
            "Agregar un criterio medible: tiempo, porcentaje, frecuencia o cantidad. Si el requisito se "
            "verifica por un mecanismo concreto (por ejemplo, ingreso con usuario y contraseña), puede "
            "ser aceptable sin número.",
            "Mal: «El sistema deberá responder rápido» -> Mejor: «El sistema deberá responder en un "
            "máximo de 2 segundos el 95% de las consultas»."))

    if not id_req:
        obs.append(_obs(
            CAT_TRAZ, "Característica 'Trazable' (Sin identificador)",
            "El requisito no tiene un identificador único, por lo que no se lo puede "
            "referenciar ni rastrear en el resto del documento.",
            "Escribir el identificador al inicio, seguido de dos puntos y del enunciado. "
            "Usar RF para requisitos funcionales y RNF para no funcionales, con numeración "
            "correlativa y sin repetir (RF-01, RF-02…).",
            "Mal: «El sistema deberá validar las credenciales» -> "
            "Mejor: «RF-01: El sistema deberá validar las credenciales». "
            "Para uno no funcional: «RNF-01: El sistema deberá estar operativo el 99,9% del tiempo»."))

    obs.sort(key=lambda o: _ORDEN_CAT[o["categoria"]])
    return {"id": id_req, "texto": limpio, "observaciones": obs}


def aplicar_reglas_nlp(texto):
    """Compatibilidad: devuelve solo la lista de observaciones."""
    return analizar_requisito(texto)["observaciones"]


# Conjunto de requisitos del proyecto (consistencia entre requisitos)
UMBRAL_DUPLICADO = 0.85      # textos casi idénticos => duplicado
UMBRAL_CONTRADICCION = 0.75  # casi idénticos pero uno niega => posible contradicción


def _etiqueta(r, i):
    return r["id"] or f"#{i + 1}"


def filtrar_por_id(observaciones, identificador):
    """Observaciones del conjunto que involucran al requisito indicado."""
    return [o for o in observaciones if identificador in o.get("ids", [])]


def analizar_conjunto(requisitos):
    """Verifica consistencia entre los requisitos del proyecto.
    Recibe una lista de dicts con las claves: id, texto.
    Devuelve una observación por caso; cada una indica en 'ids' los requisitos involucrados."""
    sesion = requisitos
    obs = []
    n = len(sesion)
    if n < 2:
        return obs
    nlp = precargar_modelo()
    etq = [_etiqueta(r, i) for i, r in enumerate(sesion)]

    # 1. Identificadores repetidos
    por_id = {}
    for i, r in enumerate(sesion):
        if r["id"]:
            por_id.setdefault(r["id"], []).append(i)
    for k, v in por_id.items():
        if len(v) > 1:
            obs.append(_obs(
                CAT_CONJUNTO, "Característica 'Trazable' (Identificador repetido)",
                f"[b]{k}[/b] se usa en los requisitos n.º {', '.join(str(i + 1) for i in v)}.",
                "Cada requisito debe tener un identificador único. Renumerar los repetidos.",
                "Mal: RF-01 «…validar credenciales» y RF-01 «…enviar la factura» -> "
                "Mejor: RF-01 y RF-02.", ids=[k]))

    # 2. Duplicados y posibles contradicciones 
    norm = [_norm(r["texto"]) for r in sesion]
    neg = [bool(re.search(r"\b(no|nunca|jamas)\b", t)) for t in norm]
    for i in range(n):
        for j in range(i + 1, n):
            ratio = difflib.SequenceMatcher(None, norm[i], norm[j]).ratio()
            if ratio >= UMBRAL_DUPLICADO and neg[i] == neg[j]:
                obs.append(_obs(
                    CAT_CONJUNTO, "Característica 'Consistente' (Requisito duplicado o redundante)",
                    f"[b]{etq[i]}[/b] y [b]{etq[j]}[/b] expresan prácticamente lo mismo "
                    f"({ratio:.0%} de similitud).",
                    "Conservar uno solo y descartar el otro (pestaña 'Descartar'). Si es una reformulación "
                    "del mismo requisito, analizarlo con el mismo identificador para que quede una única versión.",
                    "Mal: RF-01 «…registrar el pedido» y RF-04 «…registrar un pedido» -> "
                    "Mejor: dejar solo RF-01.", ids=[etq[i], etq[j]]))
            elif ratio >= UMBRAL_CONTRADICCION and neg[i] != neg[j]:
                obs.append(_obs(
                    CAT_CONJUNTO, "Característica 'Consistente' (Posible contradicción)",
                    f"[b]{etq[i]}[/b] y [b]{etq[j]}[/b] son casi iguales pero uno de ellos está negado.",
                    "Revisar si se contradicen y dejar un único criterio.",
                    "Mal: «El sistema deberá permitir el acceso invitado» y «El sistema no deberá "
                    "permitir el acceso invitado».", ids=[etq[i], etq[j]]))

    # 3. Terminología alternada entre requisitos (por lemas)
    lemas = [_lemas_sin_credencial(doc) for doc in nlp.pipe([r["texto"] for r in sesion])]
    for grupo, descripcion in GRUPOS_SINONIMOS:
        usos = {term: [etq[i] for i in range(n) if term in lemas[i]] for term in sorted(grupo)}
        usos = {k: v for k, v in usos.items() if v}
        if len(usos) > 1:
            detalle = "; ".join(f"[b]{k}[/b] en {', '.join(v)}" for k, v in usos.items())
            involucrados = sorted({e for v in usos.values() for e in v})
            obs.append(_obs(
                CAT_CONJUNTO, "Característica 'Consistente' (Terminología alternada entre requisitos)",
                f"Se usan distintos términos para {descripcion}: {detalle}.",
                "Si se refieren a lo mismo, elegir un único término para todo el documento. "
                "Si son roles distintos, definirlos por separado.",
                "Mal: RF-01 «…el usuario…» y RF-02 «…el cliente…» -> Mejor: usar «usuario» en ambos.",
                ids=involucrados))

    obs.sort(key=lambda o: _ORDEN_CAT[o["categoria"]])
    return obs



# Prueba rápida:  python motor_nlp.py
if __name__ == "__main__":
    casos = [
        "El sistema deberá permitir al usuario iniciar sesión con correo y contraseña.",
        "El sistema debería ser rápido y fácil de usar.",
        "El sistema deberá registrar el pedido y enviar la factura al cliente.",
        "El sistema deberá establecer una conexión segura con el servidor.",
        "Se deberá notificar por correo y/o SMS cuando corresponda.",
        "El sistema no deberá ser capaz de guardar contraseñas en texto plano.",
        "Login de usuarios",
    ]
    for c in casos:
        print("\n>>", c)
        for o in aplicar_reglas_nlp(c):
            print(f"   [{o['categoria']}] {o['tipo']}")
