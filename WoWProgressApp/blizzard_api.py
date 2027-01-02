"""Blizzard Battle.net Character Media API client with auto-cropping, Raider.IO fallback, and disk cache."""

from __future__ import annotations

import base64
from datetime import datetime
import hashlib
import io
import json
import os
import re
import threading
import time
import unicodedata
import urllib.parse
from dataclasses import dataclass
from typing import Any, Optional

import requests
from PIL import Image

APP_DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "WoWProgressApp")
CONFIG_PATH = os.path.join(APP_DATA_DIR, "config.json")
CACHE_DIR = os.path.join(APP_DATA_DIR, "cache")
ARMORY_CACHE_DIR = os.path.join(CACHE_DIR, "armory")
ITEM_ICON_CACHE_DIR = os.path.join(CACHE_DIR, "item_icons")

DEFAULT_CONFIG = {
    "region": "eu",
    "blizzard_client_id": "",
    "blizzard_client_secret": "",
    "saved_vars_path": "",
}


def ensure_app_dirs() -> None:
    os.makedirs(APP_DATA_DIR, exist_ok=True)
    os.makedirs(CACHE_DIR, exist_ok=True)
    os.makedirs(ARMORY_CACHE_DIR, exist_ok=True)
    os.makedirs(ITEM_ICON_CACHE_DIR, exist_ok=True)


def _locale_for_region(region: str) -> str:
    return {"eu": "es_ES", "us": "en_US", "kr": "ko_KR", "tw": "zh_TW"}.get(region.lower(), "es_ES")


def load_config() -> dict[str, str]:
    ensure_app_dirs()
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                for key in DEFAULT_CONFIG:
                    if key in loaded and isinstance(loaded[key], str):
                        cfg[key] = loaded[key]
        except Exception:
            pass
    return cfg


def save_config(cfg: dict[str, str]) -> None:
    ensure_app_dirs()
    sanitized = {k: str(cfg.get(k, DEFAULT_CONFIG[k])).strip() for k in DEFAULT_CONFIG}
    with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
        json.dump(sanitized, fh, indent=2, ensure_ascii=False)


VALID_REGIONS = {"eu", "us", "kr", "tw"}


def _atomic_write(dest_path: str, data: bytes) -> None:
    tmp_path = f"{dest_path}.tmp.{threading.get_ident()}"
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(data)
        for attempt in range(4):
            try:
                os.replace(tmp_path, dest_path)
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.03 * (attempt + 1))
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def slugify_realm(realm: str) -> str:
    """Convert a WoW realm display name (e.g. 'Dun Modr', \"C'Thun\") to Blizzard API slug."""
    pre = realm.strip().replace("’", "").replace("'", "").replace("ß", "ss").replace("ẞ", "ss")
    norm = unicodedata.normalize("NFKD", pre).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    if not slug and any(ch.isalnum() for ch in realm):
        return urllib.parse.quote(re.sub(r"\s+", "-", realm.strip().lower()))
    return slug


def normalize_char_name(name: str) -> str:
    return name.strip().lower()


def _is_valid_image_bytes(raw_bytes: bytes) -> bool:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()
        return True
    except Exception:
        return False


