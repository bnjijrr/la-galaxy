import asyncio
import json
import os
import re
import subprocess
import unicodedata
from datetime import datetime, timezone

# Configuración portable: define LA_GALAXY_REPO con la carpeta raíz del sitio.
# Si no existe la variable, se conserva la ruta habitual de OneDrive como respaldo.
REPO_DIR = os.path.abspath(os.environ.get(
    "LA_GALAXY_REPO",
    os.path.join(os.path.expanduser("~"), "OneDrive", "Documentos", "GitHub", "la-galaxy")
))
DATA_DIR = os.path.join(REPO_DIR, "data")
IMG_DIR = os.path.join(REPO_DIR, "img")
RECS_DIR = os.path.join(REPO_DIR, "recs")
GITHUB_REPO = os.environ.get("LA_GALAXY_GITHUB_REPO", "bnjijrr/la-galaxy").strip()
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

NEWS_CANALES = {
    1584430051846266977,
    1584430051846266980,
    1584430052089794600,
    1584430052089794603,
}
REPORT_CANALES = {
    1584430052089794609,
    1584430052089794601,
}

SMALL_CAPS_MAP = str.maketrans({
    "\ua730": "f",
    "\u1d07": "e",
    "\u1d18": "p",
    "\u026a": "i",
})

ALIASES = {
    "bnjijrr": "bnji",
    "bnjirr": "bnji",
    "bnji": "bnji",
    "fepi": "fepi",
    "gotayy": "gotvyy",
    "gotay": "gotvyy",
    "gotvyy": "gotvyy",
}

ROLES_BASE = {
    "bnji": "Capitán / DT · MCO / LAT",
    "fepi": "GK / Polivalente",
    "17.5": "Capitán · EXT",
    "gotvyy": "LAT / EXT",
    "xzen": "EXT / LAT",
    "aryr": "DEF / LAT",
    "benja": "Subcapitán · GK",
    "nakamura": "EXT",
    "toni": "Subcapitán · DEF",
}

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
GIT_LOCK = asyncio.Lock()

def validar_repositorio():
    if not os.path.isdir(os.path.join(REPO_DIR, ".git")):
        raise RuntimeError(
            "No encuentro el repositorio de LA Galaxy. Configura LA_GALAXY_REPO "
            f"con la carpeta que contiene .git: {REPO_DIR}"
        )
    for carpeta in (DATA_DIR, IMG_DIR, RECS_DIR):
        os.makedirs(carpeta, exist_ok=True)


def buscar_git():
    import glob
    import shutil
    candidatos = glob.glob(os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "GitHubDesktop", "app-*",
        "resources", "app", "git", "cmd", "git.exe"
    ))
    return sorted(candidatos)[-1] if candidatos else (shutil.which("git") or "git")


GIT_EXE = buscar_git()


def normalizar_jugador(nombre: str) -> str:
    limpio = re.sub(r"\s+", " ", (nombre or "").strip())
    nf = unicodedata.normalize("NFKC", limpio).translate(SMALL_CAPS_MAP).lower()
    return ALIASES.get(nf, nf)


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def recuperar_transaccion():
    """Completa una actualización interrumpida antes de aceptar otro mensaje."""
    pendiente = os.path.join(DATA_DIR, "sync_pending.json")
    if not os.path.isfile(pendiente):
        return
    datos = load_json(pendiente, {})
    if not isinstance(datos, dict) or "stats" not in datos or "noticias" not in datos:
        raise RuntimeError("El archivo sync_pending.json está dañado; no se sobrescribieron datos.")
    save_json(os.path.join(DATA_DIR, "stats.json"), datos["stats"])
    save_json(os.path.join(DATA_DIR, "noticias.json"), datos["noticias"])
    os.remove(pendiente)


def run_git(*args, check=True, capture_output=False):
    kwargs = {"cwd": REPO_DIR, "check": check, "text": True}
    if capture_output:
        kwargs["capture_output"] = True
    if CREATE_NO_WINDOW:
        kwargs["creationflags"] = CREATE_NO_WINDOW
    return subprocess.run([GIT_EXE, *args], **kwargs)


