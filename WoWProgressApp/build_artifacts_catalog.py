"""Generates artifacts_catalog.json from Blizzard DB2 (Wago.tools, esES) + Warcraft Wiki galleries
and caches all non-Mage-Tower artifact appearance images into %LOCALAPPDATA%\\WoWProgressApp\\cache\\artifacts\\.
"""

from __future__ import annotations

import concurrent.futures
import csv
import io
import json
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request
from typing import Any

APP_DIR = Path(__file__).resolve().parent
CATALOG_PATH = APP_DIR / "artifacts_catalog.json"
CACHE_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WoWProgressApp" / "cache" / "artifacts"

# Explicit ItemID mapping for the 36 original Legion Artifacts (DB2 Artifact.ID -> primary ItemID)
ARTIFACT_PRIMARY_ITEMS: dict[int, int] = {
    2: 120978,   # Paladín Reprensión - Crematoria
    3: 127829,   # Cazador de demonios Devastación - Hojas Gemelas del Impostor
    4: 127857,   # Mago Arcano - Aluneth
    11: 128289,  # Guerrero Protección - Escama del Guardián de la Tierra
    12: 128292,  # DK Escarcha - Hojas del Príncipe Caído
    13: 128306,  # Druida Restauración - G'Hanir
    15: 128402,  # DK Sangre - Fauce del Maldito
    16: 128403,  # DK Profano - Apocalipsis
    17: 128476,  # Pícaro Sutileza - Colmillos del Devorador
    45: 128825,  # Sacerdote Sagrado - T'uure
    34: 128808,  # Cazador Supervivencia - Garra Feroz
    35: 128908,  # Guerrero Furia - Espadas de Guerra de los Valarjar
    36: 128910,  # Guerrero Armas - Strom'kar
    37: 128943,  # Brujo Demonología - Cráneo del Man'ari
    38: 128941,  # Brujo Destrucción - Cetro de Sargeras
    39: 128942,  # Brujo Aflicción - Ulthalesh
    40: 128935,  # Chamán Elemental - Puño de Ra Den
    41: 128819,  # Chamán Mejora - Martillo Maldito
    42: 128911,  # Chamán Restauración - Sharas'dal
    43: 128869,  # Pícaro Asesinato - Matarreyes
    44: 128872,  # Pícaro Forajido - Hojas Pérfidas
    46: 128868,  # Sacerdote Disciplina - Cólera de la Luz
    47: 128827,  # Sacerdote Sombra - Xal'atath
    48: 128823,  # Paladín Sagrado - Mano de Plata
    49: 128866,  # Paladín Protección - Veraguardia
    50: 128940,  # Monje Viajero del viento - Puños de los Cielos
    51: 128937,  # Monje Tejedor de niebla - Sheilun
    52: 128938,  # Monje Maestro cervecero - Fu Zan
    53: 128862,  # Mago Escarcha - Ébano Glacial
    54: 128820,  # Mago Fuego - Felo'melorn
    55: 128826,  # Cazador Puntería - Thas'dorah
    56: 128861,  # Cazador Bestias - Furia Titánica
    57: 128821,  # Druida Guardián - Garras de Ursoc
    58: 128859,  # Druida Feral - Colmillos de Crinceniza
    59: 128858,  # Druida Equilibrio - Guadaña de Elune
    60: 128832,  # Cazador de demonios Venganza - Hojas de Guerra Aldrachi
}