def _crop_transparent_render(raw_bytes: bytes, dest_path: str, padding: int = 16) -> bool:
    """Crop empty transparent border from Blizzard main-raw PNGs so the character fills the frame."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as src:
            has_alpha = src.mode in ("RGBA", "LA") or (src.mode == "P" and "transparency" in src.info)
            if not has_alpha:
                buf = io.BytesIO()
                fmt = src.format if src.format in ("JPEG", "PNG", "WEBP") else "PNG"
                src.save(buf, format=fmt, optimize=True)
                _atomic_write(dest_path, buf.getvalue())
                return True

            img = src.convert("RGBA")
            alpha = img.getchannel("A")
            mask = alpha.point(lambda a: 255 if a > 12 else 0)
            bbox = mask.getbbox()
            if bbox:
                left = max(0, bbox[0] - padding)
                top = max(0, bbox[1] - padding)
                right = min(img.width, bbox[2] + padding)
                bottom = min(img.height, bbox[3] + padding)
                img = img.crop((left, top, right, bottom))
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            _atomic_write(dest_path, buf.getvalue())
            return True
    except Exception:
        return False


def ensure_render_cropped(file_path: str) -> None:
    """Ensure previously cached uncropped render files are cropped in-place once."""
    if not os.path.exists(file_path):
        return
    try:
        with Image.open(file_path) as img:
            if img.width < 1200 or img.height < 900 or img.mode not in ("RGBA", "LA", "P"):
                return
            rgba = img.convert("RGBA")
            alpha = rgba.getchannel("A")
            mask = alpha.point(lambda a: 255 if a > 12 else 0)
            bbox = mask.getbbox()
            if bbox:
                bw = bbox[2] - bbox[0]
                bh = bbox[3] - bbox[1]
                if bw < img.width * 0.75 or bh < img.height * 0.8:
                    left = max(0, bbox[0] - 16)
                    top = max(0, bbox[1] - 16)
                    right = min(img.width, bbox[2] + 16)
                    bottom = min(img.height, bbox[3] + 16)
                    cropped = rgba.crop((left, top, right, bottom))
                    buf = io.BytesIO()
                    cropped.save(buf, format="PNG", optimize=True)
                    _atomic_write(file_path, buf.getvalue())
    except Exception:
        pass


@dataclass
class MediaResult:
    avatar_path: Optional[str] = None
    render_path: Optional[str] = None
    source: str = ""
    error: str = ""


class CharacterMediaClient:
    """Fetches and caches WoW character portraits and auto-cropped full-body renders."""

    def __init__(self, config: Optional[dict[str, str]] = None) -> None:
        self._lock = threading.RLock()
        self._cache_lock = threading.RLock()
        self._local = threading.local()
        self.config = dict(config) if config else load_config()
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0
        ensure_app_dirs()

    def _session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            self._local.session = sess
        return sess

    def _resolve_region(self, region: Optional[str] = None) -> str:
        with self._lock:
            reg = (region or self.config.get("region") or "eu").strip().lower()
        return reg if reg in VALID_REGIONS else "eu"

    def update_config(self, config: dict[str, str]) -> None:
        with self._lock:
            self.config = dict(config)
            self._token = None
            self._token_expires_at = 0.0

    def has_blizzard_credentials(self) -> bool:
        with self._lock:
            return bool(self.config.get("blizzard_client_id") and self.config.get("blizzard_client_secret"))

    def _cache_paths(self, region: str, realm_slug: str, char_name: str) -> tuple[str, str]:
        lower_name = char_name.strip().lower()
        safe_key = re.sub(r"[^a-z0-9_-]", "_", f"{region}_{realm_slug}_{lower_name}")
        if not lower_name.isascii() or not realm_slug.isascii():
            digest = hashlib.sha1(f"{region}|{realm_slug}|{lower_name}".encode("utf-8")).hexdigest()[:8]
            safe_key = f"{safe_key}_{digest}"
        return (
            os.path.join(CACHE_DIR, f"{safe_key}_avatar.img"),
            os.path.join(CACHE_DIR, f"{safe_key}_render.img"),
        )

    def get_cached_media(self, realm: str, name: str, region: Optional[str] = None) -> MediaResult:
        reg = self._resolve_region(region)
        with self._cache_lock:
            avatar_path, render_path = self._cache_paths(reg, slugify_realm(realm), name)
            res = MediaResult()
            if os.path.exists(avatar_path):
                res.avatar_path = avatar_path
                res.source = "Caché local"
            if os.path.exists(render_path):
                ensure_render_cropped(render_path)
                res.render_path = render_path
                res.source = "Caché local"
            return res

    def _get_blizzard_token(self) -> str:
        with self._lock:
            if self._token and time.time() < self._token_expires_at - 60:
                return self._token

            client_id = self.config.get("blizzard_client_id", "").strip()
            client_secret = self.config.get("blizzard_client_secret", "").strip()
            if not client_id or not client_secret:
                raise RuntimeError("Faltan Client ID / Client Secret de Battle.net.")

            creds = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
            resp = self._session().post(
                "https://oauth.battle.net/token",
                headers={
                    "Authorization": f"Basic {creds}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data={"grant_type": "client_credentials"},
                timeout=12,
            )
            resp.raise_for_status()
            payload = resp.json()
            self._token = payload["access_token"]
            self._token_expires_at = time.time() + int(payload.get("expires_in", 3600))
            return self._token

    def test_blizzard_credentials(self) -> tuple[bool, str]:
        try:
            with self._lock:
                self._token = None
                self._get_blizzard_token()
            return True, "Conexión OAuth con Battle.net correcta."
        except Exception as exc:
            return False, f"Error de autenticación Battle.net: {exc}"

    def _download_avatar(self, url: str, dest_path: str) -> bool:
        try:
            resp = self._session().get(url, timeout=15)
            if resp.status_code == 200 and resp.content and _is_valid_image_bytes(resp.content):
                with self._cache_lock:
                    _atomic_write(dest_path, resp.content)
                return True
        except Exception:
            pass
        return False

    def _download_render(self, url: str, dest_path: str) -> bool:
        try:
            resp = self._session().get(url, timeout=18)
            if resp.status_code == 200 and resp.content and _is_valid_image_bytes(resp.content):
                with self._cache_lock:
                    return _crop_transparent_render(resp.content, dest_path)
        except Exception:
            pass
        return False

    def fetch_media(
        self,
        realm: str,
        name: str,
        region: Optional[str] = None,
        force_refresh: bool = False,
    ) -> MediaResult:
        reg = self._resolve_region(region)
        realm_slug = slugify_realm(realm)
        char_slug = urllib.parse.quote(normalize_char_name(name))
        if not realm_slug or not char_slug:
            return MediaResult(error="Reino o personaje no válido.")
        avatar_cache, render_cache = self._cache_paths(reg, realm_slug, name)

        if not force_refresh:
            cached = self.get_cached_media(realm, name, reg)
            if cached.render_path or cached.avatar_path:
                return cached

        result = MediaResult()

        # 1) Official Blizzard Profile Media API (if credentials are configured)
        if self.has_blizzard_credentials():
            try:
                status, assets_data = self._blizz_get_json(
                    f"/profile/wow/character/{realm_slug}/{char_slug}/character-media",
                    {"namespace": f"profile-{reg}", "locale": _locale_for_region(reg)},
                    region=reg,
                    timeout=12,
                )
                if status == 200 and assets_data:
                    assets = {a.get("key"): a.get("value") for a in assets_data.get("assets", []) if isinstance(a, dict)}
                    render_url = assets.get("main-raw") or assets.get("main") or assets.get("inset")
                    avatar_url = assets.get("avatar") or assets.get("inset")

                    if avatar_url and self._download_avatar(avatar_url, avatar_cache):
                        result.avatar_path = avatar_cache
                    if render_url and self._download_render(render_url, render_cache):
                        result.render_path = render_cache
                    if result.avatar_path or result.render_path:
                        result.source = "Blizzard API"
                        return result
                elif status == 404:
                    result.error = "Personaje no encontrado en API Blizzard (perfil privado o Nv <10)."
                else:
                    result.error = f"API Blizzard HTTP {status}"
            except Exception as exc:
                result.error = f"Error API Blizzard: {exc}"

        # 2) Public Raider.IO fallback (no API key needed; works for indexed chars)
        try:
            rio_resp = self._session().get(
                "https://raider.io/api/v1/characters/profile",
                params={"region": reg, "realm": realm_slug, "name": normalize_char_name(name)},
                timeout=12,
            )
            if rio_resp.status_code == 200:
                thumb = rio_resp.json().get("thumbnail_url")
                if thumb:
                    if self._download_avatar(thumb, avatar_cache):
                        result.avatar_path = avatar_cache
                    if "-avatar.jpg" in thumb:
                        raw_url = thumb.replace("-avatar.jpg", "-main-raw.png")
                        if not self._download_render(raw_url, render_cache):
                            inset_url = thumb.replace("-avatar.jpg", "-inset.jpg")
                            if self._download_render(inset_url, render_cache):
                                result.render_path = render_cache
                        else:
                            result.render_path = render_cache
                    if result.avatar_path or result.render_path:
                        result.source = "Raider.IO / Blizzard CDN"
                        result.error = ""
                        return result
        except Exception as exc:
            if not result.error:
                result.error = f"Error Raider.IO: {exc}"

        if not result.error:
            result.error = "Sin imagen (configura API Blizzard para alters)."
        return result

    # ------------------------------------------------------------------
    # Character Armory (Profile Summary + Equipped Gear + Mythic+)
    # ------------------------------------------------------------------

    def _armory_cache_path(self, region: str, realm_slug: str, char_name: str) -> str:
        lower_name = char_name.strip().lower()
        safe_key = re.sub(r"[^a-z0-9_-]", "_", f"{region}_{realm_slug}_{lower_name}")
        if not lower_name.isascii() or not realm_slug.isascii():
            digest = hashlib.sha1(f"{region}|{realm_slug}|{lower_name}".encode("utf-8")).hexdigest()[:8]
            safe_key = f"{safe_key}_{digest}"
        return os.path.join(ARMORY_CACHE_DIR, f"{safe_key}_armory.json")

    def get_cached_armory(self, realm: str, name: str, region: Optional[str] = None) -> Optional[dict[str, Any]]:
        reg = self._resolve_region(region)
        path = self._armory_cache_path(reg, slugify_realm(realm), name)
        if not os.path.isfile(path):
            return None
        with self._cache_lock:
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                return data if isinstance(data, dict) else None
            except Exception:
                return None

    def _blizz_get_json(
        self,
        path_or_url: str,
        params: Optional[dict[str, str]] = None,
        region: Optional[str] = None,
        timeout: int = 12,
        _retried: bool = False,
    ) -> tuple[int, Optional[dict[str, Any]]]:
        reg = self._resolve_region(region)
        clean_params = {k: v for k, v in (params or {}).items() if k != "_region"}

        if path_or_url.startswith(("http://", "https://")):
            parsed = urllib.parse.urlparse(path_or_url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme != "https" or not (host == "api.blizzard.com" or host.endswith(".api.blizzard.com")):
                raise ValueError(f"URL externa de Blizzard no confiable: {path_or_url}")
            existing_qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            merged_params = {k: v[-1] for k, v in existing_qs.items() if v}
            for k, v in clean_params.items():
                if k == "namespace":
                    merged_params.setdefault(k, v)
                else:
                    merged_params[k] = v
            url = urllib.parse.urlunparse(parsed._replace(query=""))
        else:
            url = f"https://{reg}.api.blizzard.com{path_or_url}"
            merged_params = clean_params

        token = self._get_blizzard_token()
        resp = self._session().get(
            url,
            params=merged_params,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
        if resp.status_code == 401 and not _retried:
            with self._lock:
                self._token = None
                self._token_expires_at = 0.0
            return self._blizz_get_json(path_or_url, clean_params, region=reg, timeout=timeout, _retried=True)
        if resp.status_code == 200:
            try:
                payload = resp.json()
                return 200, (payload if isinstance(payload, dict) else None)
            except ValueError:
                return 502, None
        return resp.status_code, None

    def fetch_armory(
        self,
        realm: str,
        name: str,
        region: Optional[str] = None,
        force_refresh: bool = False,
        max_age_seconds: int = 3600,
    ) -> dict[str, Any]:
        reg = self._resolve_region(region)
        realm_slug = slugify_realm(realm)
        char_slug = urllib.parse.quote(normalize_char_name(name))
        if not realm_slug or not char_slug:
            return {"error": "Reino o personaje no válido."}
        cache_path = self._armory_cache_path(reg, realm_slug, name)

        cached = self.get_cached_armory(realm, name, reg)
        if not force_refresh and cached and not cached.get("error"):
            try:
                age = time.time() - float(cached.get("fetchedTs") or 0)
            except (TypeError, ValueError):
                age = max_age_seconds + 1
            if age < max_age_seconds:
                return cached

        if not self.has_blizzard_credentials():
            return cached or {"error": "Configura tus claves de Battle.net para sincronizar Armory."}

        loc = _locale_for_region(reg)
        base_params = {"namespace": f"profile-{reg}", "locale": loc}

        try:
            p_status, prof_raw = self._blizz_get_json(
                f"/profile/wow/character/{realm_slug}/{char_slug}",
                dict(base_params),
                region=reg,
            )
            if p_status != 200 or not prof_raw:
                msg = (
                    "Perfil no disponible en API Blizzard (Nv <10 o sin sesión reciente)."
                    if p_status == 404
                    else f"Error API Blizzard HTTP {p_status}"
                )
                return {"error": msg} if force_refresh else (cached or {"error": msg})

            last_ts = prof_raw.get("last_login_timestamp")
            last_login_str = ""
            if isinstance(last_ts, (int, float)) and not isinstance(last_ts, bool) and last_ts > 0:
                try:
                    last_login_str = datetime.fromtimestamp(last_ts / 1000).strftime("%Y-%m-%d %H:%M")
                except (OSError, OverflowError, ValueError):
                    last_login_str = ""

            profile = {
                "level": int(prof_raw.get("level") or 0),
                "ilvlAvg": int(prof_raw.get("average_item_level") or 0),
                "ilvlEquipped": int(prof_raw.get("equipped_item_level") or 0),
                "activeSpec": ((prof_raw.get("active_spec") or {}).get("name") or ""),
                "guild": ((prof_raw.get("guild") or {}).get("name") or ""),
                "faction": ((prof_raw.get("faction") or {}).get("type") or ""),
                "lastLogin": last_login_str,
            }

            eq_status, eq_raw = self._blizz_get_json(
                f"/profile/wow/character/{realm_slug}/{char_slug}/equipment",
                dict(base_params),
                region=reg,
            )
            if eq_status != 200 and cached and cached.get("equipment"):
                equipment = list(cached["equipment"])
            else:
                quality_map = {
                    "POOR": 0, "COMMON": 1, "UNCOMMON": 2, "RARE": 3,
                    "EPIC": 4, "LEGENDARY": 5, "ARTIFACT": 6, "HEIRLOOM": 7,
                }
                equipment = []
                for item in (eq_raw or {}).get("equipped_items") or []:
                    if not isinstance(item, dict):
                        continue
                    qtype = ((item.get("quality") or {}).get("type") or "COMMON").upper()
                    enchants = [
                        str(e.get("display_string") or "").replace("Encantado: ", "").strip()
                        for e in (item.get("enchantments") or [])
                        if isinstance(e, dict) and e.get("display_string")
                    ]
                    sockets = [
                        str(((s.get("item") or {}).get("name")) or s.get("display_string") or "Ranura vacía")
                        for s in (item.get("sockets") or [])
                        if isinstance(s, dict)
                    ]
                    equipment.append(
                        {
                            "slotType": ((item.get("slot") or {}).get("type") or ""),
                            "slotName": ((item.get("slot") or {}).get("name") or ""),
                            "name": str(item.get("name") or ""),
                            "ilvl": int(((item.get("level") or {}).get("value")) or 0),
                            "quality": quality_map.get(qtype, 1),
                            "mediaId": int(((item.get("media") or {}).get("id")) or 0),
                            "itemId": int(((item.get("item") or {}).get("id")) or 0),
                            "enchantments": enchants,
                            "sockets": sockets,
                            "setName": str((((item.get("set") or {}).get("item_set")) or {}).get("name") or ""),
                        }
                    )

            mp_status, mp_raw = self._blizz_get_json(
                f"/profile/wow/character/{realm_slug}/{char_slug}/mythic-keystone-profile",
                dict(base_params),
                region=reg,
            )
            if mp_status not in (200, 404) and cached and isinstance(cached.get("mythicPlus"), dict):
                mythic_plus_block = cached["mythicPlus"]
            else:
                cur_rating_obj = (mp_raw or {}).get("current_mythic_rating") or {}
                rating_val = round(float(cur_rating_obj.get("rating") or 0), 1)
                rating_color_obj = cur_rating_obj.get("color") or {}
                season_label = ""
                best_runs: list[dict[str, Any]] = []

                seasons = (mp_raw or {}).get("seasons") or []
                valid_seasons = [s for s in seasons if isinstance(s, dict) and (s.get("key") or {}).get("href")]
                if valid_seasons:
                    latest = max(valid_seasons, key=lambda s: int(s.get("id") or 0))
                    s_href = (latest.get("key") or {}).get("href") or ""
                    season_id = latest.get("id")
                    if s_href:
                        sd_status, s_detail = self._blizz_get_json(
                            s_href,
                            {"namespace": f"profile-{reg}", "locale": loc},
                            region=reg,
                        )
                        if sd_status == 200 and s_detail:
                            if rating_val == 0:
                                sr = s_detail.get("mythic_rating") or {}
                                rating_val = round(float(sr.get("rating") or 0), 1)
                                rating_color_obj = sr.get("color") or rating_color_obj
                            season_label = f"Temporada {season_id}" if season_id else ""
                            for run in s_detail.get("best_runs") or []:
                                if not isinstance(run, dict):
                                    continue
                                dur_ms = int(run.get("duration") or 0)
                                mins, secs = divmod(dur_ms // 1000, 60)
                                best_runs.append(
                                    {
                                        "dungeon": ((run.get("dungeon") or {}).get("name") or ""),
                                        "level": int(run.get("keystone_level") or 0),
                                        "timed": bool(run.get("is_completed_within_time")),
                                        "duration": f"{mins}:{secs:02d}",
                                        "score": round(float(((run.get("mythic_rating") or {}).get("rating")) or 0), 1),
                                        "affixes": [
                                            str(a.get("name") or "")
                                            for a in (run.get("keystone_affixes") or [])
                                            if isinstance(a, dict)
                                        ],
                                    }
                                )
                            best_runs.sort(key=lambda r: (-r["level"], -r["score"]))

                r_col = ""
                if isinstance(rating_color_obj, dict) and any((rating_color_obj.get(c) or 0) > 0 for c in ("r", "g", "b")):
                    def _clamp_rgb(v: Any) -> int:
                        return max(0, min(255, int(255 if v is None else v)))

                    rc = _clamp_rgb(rating_color_obj.get("r"))
                    gc = _clamp_rgb(rating_color_obj.get("g"))
                    bc = _clamp_rgb(rating_color_obj.get("b"))
                    if not (rc == 255 and gc == 255 and bc == 255):
                        r_col = f"#{rc:02x}{gc:02x}{bc:02x}"

                mythic_plus_block = {
                    "rating": rating_val,
                    "color": r_col,
                    "seasonLabel": season_label,
                    "bestRuns": best_runs[:16],
                }

            payload = {
                "fetchedTs": time.time(),
                "fetchedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "profile": profile,
                "equipment": equipment,
                "mythicPlus": mythic_plus_block,
                "error": "",
            }
            with self._cache_lock:
                _atomic_write(cache_path, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            return payload
        except Exception as exc:
            err_msg = f"Error sincronizando Armory: {exc}"
            return {"error": err_msg} if force_refresh else (cached or {"error": err_msg})

    def get_item_icon_bytes(self, media_id: int, region: Optional[str] = None) -> Optional[bytes]:
        if not isinstance(media_id, int) or isinstance(media_id, bool) or media_id <= 0:
            return None
        dest = os.path.join(ITEM_ICON_CACHE_DIR, f"{media_id}.img")
        with self._cache_lock:
            if os.path.isfile(dest) and os.path.getsize(dest) > 0:
                try:
                    with open(dest, "rb") as fh:
                        cached_bytes = fh.read()
                    if _is_valid_image_bytes(cached_bytes):
                        return cached_bytes
                except OSError:
                    pass

        if not self.has_blizzard_credentials():
            return None
        reg = self._resolve_region(region)
        try:
            st, meta = self._blizz_get_json(
                f"/data/wow/media/item/{media_id}",
                {"namespace": f"static-{reg}", "locale": _locale_for_region(reg)},
                region=reg,
                timeout=10,
            )
            if st != 200 or not meta:
                return None
            icon_url = ""
            for a in meta.get("assets") or []:
                if isinstance(a, dict) and a.get("key") == "icon" and a.get("value"):
                    icon_url = str(a["value"])
                    break
            if not icon_url:
                return None
            parsed = urllib.parse.urlparse(icon_url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme != "https" or not (
                host.endswith(".worldofwarcraft.com") or host.endswith(".blizzard.com")
            ):
                return None
            resp = self._session().get(icon_url, timeout=10)
            if resp.status_code == 200 and resp.content and _is_valid_image_bytes(resp.content):
                with self._cache_lock:
                    _atomic_write(dest, resp.content)
                return resp.content
        except Exception:
            return None
        return None

    # ------------------------------------------------------------------
    # Live Market Data: WoW Token & Auction House (Commodities + Realms)
    # ------------------------------------------------------------------

    def _market_cache_path(self, region: Optional[str] = None) -> str:
        reg = self._resolve_region(region)
        return os.path.join(CACHE_DIR, f"market_{reg}.json")

    def get_cached_market(self, region: Optional[str] = None) -> dict[str, Any]:
        reg = self._resolve_region(region)
        path = self._market_cache_path(reg)
        with self._cache_lock:
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8") as fh:
                        data = json.load(fh)
                    if isinstance(data, dict):
                        return data
                except Exception:
                    pass
        return {
            "tokenGold": 0,
            "tokenUpdatedAt": "",
            "tokenTs": 0.0,
            "ahUpdatedAt": "",
            "ahTs": 0.0,
            "commodities": {},
            "realmPrices": {},
            "realmMap": {},
        }

    def _save_market_cache(self, market: dict[str, Any], region: Optional[str] = None) -> None:
        reg = self._resolve_region(region)
        path = self._market_cache_path(reg)
        with self._cache_lock:
            _atomic_write(path, json.dumps(market, ensure_ascii=False).encode("utf-8"))

    def fetch_wow_token(self, region: Optional[str] = None, force: bool = False) -> dict[str, Any]:
        reg = self._resolve_region(region)
        market = self.get_cached_market(reg)
        try:
            tok_ts = float(market.get("tokenTs") or 0)
        except (TypeError, ValueError):
            tok_ts = 0.0
        if not force and market.get("tokenGold") and (time.time() - tok_ts < 1200):
            return market
        if not self.has_blizzard_credentials():
            return {**market, "error": "Faltan credenciales de Battle.net."} if force else market
        try:
            st, data = self._blizz_get_json(
                "/data/wow/token/index",
                {"namespace": f"dynamic-{reg}", "locale": _locale_for_region(reg)},
                region=reg,
                timeout=10,
            )
            if st != 200 or not data:
                return {**market, "error": f"Error consultando Ficha WoW (HTTP {st})."}
            price_copper = int(data.get("price") or 0)
            if price_copper > 0:
                with self._cache_lock:
                    latest = self.get_cached_market(reg)
                    latest["tokenGold"] = int(price_copper // 10000)
                    latest["tokenTs"] = time.time()
                    latest["tokenUpdatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                    self._save_market_cache(latest, reg)
                    return latest
            return market
        except Exception as exc:
            return {**market, "error": f"Error consultando Ficha WoW: {exc}"}

    def fetch_ah_prices(
        self,
        realm_names: Optional[list[str]] = None,
        region: Optional[str] = None,
        force: bool = False,
    ) -> dict[str, Any]:
        reg = self._resolve_region(region)
        market = self.get_cached_market(reg)
        try:
            ah_ts = float(market.get("ahTs") or 0)
        except (TypeError, ValueError):
            ah_ts = 0.0
        if not force and market.get("commodities") and (time.time() - ah_ts < 3600):
            return market
        if not self.has_blizzard_credentials():
            return {**market, "error": "Faltan credenciales de Battle.net."} if force else market

        try:
            comm_status, comm_raw = self._blizz_get_json(
                "/data/wow/auctions/commodities",
                {"namespace": f"dynamic-{reg}"},
                region=reg,
                timeout=28,
            )
            comm_ok = comm_status == 200 and isinstance(comm_raw, dict) and isinstance(comm_raw.get("auctions"), list)
            comm_min: Optional[dict[str, int]] = None
            if comm_ok:
                comm_min = {}
                for row in comm_raw["auctions"]:
                    if not isinstance(row, dict):
                        continue
                    item_id = (row.get("item") or {}).get("id")
                    unit_p = row.get("unit_price")
                    if item_id and unit_p:
                        try:
                            key = str(int(item_id))
                            val = int(unit_p)
                        except (TypeError, ValueError):
                            continue
                        if val > 0 and (key not in comm_min or val < comm_min[key]):
                            comm_min[key] = val

            realm_map = dict(market.get("realmMap") or {})
            realm_prices = dict(market.get("realmPrices") or {})
            cr_ids_to_fetch: set[str] = set()

            for rname in realm_names or []:
                rslug = slugify_realm(rname)
                if not rslug:
                    continue
                if rslug not in realm_map:
                    r_st, rm = self._blizz_get_json(
                        f"/data/wow/realm/{rslug}",
                        {"namespace": f"dynamic-{reg}", "locale": _locale_for_region(reg)},
                        region=reg,
                        timeout=10,
                    )
                    if r_st == 200 and rm:
                        cr_href = ((rm.get("connected_realm") or {}).get("href") or "")
                        m_cr = re.search(r"/connected-realm/(\d+)", cr_href)
                        if m_cr:
                            realm_map[rslug] = m_cr.group(1)
                if rslug in realm_map:
                    cr_ids_to_fetch.add(str(realm_map[rslug]))

            realm_ok_count = 0
            for cr_id in cr_ids_to_fetch:
                ra_status, ra_raw = self._blizz_get_json(
                    f"/data/wow/connected-realm/{cr_id}/auctions",
                    {"namespace": f"dynamic-{reg}"},
                    region=reg,
                    timeout=28,
                )
                if ra_status != 200 or not isinstance(ra_raw, dict) or not isinstance(ra_raw.get("auctions"), list):
                    continue
                realm_ok_count += 1
                cr_min: dict[str, int] = {}
                for row in ra_raw["auctions"]:
                    if not isinstance(row, dict):
                        continue
                    item_id = (row.get("item") or {}).get("id")
                    if not item_id:
                        continue
                    try:
                        iid_int = int(item_id)
                        qty = max(1, int(row.get("quantity") or 1))
                    except (TypeError, ValueError):
                        continue
                    if iid_int == 82800:
                        continue
                    unit_p = row.get("unit_price")
                    buyout_p = row.get("buyout")
                    try:
                        if unit_p is not None and int(unit_p) > 0:
                            unit_copper = int(unit_p)
                        elif buyout_p is not None and int(buyout_p) > 0:
                            unit_copper = int(buyout_p) // qty
                        else:
                            continue
                    except (TypeError, ValueError):
                        continue
                    key = str(iid_int)
                    if unit_copper > 0 and (key not in cr_min or unit_copper < cr_min[key]):
                        cr_min[key] = unit_copper
                realm_prices[cr_id] = cr_min

            if not comm_ok and realm_ok_count == 0:
                return {**market, "error": f"La API de subastas devolvió HTTP {comm_status}."}

            with self._cache_lock:
                latest = self.get_cached_market(reg)
                if comm_min is not None:
                    latest["commodities"] = comm_min
                latest["realmMap"] = realm_map
                latest["realmPrices"] = realm_prices
                latest["ahTs"] = time.time()
                latest["ahUpdatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                self._save_market_cache(latest, reg)
                return latest
        except Exception as exc:
            return {**market, "error": f"Error descargando subasta: {exc}"}