def git_push_sync(mensaje):
    validar_repositorio()
    run_git("add", "data", "img")
    status = run_git("status", "--porcelain", "data", "img", capture_output=True)
    if not status.stdout.strip():
        return False

    run_git("commit", "-m", mensaje)
    if GITHUB_TOKEN:
        remote_url = f"https://x-access-token:{GITHUB_TOKEN}@github.com/{GITHUB_REPO}.git"
        run_git("push", remote_url, "HEAD:main")
    else:
        run_git("pull", "--rebase", "--autostash", "origin", "main")
        run_git("push", "origin", "main")
    return True


# ===== Estadísticas: se recalculan desde TODOS los informes guardados =====
CHICAS = str.maketrans({"ꜰ": "f", "ᴇ": "e", "ᴘ": "p", "ɪ": "i"})
OTROS_ALIAS = {"gvtayy": "gotvyy", "ary r": "aryr", "benja villa": "benja"}


def _es_nuestro(codigo):
    codigo = (codigo or "").strip().lower()
    return codigo in ("", "la") or "galaxy" in codigo


def _nombres(cadena):
    # "x3 xzen - gvtayy x1, mss" -> [("xzen", 3), ("gotvyy", 1), ("mss", 1)]
    cadena = re.split(r":(?!LA\b|LosAngelesGalaxy\b)[A-Za-z_]\w*:", cadena)[0]  # corta en el rival
    cadena = re.sub(r":[A-Za-z_]\w*:", " ", cadena)
    cadena = re.sub(r"\[?\s*\b\d{1,2}:\d{2}\b\s*\]?:?", ",", cadena)  # los minutos separan arqueros
    salida = []
    for parte in re.split(r",|\s-\s", cadena):
        if "(AG)" in parte.upper():
            continue  # autogol del rival
        veces = re.search(r"\bx\s?(\d+)\b", parte, re.IGNORECASE)
        nombre = re.sub(r"\bx\s?\d+\b", " ", parte, flags=re.IGNORECASE).strip(" :·.")
        if not nombre or len(nombre) > 20:
            continue
        nombre = normalizar_jugador(nombre.translate(CHICAS))
        nombre = OTROS_ALIAS.get(nombre, nombre)
        salida.append((nombre, int(veces.group(1)) if veces else 1))
    return salida


def leer_informe(texto):
    texto = texto.replace("**", "").translate(CHICAS)
    informe = {"gf": None, "gc": 0, "rival": "", "goles": [], "asist": [], "vallas": [],
               "mvp": [], "destacados": []}
    claves = {"g": "goles", "goles": "goles", "a": "asist", "asistencias": "asist", "v": "vallas"}
    for linea in texto.split("\n"):
        campo = re.match(r"^\s*(?::(\w+):)?\s*(G|Goles|A|Asistencias|V)\s*:\s*(.*)$", linea, re.I)
        if campo:
            if _es_nuestro(campo.group(1)):
                informe[claves[campo.group(2).lower()]] += _nombres(campo.group(3))
            continue
        extra = re.search(r"(MVP|FIGURA|DESTACADOS)\s*:\s*(.*)$", linea, re.I)
        if extra:
            clave = "destacados" if extra.group(1).upper() == "DESTACADOS" else "mvp"
            informe[clave] += _nombres(extra.group(2))
            continue
        marcador = re.match(r"^(.*?)(\d+)\s*-\s*(\d+)(.*)$", linea)
        if marcador and informe["gf"] is None:
            a, ga, gb, b = marcador.groups()
            if "galaxy" in b.lower() or re.search(r":la:|\[la\]", b, re.I):
                a, b, ga, gb = b, a, gb, ga
            informe["gf"], informe["gc"] = int(ga), int(gb)
            informe["rival"] = re.sub(r"[^a-z0-9]", "", b.lower())
    return informe