# Spanish Hidden Appearance Base (Tint 1) unlock guides per Artifact.ID
HIDDEN_BASE_GUIDES_ES: dict[int, str] = {
    2: "Reprensión: Desbloquea 'Corazón de corrupción' completando la cadena secreta del libro de Alterac/Naxxramas y pescando la filacteria de Nefarian.",
    3: "Devastación: Objeto 'Apariencia del Caminamuerte' — cae de Ocaso (murciélago raro) planeando desde lo alto del Nido en Suramar (requiere Conocimiento/cadena DH).",
    4: "Arcano: 'El bastón del lanomántico' — tras activar la misión diaria de polimorfar criaturas, habla con Cote 'Pastor' Metcalf en Tormenheim / Dalaran.",
    11: "Protección (Guerrero): 'Placa ardiente del Rompemundos' — aparece en un cofre dentro de la Cámara de Neltharion (Monte Alto) con posibilidad diaria al entrar.",
    12: "Escarcha (DK): 'Runas del oscurecimiento' — botín del jefe de mundo Los Robaalmas en Tormenheim.",
    13: "Restauración (Druida): 'Bellota del Eterno' — botín aleatorio de los cultivos de Perpetuo (avance de la Sede de Clase Druida).",
    15: "Sangre (DK): 'Ánima retorcida de almas' — botín aleatorio del cofre final de la gesta Entrenamiento de los Marchitos en Suramar.",
    16: "Profano (DK): 'El garfio del segador de huesos' — invoca a un no-muerto especial al usar Ejército de los Muertos/Apocalipsis y abre el portal a Ciudadela de la Corona de Hielo.",
    17: "Sutileza (Pícaro): 'Tomo de venenos de otro mundo' — entrega billetes al NPC de la Sede para entrar a las Cámaras del Rey del Trueno y despoja los cofres finales.",
    45: "Sagrado (Sacerdote): 'Bastón del Nacimiento de la Luz' — combina la Cresta (Exaltado con Valarjar) y el Cetro (botín de Hyrja en Cámaras del Valor).",
    34: "Supervivencia (Cazador): 'Último aliento del bosque' — botín directo de Ursoc en la banda Pesadilla Esmeralda.",
    35: "Furia (Guerrero): 'Los matadragones' — combina 3 piezas (Exaltado con Valarjar + calaveras de Nidhogg y Shar'thos, jefes de mundo).",
    36: "Armas (Guerrero): 'El rompehijas de arcanita' — misión diaria con probabilidad aleatoria ofrecida por el Maestro Herrero Helgar en la Sede.",
    37: "Demonología (Brujo): 'Rostro del primer despertador' — mata eredar en las Islas Abruptas hasta conseguir 6 cabezas; la 6.ª suelta el objeto.",
    38: "Destrucción (Brujo): 'La joya ardiente de Sargeras' — botín del demonio invocado con el avance de Sede 'Ritual de fatalidad'.",
    39: "Aflicción (Brujo): 'Esencia del verdugo' — completa el encargo secreto de Sataiel en el Paso de la Muerte tras recoger 13 cráneos de misiones de mundo élite.",
    40: "Elemental (Chamán): 'Códice perdido de los Amani' — botín de los raros de los Bajos Fondos de Dalaran.",
    41: "Mejora (Chamán): 'La maza de guerra de Shirvallah' — botín de jefes de mundo acuáticos (Despojo en Monte Alto, Levantus en Azsuna o Helya en Prueba del Valor).",
    42: "Restauración (Chamán): 'Espiral de la reina ahogada' — botín de jefes y enemigos en Ojo de Azshara.",
    43: "Asesinato (Pícaro): 'El código de hueso roto' — botín de los monstruos raros en los Bajos Fondos de Dalaran.",
    44: "Forajido (Pícaro): 'Emanación de los vientos' — consigue ambas mitades de las Ataduras en Guarida de Neltharion y Cámara de las Celadoras y habla con Thunderaan.",
    46: "Disciplina (Sacerdote): 'Escritos del fin' — reúne 12 tomos ocultos repartidos por Azeroth y las Islas Abruptas (mazmorras, zonas y Sede).",
    47: "Sombra (Sacerdote): 'Garra de N'Zoth' — botín de Il'gynoth en la banda Pesadilla Esmeralda.",
    48: "Sagrado (Paladín): 'Edictos perdidos del vigía' — botín de demonios eredar en Faronaar (Azsuna).",
    49: "Protección (Paladín): 'Chispa del exarca caído' — botín aleatorio del cofre final de la gesta Entrenamiento de los Marchitos en Suramar.",
    50: "Viajero del viento (Monje): 'El puño de la tormenta' — botín aleatorio del cofre final de la gesta Entrenamiento de los Marchitos en Suramar.",
    51: "Tejedor de niebla (Monje): 'Aliento del dragón inmortal' — botín de los Dragones de la Pesadilla en la banda Pesadilla Esmeralda.",
    52: "Maestro cervecero (Monje): 'Leyenda del Rey Mono' — probabilidad diaria al abrir el barril de cerveza con el avance de Sede de Clase.",
    53: "Escarcha (Mago): 'Cristal de fuego eterno' — probabilidad diaria al cruzar el portal de la Sede que lleva a Cresta Pirofrío.",
    54: "Fuego (Mago): 'El diseño de las estrellas' — botín de Nocheterna y Fal'dorei en Suramar y Arcavia.",
    55: "Puntería (Cazador): 'Notas de Syriel Ocaso de Luna' — se compra a Veridis Fallon en Azsuna al alcanzar Venerado con la Corte de Farondis.",
    56: "Bestias (Cazador): 'Diseños del gran arquitecto' — se compra directamente al vendedor Hobart Arreos de Pólvora (Ingeniería) en Dalaran.",
    57: "Guardián (Druida): 'Marca del guardián de la arboleda' — botín directo de Ursoc en la banda Pesadilla Esmeralda.",
    58: "Feral (Druida): 'Pluma del espíritu lunar' — escucha los chillidos diarios en el Sueño Esmeralda y activa las 3 piedras lunares en Kalimdor y Reinos del Este.",
    59: "Equilibrio (Druida): 'La floración del sol' — combina la Semilla de fuego solar (Exaltado con Tejesueños) + Savia pura de Shaladrassil (Corazón Pesadilla).",
    60: "Venganza (Cazador de demonios): 'Baluarte del celador férreo' — botín del jefe invocado con el avance de Sede 'Vacío Abisal'.",
}

