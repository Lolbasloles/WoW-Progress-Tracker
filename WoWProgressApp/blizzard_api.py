"""Blizzard Battle.net Character Media API client with auto-cropping, Raider.IO fallback, and disk cache."""

from __future__ import annotations

import base64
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
from typing import Optional

import requests
from PIL import Image

APP_DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "WoWProgressApp")
CONFIG_PATH = os.path.join(APP_DATA_DIR, "config.json")
CACHE_DIR = os.path.join(APP_DATA_DIR, "cache")

DEFAULT_CONFIG = {
    "region": "eu",
    "blizzard_client_id": "",
    "blizzard_client_secret": "",
    "saved_vars_path": "",
}


def ensure_app_dirs() -> None:
    os.makedirs(APP_DATA_DIR, exist_ok=True)
    os.makedirs(CACHE_DIR, exist_ok=True)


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


def _atomic_write(dest_path: str, data: bytes) -> None:
    tmp_path = f"{dest_path}.tmp.{threading.get_ident()}"
    with open(tmp_path, "wb") as fh:
        fh.write(data)
    os.replace(tmp_path, dest_path)


def slugify_realm(realm: str) -> str:
    """Convert a WoW realm display name (e.g. 'Dun Modr', \"C'Thun\") to Blizzard API slug."""
    pre = realm.strip().replace("’", "").replace("'", "").replace("ß", "ss").replace("ẞ", "ss")
    norm = unicodedata.normalize("NFKD", pre).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    if not slug and realm.strip():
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
        self._session = requests.Session()
        self.config = dict(config) if config else load_config()
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0
        ensure_app_dirs()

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
        with self._lock:
            reg = (region or self.config.get("region") or "eu").lower()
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
            resp = self._session.post(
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
            resp = self._session.get(url, timeout=15)
            if resp.status_code == 200 and resp.content and _is_valid_image_bytes(resp.content):
                _atomic_write(dest_path, resp.content)
                return True
        except Exception:
            pass
        return False

    def _download_render(self, url: str, dest_path: str) -> bool:
        try:
            resp = self._session.get(url, timeout=18)
            if resp.status_code == 200 and resp.content and _is_valid_image_bytes(resp.content):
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
        reg = (region or self.config.get("region") or "eu").lower()
        realm_slug = slugify_realm(realm)
        char_slug = urllib.parse.quote(normalize_char_name(name))
        avatar_cache, render_cache = self._cache_paths(reg, realm_slug, name)

        if not force_refresh:
            cached = self.get_cached_media(realm, name, reg)
            if cached.render_path or cached.avatar_path:
                return cached

        result = MediaResult()

        # 1) Official Blizzard Profile Media API (if credentials are configured)
        if self.has_blizzard_credentials():
            try:
                token = self._get_blizzard_token()
                url = (
                    f"https://{reg}.api.blizzard.com/profile/wow/character/"
                    f"{realm_slug}/{char_slug}/character-media"
                )
                resp = self._session.get(
                    url,
                    params={"namespace": f"profile-{reg}", "locale": "es_ES"},
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=12,
                )
                if resp.status_code == 200:
                    assets = {a.get("key"): a.get("value") for a in resp.json().get("assets", [])}
                    render_url = assets.get("main-raw") or assets.get("main") or assets.get("inset")
                    avatar_url = assets.get("avatar") or assets.get("inset")

                    if avatar_url and self._download_avatar(avatar_url, avatar_cache):
                        result.avatar_path = avatar_cache
                    if render_url and self._download_render(render_url, render_cache):
                        result.render_path = render_cache
                    if result.avatar_path or result.render_path:
                        result.source = "Blizzard API"
                        return result
                elif resp.status_code == 404:
                    result.error = "Personaje no encontrado en API Blizzard (perfil privado o Nv <10)."
                else:
                    result.error = f"API Blizzard HTTP {resp.status_code}"
            except Exception as exc:
                result.error = f"Error API Blizzard: {exc}"

        # 2) Public Raider.IO fallback (no API key needed; works for indexed chars)
        try:
            rio_resp = self._session.get(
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