def recalcular_stats():
    noticias = load_json(os.path.join(DATA_DIR, "noticias.json"), [])
    stats, goles_equipo, vistos = {}, {}, set()
    for noticia in noticias:  # las más nuevas vienen primero
        if noticia.get("tipo") not in ("ofi", "amis"):
            continue
        inf = leer_informe(noticia.get("texto", ""))
        if inf["gf"] is None or not (inf["goles"] or inf["asist"] or inf["mvp"]):
            continue
        partido = (inf["gf"], inf["gc"], inf["rival"])
        if partido in vistos:  # el mismo informe subido dos veces
            continue
        vistos.add(partido)

        jugaron = set()
        for campo in ("goles", "asist", "vallas", "mvp", "destacados"):
            for nombre, veces in inf[campo]:
                jugaron.add(nombre)
                s = stats.setdefault(nombre, {"pj": 0, "pg": 0, "goles": 0, "asist": 0,
                                              "vallas": 0, "mvp": 0, "destacados": 0, "ag": 0})
                s[campo] += veces if campo in ("goles", "asist") else 1
        for nombre in jugaron:
            stats[nombre]["pj"] += 1
            stats[nombre]["pg"] += int(inf["gf"] > inf["gc"])
            goles_equipo[nombre] = goles_equipo.get(nombre, 0) + inf["gf"]

    cancha = leer_rendimiento()
    for nombre, r in cancha.items():  # los que solo aparecen en las recs también cuentan
        s = stats.setdefault(nombre, {"pj": 0, "pg": 0, "goles": 0, "asist": 0,
                                      "vallas": 0, "mvp": 0, "destacados": 0, "ag": 0})
        s["pj"] = max(s["pj"], r["recs"])
        s.update(r)

    for nombre, s in stats.items():
        total = goles_equipo.get(nombre, 0)
        s["participacion"] = min(100, round(100 * (s["goles"] + s["asist"]) / total)) if total else 0
        puntos = (s["goles"] * 3 + s["asist"] * 2 + s["mvp"] * 3
                  + s["destacados"] + s["vallas"])
        # influencia 100 = toca el balón lo normal del equipo; suma o resta hasta 1 punto
        extra = max(-1.0, min(1.0, (s.get("influencia", 100) - 100) / 50))
        s["nota"] = max(1.0, min(10.0, round(5 + 0.5 * puntos / s["pj"] + extra, 1)))
    save_json(os.path.join(DATA_DIR, "stats.json"), stats)
    calcular_titular(stats)
    return stats


def leer_rendimiento():
    """Resume data/rendimiento.json (lo escribe el bot al analizar las recs)."""
    data = load_json(os.path.join(DATA_DIR, "rendimiento.json"), {"partidos": {}})
    suma = {}
    for partido in data.get("partidos", {}).values():
        jugadores = partido.get("jugadores", {})
        cuadros = sum(j["cuadros"] for j in jugadores.values())
        toques = sum(j["toques"] for j in jugadores.values())
        if not cuadros or not toques:
            continue
        # el que en promedio juega más atrás fue el arquero
        arquero = min(jugadores, key=lambda n: jugadores[n]["xsum"] / jugadores[n]["cuadros"])
        for nombre, j in jugadores.items():
            s = suma.setdefault(nombre, {"recs": 0, "cuadros": 0, "peso": 0.0, "toques": 0,
                                         "pases": 0, "perdidas": 0, "recuperadas": 0, "arquero": 0})
            s["recs"] += 1
            s["arquero"] += int(nombre == arquero and len(jugadores) >= 3)
            s["cuadros"] += j["cuadros"]
            s["peso"] += j["toques"] / (toques / cuadros)
            for campo in ("toques", "pases", "perdidas", "recuperadas"):
                s[campo] += j[campo]
    for s in suma.values():
        s["influencia"] = round(100 * s.pop("peso") / s.pop("cuadros"))
        entregas = s["pases"] + s["perdidas"]
        s["precision"] = round(100 * s["pases"] / entregas) if entregas else 0
    return suma


def calcular_titular(stats):
    def peso(j):
        s = stats[j]
        return (s["nota"] * min(s["pj"], 5), s["goles"] + s["asist"])

    orden = sorted(stats, key=peso, reverse=True)
    def de_arquero(j):
        return stats[j]["vallas"] + stats[j].get("arquero", 0)

    arqueros = sorted((j for j in orden if de_arquero(j)),
                      key=lambda j: (de_arquero(j), peso(j)), reverse=True)
    arquero = arqueros[0] if arqueros else None
    campo = [j for j in orden if j != arquero]
    data = {f"x{n}": campo[:n - 1] + [arquero] if arquero else campo[:n] for n in (5, 7)}
    data["motivos"] = {
        j: {
            "rol": ROLES_BASE.get(j, "Plantel · Rotación"),
            "razon": (f"Nota {stats[j]['nota']} · participa en el {stats[j]['participacion']}% "
                      f"de los goles ({stats[j]['goles']} G, {stats[j]['asist']} A, "
                      f"{stats[j]['mvp']} MVP en {stats[j]['pj']} PJ)."
                      + (f" En las recs: influencia {stats[j]['influencia']}, "
                         f"{stats[j]['precision']}% de pases buenos." if "influencia" in stats[j] else "")),
            "forma": min(99, round(stats[j]["nota"] * 10)),
            "dorsal": str(i),
        }
        for i, j in enumerate(orden, start=1)
    }
    save_json(os.path.join(DATA_DIR, "titular.json"), data)