CLASS_NAMES_ES: dict[str, str] = {
    "DEATHKNIGHT": "Caballero de la Muerte",
    "DEMONHUNTER": "Cazador de demonios",
    "DRUID": "Druida",
    "HUNTER": "Cazador",
    "MAGE": "Mago",
    "MONK": "Monje",
    "PALADIN": "Paladín",
    "PRIEST": "Sacerdote",
    "ROGUE": "Pícaro",
    "SHAMAN": "Chamán",
    "WARLOCK": "Brujo",
    "WARRIOR": "Guerrero",
}

WIKI_MATCH_OVERRIDES: dict[int, str] = {
    2: "Ashbringer (artifact)",
    13: "G'Hanir, the Mother Tree",
    45: "T'uure, Beacon of the Naaru",
    41: "Doomhammer (artifact)",
    48: "The Silver Hand (artifact)",
    59: "Scythe of Elune (artifact)",
}

CATEGORY_META: dict[str, dict[str, str]] = {
    "classic": {
        "label": "Clásico (Base)",
        "scope": "class",
        "scopeLabel": "Clase / Espec. (se consigue en la Sede; transfiguración de cuenta para esa clase)",
    },
    "upgraded": {
        "label": "Mejorado (Campaña de Sede)",
        "scope": "mixed",
        "scopeLabel": "Clase (tintes 1-3 por campaña de Sede) · Cuenta (tinte 4 Arqueología 'Abrir aquí')",
    },
    "valorous": {
        "label": "Valeroso (Equilibrio de Poder)",
        "scope": "account",
        "scopeLabel": "100% De Cuenta (desbloquearlo en 1 personaje sirve para las 12 clases)",
    },
    "wartorn": {
        "label": "Belicoso (JcJ / Nivel de Honor)",
        "scope": "account",
        "scopeLabel": "100% De Cuenta (el Nivel de Honor se comparte entre todos tus personajes)",
    },
    "hidden": {
        "label": "Oculto",
        "scope": "mixed",
        "scopeLabel": "Clase (tinte 1 base oculta) · Cuenta (tintes 2-4 una vez tengas la base)",
    },
}

DISPLAY_INDEX_TO_CAT = {
    "1": "classic",
    "2": "upgraded",
    "3": "valorous",
    "4": "wartorn",
    "6": "hidden",
}


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "WoWProgressApp/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "ignore")


