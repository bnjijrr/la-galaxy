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


def parse_jugadores(linea):
    items = []
    for parte in linea.split(","):
        parte = parte.strip()
        if not parte:
            continue
        m = re.match(r"^(?:x(\d+)\s+)?(.+)$", parte, re.IGNORECASE)
        cant = int(m.group(1)) if m and m.group(1) else 1
        nombre = (m.group(2) if m else parte).strip()
        es_ag = "(AG)" in nombre.upper()
        nombre = normalizar_jugador(re.sub(r"\(AG\)", "", nombre, flags=re.IGNORECASE))
        if nombre:
            items.append((nombre, cant, es_ag))
    return items


def actualizar_stats_y_noticia(msg):
    stats_path = os.path.join(DATA_DIR, "stats.json")
    news_path = os.path.join(DATA_DIR, "noticias.json")
    recuperar_transaccion()
    stats = load_json(stats_path, {})
    noticias = load_json(news_path, [])
    message_id = str(msg.id)
    if any(str(item.get("id", "")) == message_id for item in noticias):
        return False

    txt = msg.content
    marcador = re.search(r"(\d+)\s*-\s*(\d+)", txt)
    goles_m = re.search(r"G:\s*(.+)", txt)
    asis_m = re.search(r"A:\s*(.+)", txt)
    fig_m = re.search(r"FIGURA:\s*(.+)", txt)
    inc_m = re.search(r"INCIDENTE:\s*(.+)", txt, re.DOTALL)

    gf = int(marcador.group(1)) if marcador else 0
    gc = int(marcador.group(2)) if marcador else 0
    gano = gf > gc

    participantes = set()

    def ensure_player(p):
        p = normalizar_jugador(p)
        stats.setdefault(p, {"pj": 0, "pg": 0, "goles": 0, "asist": 0, "ag": 0, "mvp": 0})
        return stats[p]

    if goles_m:
        for nombre, cant, es_ag in parse_jugadores(goles_m.group(1).splitlines()[0]):
            p = ensure_player(nombre)
            if es_ag:
                p["ag"] += cant
            else:
                p["goles"] += cant
                participantes.add(nombre)

    if asis_m:
        for nombre, cant, _ in parse_jugadores(asis_m.group(1).splitlines()[0]):
            p = ensure_player(nombre)
            p["asist"] += cant
            participantes.add(nombre)

    if fig_m:
        mvp_raw = re.sub(r"^[^\w]+", "", fig_m.group(1).splitlines()[0]).strip()
        mvp_name = normalizar_jugador(mvp_raw)
        if mvp_name:
            ensure_player(mvp_name)["mvp"] += 1
            participantes.add(mvp_name)

    for nombre in participantes:
        stats[nombre]["pj"] = stats[nombre].get("pj", 0) + 1
        if gano:
            stats[nombre]["pg"] = stats[nombre].get("pg", 0) + 1

    tipo = (
        "ofi"
        if "ofi" in msg.channel.name.lower() or "oficial" in msg.channel.name.lower()
        else "amis"
    )
    noticias.insert(0, {
        "id": message_id,
        "tipo": tipo,
        "canal": msg.channel.name,
        "fecha": datetime.now(timezone.utc).isoformat(),
        "marcador": f"{gf} - {gc}" if marcador else "",
        "incidente": inc_m.group(1).strip() if inc_m else "",
        "texto": txt[:600],
        "imagen": None,
    })

    # Diario de transacción: si el proceso se cierra entre ambos JSON, se recuperan juntos.
    save_json(os.path.join(DATA_DIR, "sync_pending.json"), {
        "message_id": message_id, "stats": stats, "noticias": noticias
    })
    save_json(stats_path, stats)
    save_json(news_path, noticias)
    os.remove(os.path.join(DATA_DIR, "sync_pending.json"))
    return True


def _construir_motivo(jugador, d, rango):
    pj = int(d.get("pj", 0))
    pg = int(d.get("pg", 0))
    goles = int(d.get("goles", 0))
    asist = int(d.get("asist", 0))
    mvp = int(d.get("mvp", 0))
    ag = int(d.get("ag", 0))

    if pj == 0:
        razon = "Convocado para sumar minutos y rotar en el plantel."
    elif mvp >= 2 or (goles + asist) >= 5:
        razon = f"Referente del XI ({goles} G, {asist} A, {mvp} MVP en {pj} PJ)."
    elif asist >= goles and asist > 0:
        razon = f"Motor creativo y salida limpia ({asist} A, {goles} G en {pj} PJ)."
    elif goles > 0:
        razon = f"Peso en el marcador ({goles} G, {asist} A en {pj} PJ)."
    else:
        razon = f"Cumplimiento táctico ({pg} PG en {pj} PJ)."

    if ag > 0:
        razon += f" A corregir: {ag} AG."

    forma = max(65, min(99, 72 + pj * 4 + goles * 3 + asist * 2 + mvp * 5 - ag * 4))
    key_norm = normalizar_jugador(jugador)
    return {
        "rol": ROLES_BASE.get(key_norm, "Plantel · Rotación"),
        "razon": razon,
        "forma": forma,
        "dorsal": str(rango),
    }


def calcular_titular(n):
    stats = load_json(os.path.join(DATA_DIR, "stats.json"), {})
    ranking = []
    for jugador, d in stats.items():
        pts = (
            d.get("goles", 0) * 4
            + d.get("asist", 0) * 3
            + d.get("mvp", 0) * 5
            + d.get("pj", 0) * 1
            - d.get("ag", 0) * 3
        )
        ranking.append((pts, jugador, d))
    ranking.sort(reverse=True)
    titulares = [j for _, j, _ in ranking[:n]]

    tit_path = os.path.join(DATA_DIR, "titular.json")
    data = load_json(tit_path, {})
    data[f"x{n}"] = titulares

    motivos = data.get("motivos", {})
    for idx, (_, jugador, d) in enumerate(ranking, start=1):
        motivos[jugador] = _construir_motivo(jugador, d, idx)
    data["motivos"] = motivos

    save_json(tit_path, data)
    return titulares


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
            calcular_titular(5)
            calcular_titular(7)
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