def actualizar_stats_y_noticia(msg):
    recuperar_transaccion()
    news_path = os.path.join(DATA_DIR, "noticias.json")
    noticias = load_json(news_path, [])
    message_id = str(msg.id)
    if any(str(item.get("id", "")) == message_id for item in noticias):
        return False
    txt = msg.content
    informe = leer_informe(txt)
    canal = msg.channel.name.lower()
    noticias.insert(0, {
        "id": message_id,
        "tipo": "ofi" if "ofi" in canal or "oficial" in canal else "amis",
        "canal": msg.channel.name,
        "fecha": datetime.now(timezone.utc).isoformat(),
        "marcador": f"{informe['gf']} - {informe['gc']}" if informe["gf"] is not None else "",
        "texto": txt[:2000],
        "imagen": None,
    })
    save_json(news_path, noticias)
    recalcular_stats()
    return True


# Solo se publica lo que venga de canales con estas palabras en el nombre
CANALES_WEB = ("anuncios", "horarios", "flyer")


def texto_web(texto):
    # Quita menciones, emojis propios de Discord y enlaces
    texto = re.sub(r"<a?:\w+:\d+>|<[@#][!&]?\d+>|@everyone|@here|https?://\S+", "", texto or "")
    return re.sub(r"[ \t]+", " ", texto).strip()


def es_noticia(canal, texto, tiene_imagen):
    if not any(p in canal.lower() for p in CANALES_WEB):
        return False
    if (texto or "").lstrip().startswith("!"):  # comandos del bot
        return False
    return tiene_imagen or len(texto_web(texto)) >= 15


async def procesar_mensaje_la_galaxy(message):
    if message.author.bot or message.content.lstrip().startswith("!"):
        return

    es_informe = message.channel.id in REPORT_CANALES
    hay_imagen = any(
        a.filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
        for a in message.attachments
    )
    publicar = es_noticia(message.channel.name, message.content, hay_imagen)
    if not es_informe and not publicar:
        return

    validar_repositorio()
    recuperar_transaccion()
    news_path = os.path.join(DATA_DIR, "noticias.json")
    noticias = load_json(news_path, [])
    message_id = str(message.id)
    if any(str(item.get("id", "")) == message_id for item in noticias):
        return

    imagen_rel = None
    for adj in message.attachments:
        fname = os.path.basename(adj.filename)
        ext = os.path.splitext(fname)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".webp") and (publicar or es_informe):
            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", fname)[:100]
            out_name = f"discord_{message_id}_{safe_name}"
            await adj.save(os.path.join(IMG_DIR, out_name))
            imagen_rel = f"img/{out_name}"
        elif ext == ".hbr2":
            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", fname)[:100]
            await adj.save(os.path.join(RECS_DIR, f"{message_id}_{safe_name}"))

    async with GIT_LOCK:
        # Revalidar dentro del candado para evitar dos eventos simultáneos.
        noticias = load_json(news_path, [])
        if any(str(item.get("id", "")) == message_id for item in noticias):
            return

        if es_informe:
            actualizado = actualizar_stats_y_noticia(message)
            if not actualizado:
                return
            if imagen_rel:
                noticias = load_json(news_path, [])
                if noticias and str(noticias[0].get("id", "")) == message_id:
                    noticias[0]["imagen"] = imagen_rel
                    save_json(news_path, noticias)
            await asyncio.to_thread(git_push_sync, f"Informe partido en #{message.channel.name}")
        elif publicar:
            noticias.insert(0, {
                "id": message_id,
                "tipo": "aviso",
                "canal": message.channel.name,
                "fecha": datetime.now(timezone.utc).isoformat(),
                "texto": texto_web(message.content),
                "imagen": imagen_rel,
            })
            save_json(news_path, noticias)
            await asyncio.to_thread(git_push_sync, f"Noticia/flyer desde #{message.channel.name}")


if __name__ == "__main__":  # doble clic: recalcula y sube
    recalcular_stats()
    git_push_sync("Recalcular estadisticas")
    print("Listo")