def clean_cond_text(txt: str, cls_name: str, cat: str, tint_idx: int, art_id: int) -> str:
    if cat == "hidden" and tint_idx == 1:
        return HIDDEN_BASE_GUIDES_ES.get(art_id, "Aspecto oculto específico de esta especialización.")
    if not txt:
        if cat == "classic" and tint_idx == 1:
            return "Completa la misión inicial de obtención de este artefacto en Legion."
        return ""
    cleaned = txt.replace("$B$B", " + ").replace("$B", " ").replace("$c", cls_name).strip()
    return cleaned


def parse_wiki_galleries(wiki_page: str) -> dict[str, list[dict[str, str]]]:
    qpage = urllib.parse.quote(wiki_page.replace(" ", "_"))
    data = json.loads(
        fetch_text(f"https://warcraft.wiki.gg/api.php?action=parse&page={qpage}&prop=text&format=json")
    )["parse"]
    html = data["text"]["*"]
    sections = re.findall(
        r'<h3>(?:<span[^>]*></span>)?<span class="mw-headline" id="([^"]+)"[^>]*>(.*?)</span></h3>(.*?)(?=<h3>|<h2|$)',
        html,
        flags=re.S,
    )
    out: dict[str, list[dict[str, str]]] = {}
    for sec_id, _sec_head, sec_body in sections:
        cat_raw = sec_id.split(":")[0].lower()
        cat = "wartorn" if cat_raw == "war-torn" else cat_raw
        if cat not in CATEGORY_META:
            continue
        imgs: list[dict[str, str]] = []
        for li in re.findall(r'<li class="gallerybox".*?</li>', sec_body, flags=re.S):
            thumb_m = re.search(r'<div class="thumb".*?(?=<div class="gallerytext">|$)', li, flags=re.S)
            thumb_html = thumb_m.group(0) if thumb_m else li
            ss = re.search(r'srcset="([^"]+)"', thumb_html)
            sr = re.search(r'<img[^>]+src="([^"]+)"', thumb_html)
            img_url = ""
            if sr:
                img_url = sr.group(1)
            if ss:
                parts = [p.strip().split(" ")[0] for p in ss.group(1).split(",")]
                if parts:
                    img_url = parts[-1]
            if "/thumb/" in img_url:
                img_url = re.sub(r"/images/thumb/([^/]+)/[^?]+", r"/images/\1", img_url)
            if img_url.startswith("/"):
                img_url = "https://warcraft.wiki.gg" + img_url
            txt_m = re.search(r'<div class="gallerytext">(.*?)</div>', li, flags=re.S)
            desc = re.sub(r"<[^>]+>", "", txt_m.group(1)).strip() if txt_m else ""
            imgs.append({"url": img_url, "enDesc": desc})
        out[cat] = imgs
    return out


def build_catalog() -> dict[str, Any]:
    print("Descargando tablas DB2 desde wago.tools (esES)...")
    specs = {r["ID"]: r for r in csv.DictReader(io.StringIO(fetch_text("https://wago.tools/db2/ChrSpecialization/csv?locale=esES")))}
    classes = {r["ID"]: r for r in csv.DictReader(io.StringIO(fetch_text("https://wago.tools/db2/ChrClasses/csv?locale=esES")))}
    arts_es = list(csv.DictReader(io.StringIO(fetch_text("https://wago.tools/db2/Artifact/csv?locale=esES"))))
    arts_en = {r["ID"]: r["Name_lang"] for r in csv.DictReader(io.StringIO(fetch_text("https://wago.tools/db2/Artifact/csv?locale=enUS")))}
    sets = list(csv.DictReader(io.StringIO(fetch_text("https://wago.tools/db2/ArtifactAppearanceSet/csv?locale=esES"))))
    apps = list(csv.DictReader(io.StringIO(fetch_text("https://wago.tools/db2/ArtifactAppearance/csv?locale=esES"))))
    conds = {r["ID"]: r for r in csv.DictReader(io.StringIO(fetch_text("https://wago.tools/db2/PlayerCondition/csv?locale=esES")))}
    ima = list(csv.DictReader(io.StringIO(fetch_text("https://wago.tools/db2/ItemModifiedAppearance/csv"))))

    # Map ItemID -> {modifierID -> sourceID}
    mods_by_item: dict[str, dict[str, int]] = {}
    for row in ima:
        mods_by_item.setdefault(row["ItemID"], {})[row["ItemAppearanceModifierID"]] = int(row["ID"])

    # Also build Wiki page links from main Artifact page
    wt = json.loads(
        fetch_text("https://warcraft.wiki.gg/api.php?action=parse&page=Artifact&prop=wikitext&format=json")
    )["parse"]["wikitext"]["*"]
    m_start = wt.find("List of ''Legion'' artifact weapons")
    m_end = wt.find("|}", m_start)
    wiki_by_title: dict[str, str] = {}
    for row in wt[m_start:m_end].split("|-"):
        if "{{SpecIcon|" not in row:
            continue
        cols = re.split(r"\|\||\n\|", row)
        sp_idx = next((i for i, c in enumerate(cols) if "{{SpecIcon|" in c), -1)
        if sp_idx >= 0 and sp_idx + 1 < len(cols):
            wlink = re.search(r"\[\[([^|\]]+)", cols[sp_idx + 1])
            if wlink:
                page_title = wlink.group(1).strip()
                wiki_by_title[page_title.lower()] = page_title

    sets_by_art: dict[str, list[dict[str, str]]] = {}
    for s in sets:
        sets_by_art.setdefault(s["ArtifactID"], []).append(s)

    apps_by_set: dict[str, list[dict[str, str]]] = {}
    for a in apps:
        apps_by_set.setdefault(a["ArtifactAppearanceSetID"], []).append(a)

    # Match each of the 36 Legion artifacts to its Warcraft Wiki page
    art_entries: list[tuple[dict[str, str], dict[str, str], str, str]] = []
    for a in arts_es:
        art_id = int(a["ID"])
        if art_id not in ARTIFACT_PRIMARY_ITEMS:
            continue
        sp = specs[a["ChrSpecializationID"]]
        cl = classes[sp["ClassID"]]
        cls_file = cl["Filename"]
        en_name = arts_en.get(a["ID"], a["Name_lang"])
        wiki_page = WIKI_MATCH_OVERRIDES.get(art_id, "")
        if not wiki_page:
            # match against wiki_by_title
            if en_name.lower() in wiki_by_title:
                wiki_page = wiki_by_title[en_name.lower()]
            else:
                base = en_name.split(",")[0].strip().lower()
                for k, v in wiki_by_title.items():
                    if base in k or k.replace("the ", "") == base.replace("the ", ""):
                        wiki_page = v
                        break
        art_entries.append((a, sp, cls_file, wiki_page))

    print(f"Consultando {len(art_entries)} páginas en warcraft.wiki.gg...")
    wiki_map: dict[int, dict[str, list[dict[str, str]]]] = {}

    def worker(item: tuple[dict[str, str], dict[str, str], str, str]) -> tuple[int, dict[str, list[dict[str, str]]]]:
        a, _sp, _cf, wpage = item
        return int(a["ID"]), parse_wiki_galleries(wpage)

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for aid, galleries in ex.map(worker, art_entries):
            wiki_map[aid] = galleries

    artifacts_out: list[dict[str, Any]] = []
    download_jobs: list[tuple[str, str]] = []

    for a, sp, cls_file, wiki_page in sorted(art_entries, key=lambda x: (x[2], int(x[1]["OrderIndex"]))):
        art_id = int(a["ID"])
        cls_name = CLASS_NAMES_ES.get(cls_file, cls_file)
        primary_item = str(ARTIFACT_PRIMARY_ITEMS[art_id])
        item_mods = mods_by_item.get(primary_item, {})
        galleries = wiki_map.get(art_id, {})

        sets_out: list[dict[str, Any]] = []
        slist = sorted(sets_by_art.get(a["ID"], []), key=lambda z: int(z["DisplayIndex"]))
        for s in slist:
            didx = s["DisplayIndex"]
            cat = DISPLAY_INDEX_TO_CAT.get(didx)
            if not cat:
                continue  # Omitted Mage Tower (DisplayIndex == 5)
            cat_meta = CATEGORY_META[cat]
            wiki_imgs = galleries.get(cat, [])
            db_tints = sorted(
                apps_by_set.get(s["ID"], []),
                key=lambda z: int(z["DisplayIndex"]),
            )[:4]

            # Normalize tint ordering against canonical Wiki order for sets with swapped DB2 DisplayIndex (e.g. Ulthalesh #39)
            if cat == "wartorn" and len(db_tints) == 4:
                def _honor_key(row: dict[str, str]) -> int:
                    desc = conds.get(row.get("UnlockPlayerConditionID", ""), {}).get("Failure_description_lang", "")
                    m_h = re.search(r"nivel\s+(\d+)\s+de\s+honor", desc.lower())
                    return int(m_h.group(1)) if m_h else 999
                db_tints.sort(key=_honor_key)
            elif cat == "hidden" and len(db_tints) == 4:
                def _hidden_key(row: dict[str, str]) -> tuple[int, int]:
                    desc = conds.get(row.get("UnlockPlayerConditionID", ""), {}).get("Failure_description_lang", "").lower()
                    if "30 mazmorras" in desc:
                        return (1, 0)
                    if "200 misiones" in desc:
                        return (2, 0)
                    if "1000 jugadores" in desc:
                        return (3, 0)
                    return (0, int(row["DisplayIndex"]))
                db_tints.sort(key=_hidden_key)

            tints_out: list[dict[str, Any]] = []
            # Druid Feral & Guardian Classic galleries have 4 racial default images (0..3) + tints 2..4 at indices 4..6
            if cat == "classic" and len(wiki_imgs) == 7 and len(db_tints) == 4:
                racial_labels = [
                    "Elfo de la noche",
                    "Tauren / Monte Alto",
                    "Huargen / Kul Tiras",
                    "Trol / Zandalari",
                ]
                classic_fallbacks = {
                    1: "Completa la misión inicial de obtención de este artefacto en Legion.",
                    2: "Recupera uno de los Pilares de la Creación.",
                    3: "Recupera el Corazón de la Luz y llévalo a un lugar seguro, en la sede de tu clase.",
                    4: "Completa tu primera gran campaña con la sede de tu clase.",
                }
                mapped_pairs = [
                    (db_tints[0], wiki_imgs[0], 1, racial_labels[0]),
                    (db_tints[0], wiki_imgs[1], 1, racial_labels[1]),
                    (db_tints[0], wiki_imgs[2], 1, racial_labels[2]),
                    (db_tints[0], wiki_imgs[3], 1, racial_labels[3]),
                    (db_tints[1], wiki_imgs[4], 2, ""),
                    (db_tints[2], wiki_imgs[5], 3, ""),
                    (db_tints[3], wiki_imgs[6], 4, ""),
                ]
                for idx_img, (db_t, w_img, real_tint_idx, race_note) in enumerate(mapped_pairs):
                    img_url = w_img.get("url", "")
                    ext = ".png" if ".png" in img_url.lower() else ".jpg"
                    img_file = f"art_{art_id}_{cat}_{idx_img + 1}{ext}" if img_url else ""
                    if img_url and img_file:
                        download_jobs.append((img_url, img_file))
                    mod_id = db_t.get("ItemAppearanceModifierID", "")
                    src_id = item_mods.get(mod_id)
                    cond = conds.get(db_t.get("UnlockPlayerConditionID", ""), {})
                    cond_es = clean_cond_text(cond.get("Failure_description_lang", ""), cls_name, cat, real_tint_idx, art_id)
                    if not cond_es:
                        cond_es = classic_fallbacks.get(real_tint_idx, "")
                    if race_note:
                        cond_es = f"{cond_es} ({race_note})"
                    swatch_raw = int(db_t.get("UiSwatchColor") or 0)
                    swatch_hex = f"#{swatch_raw & 0xFFFFFF:06x}" if swatch_raw else "#d2a8ff"
                    tints_out.append(
                        {
                            "tintIndex": real_tint_idx,
                            "sourceID": src_id,
                            "swatchColor": swatch_hex,
                            "imageFile": img_file,
                            "imageUrl": img_url,
                            "unlockText": cond_es,
                            "note": race_note,
                            "isExtraVariant": idx_img in (1, 2, 3),
                        }
                    )
            else:
                count_tints = max(len(db_tints), len(wiki_imgs))
                for idx_t in range(count_tints):
                    db_t = db_tints[idx_t] if idx_t < len(db_tints) else (db_tints[idx_t % 4] if db_tints else {})
                    w_img = wiki_imgs[idx_t] if idx_t < len(wiki_imgs) else {}
                    img_url = w_img.get("url", "")
                    ext = ".png" if ".png" in img_url.lower() else ".jpg"
                    img_file = f"art_{art_id}_{cat}_{idx_t + 1}{ext}" if img_url else ""
                    if img_url and img_file:
                        download_jobs.append((img_url, img_file))

                    mod_id = db_t.get("ItemAppearanceModifierID", "")
                    src_id = item_mods.get(mod_id)
                    cond = conds.get(db_t.get("UnlockPlayerConditionID", ""), {})
                    cond_es = clean_cond_text(cond.get("Failure_description_lang", ""), cls_name, cat, idx_t + 1, art_id)
                    if not cond_es and w_img.get("enDesc"):
                        cond_es = w_img["enDesc"]

                    swatch_raw = int(db_t.get("UiSwatchColor") or 0)
                    swatch_hex = f"#{swatch_raw & 0xFFFFFF:06x}" if swatch_raw else "#d2a8ff"

                    tints_out.append(
                        {
                            "tintIndex": idx_t + 1,
                            "sourceID": src_id,
                            "swatchColor": swatch_hex,
                            "imageFile": img_file,
                            "imageUrl": img_url,
                            "unlockText": cond_es,
                            "note": w_img.get("enDesc", "") if idx_t >= 4 else "",
                        }
                    )

            sets_out.append(
                {
                    "category": cat,
                    "categoryLabel": cat_meta["label"],
                    "scope": cat_meta["scope"],
                    "scopeLabel": cat_meta["scopeLabel"],
                    "setID": int(s["ID"]),
                    "name": s["Name_lang"],
                    "tints": tints_out,
                }
            )

        artifacts_out.append(
            {
                "id": art_id,
                "classFile": cls_file,
                "className": cls_name,
                "specID": int(sp["ID"]),
                "specName": sp["Name_lang"],
                "name": a["Name_lang"],
                "itemID": int(primary_item),
                "wikiPage": wiki_page,
                "sets": sets_out,
            }
        )

    catalog = {
        "version": 1,
        "notes": "36 Legion Artifacts x 5 categories (Mage Tower omitted) with Blizzard DB2 esES metadata + Warcraft Wiki images.",
        "artifacts": artifacts_out,
    }
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Catálogo guardado en {CATALOG_PATH} ({len(artifacts_out)} artefactos, {len(download_jobs)} imágenes).")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ok_dl = 0
    err_dl = 0

    def dl_worker(job: tuple[str, str]) -> bool:
        url, fname = job
        dest = CACHE_DIR / fname
        if dest.is_file() and dest.stat().st_size > 1000:
            return True
        req = urllib.request.Request(url, headers={"User-Agent": "WoWProgressApp/1.0"})
        with urllib.request.urlopen(req, timeout=25) as r:
            data = r.read()
        if data:
            dest.write_bytes(data)
            return True
        return False

    print(f"Descargando/verificando imágenes en {CACHE_DIR}...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(dl_worker, job) for job in download_jobs]
        for fut in concurrent.futures.as_completed(futs):
            try:
                if fut.result():
                    ok_dl += 1
                else:
                    err_dl += 1
            except Exception as exc:
                err_dl += 1
                print("  IMG ERR:", exc)

    print(f"Caché de imágenes lista: {ok_dl} OK, {err_dl} errores.")
    return catalog


if __name__ == "__main__":
    build_catalog()
