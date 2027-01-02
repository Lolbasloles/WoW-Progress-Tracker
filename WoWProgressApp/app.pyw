"""Windows Armory-grade desktop viewer for WoWProgressTracker SavedVariables and Blizzard Character Media."""

from __future__ import annotations

import ctypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import threading
import time
from typing import Any, Optional
import urllib.request
from urllib.parse import parse_qs, quote, urlparse
import webbrowser

from blizzard_api import APP_DATA_DIR, CharacterMediaClient, MediaResult, load_config, save_config, slugify_realm
from lua_parser import LuaParseError, find_saved_variables_files, parse_wow_saved_variables

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

APP_DIR = Path(__file__).resolve().parent
UI_DIR = APP_DIR / "ui"
ICON_PATH = APP_DIR / "app.ico"
ARTIFACT_CATALOG_PATH = APP_DIR / "artifacts_catalog.json"
ARTIFACT_CACHE_DIR = Path(APP_DATA_DIR) / "cache" / "artifacts"


STATIC_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
}


def _detect_image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.lstrip().startswith(b"<svg"):
        return "image/svg+xml"
    return "application/octet-stream"


class AppState:
    """Thread-safe application state shared between the HTTP API and WebView2 window."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self._market_refresh_lock = threading.Lock()
        self.config: dict[str, str] = load_config()
        self.media_client = CharacterMediaClient(self.config)
        self.db: dict[str, Any] = {"account": {}, "characters": {}}
        self.lua_path: str = ""
        self.last_error: str = ""
        self.detected_files: list[str] = []
        self.media_version: int = int(time.time())
        self.window: Any = None
        ARTIFACT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self.artifact_catalog: dict[str, Any] = self._load_artifact_catalog()
        self._artifact_urls: dict[str, str] = self._index_artifact_urls()
        self.fetch_all_state: dict[str, Any] = {
            "running": False,
            "done": 0,
            "total": 0,
            "ok": 0,
            "current": "",
        }
        self.reload_lua()

    def _load_artifact_catalog(self) -> dict[str, Any]:
        if not ARTIFACT_CATALOG_PATH.is_file():
            return {"artifacts": []}
        try:
            return json.loads(ARTIFACT_CATALOG_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            self.last_error = f"Error cargando catálogo de artefactos: {exc}"
            return {"artifacts": []}

    def _index_artifact_urls(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for art in self.artifact_catalog.get("artifacts") or []:
            for s in art.get("sets") or []:
                for t in s.get("tints") or []:
                    fname = t.get("imageFile")
                    url = t.get("imageUrl")
                    if fname and url:
                        mapping[str(fname)] = str(url)
        return mapping

    def get_artifact_image_bytes(self, fname: str) -> Optional[bytes]:
        if not fname or fname not in self._artifact_urls:
            return None
        local_path = ARTIFACT_CACHE_DIR / fname
        if local_path.is_file() and local_path.stat().st_size > 0:
            try:
                return local_path.read_bytes()
            except OSError:
                return None
        url = self._artifact_urls[fname]
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "WoWProgressApp/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
            if data:
                tmp = local_path.with_suffix(local_path.suffix + f".tmp.{threading.get_ident()}")
                tmp.write_bytes(data)
                os.replace(tmp, local_path)
                return data
        except Exception:
            return None
        return None

    def build_artifacts_payload(self) -> dict[str, Any]:
        with self.lock:
            acc = self.db.get("account") or {}
            chars = self.db.get("characters") or {}

            ach_ids = {
                x.strip()
                for x in str(acc.get("completedAchievementsIDs") or "").split(",")
                if x.strip()
            }
            raw_sources = str(acc.get("legionArtifactSources") or "")
            has_exact_scan = bool(raw_sources.strip())
            collected_sources = {
                int(x.strip())
                for x in raw_sources.split(",")
                if x.strip().isdigit()
            }

            honor_level = int(acc.get("honorLevel") or 0)
            if honor_level == 0:
                if "12907" in ach_ids:
                    honor_level = 80
                elif "12904" in ach_ids:
                    honor_level = 50
                elif "12902" in ach_ids:
                    honor_level = 30
                elif "12894" in ach_ids:
                    honor_level = 10

            bop_done = bool(acc.get("improvingOnHistory")) or ("10459" in ach_ids) or ("40016" in ach_ids)
            has_archeo = "10602" in ach_ids
            has_monst = "11160" in ach_ids
            has_mplus = "11162" in ach_ids
            has_glory = "11163" in ach_ids

            user_classes: dict[str, list[dict[str, Any]]] = {}
            for key, cdata in chars.items():
                b = (cdata or {}).get("basic") or {}
                cf = b.get("classFile")
                if cf:
                    user_classes.setdefault(cf, []).append(
                        {
                            "key": key,
                            "name": b.get("name", key),
                            "level": int(b.get("level") or 0),
                            "questsCount": int(((cdata or {}).get("quests") or {}).get("completedCount") or 0),
                        }
                    )
            for lst in user_classes.values():
                lst.sort(key=lambda c: (-c["level"], c["name"]))

            honor_reqs = {1: 10, 2: 30, 3: 50, 4: 80}
            enriched_artifacts: list[dict[str, Any]] = []
            total_tints = 0
            unlocked_tints = 0

            for art in self.artifact_catalog.get("artifacts") or []:
                sets_copy: list[dict[str, Any]] = []
                for s in art.get("sets") or []:
                    cat = s.get("category", "")
                    tints_copy: list[dict[str, Any]] = []
                    for t in s.get("tints") or []:
                        sid = t.get("sourceID")
                        tidx = int(t.get("tintIndex") or 1)
                        status = "unknown"
                        status_label = "Requiere /wpt en juego"

                        is_ambiguous_druid = (art.get("id") in (57, 58) and cat == "classic" and tidx > 1)
                        if has_exact_scan and sid and not is_ambiguous_druid:
                            if sid in collected_sources:
                                status = "unlocked"
                                status_label = "Desbloqueado"
                            else:
                                status = "locked"
                                status_label = "Bloqueado"
                        else:
                            if cat == "valorous":
                                if tidx == 1:
                                    status = "unlocked" if bop_done else "locked"
                                    status_label = "Desbloqueado (Cuenta)" if bop_done else "Pendiente (BoP)"
                                elif tidx == 2:
                                    if bop_done and has_monst:
                                        status, status_label = "unlocked", "Desbloqueado (Cuenta)"
                                    elif has_monst:
                                        status, status_label = "partial", "Logro listo · Falta BoP"
                                    else:
                                        status, status_label = "locked", "Pendiente"
                                elif tidx == 3:
                                    if bop_done and has_mplus:
                                        status, status_label = "unlocked", "Desbloqueado (Cuenta)"
                                    elif has_mplus:
                                        status, status_label = "partial", "Logro M+ listo · Falta BoP"
                                    else:
                                        status, status_label = "locked", "Pendiente"
                                elif tidx == 4:
                                    if bop_done and has_glory:
                                        status, status_label = "unlocked", "Desbloqueado (Cuenta)"
                                    elif has_glory:
                                        status, status_label = "partial", "Gloria lista · Falta BoP"
                                    else:
                                        status, status_label = "locked", "Pendiente"
                            elif cat == "wartorn":
                                req_h = honor_reqs.get(tidx, 80)
                                if honor_level >= req_h:
                                    status, status_label = "unlocked", f"Desbloqueado (Honor {req_h})"
                                else:
                                    status, status_label = "locked", f"Pide Honor {req_h}"
                            elif cat == "upgraded" and tidx == 4:
                                if has_archeo:
                                    status, status_label = "unlocked", "Desbloqueado (Cuenta)"
                                else:
                                    status, status_label = "locked", "Falta 'Abrir aquí'"

                        if tidx <= 4 and not t.get("isExtraVariant"):
                            total_tints += 1
                            if status == "unlocked":
                                unlocked_tints += 1

                        tints_copy.append({**t, "status": status, "statusLabel": status_label})
                    sets_copy.append({**s, "tints": tints_copy})
                enriched_artifacts.append({**art, "sets": sets_copy})

            return {
                "has_exact_transmog_scan": has_exact_scan,
                "honor_level": honor_level,
                "bop_done": bop_done,
                "has_mplus": has_mplus,
                "has_monst": has_monst,
                "has_glory": has_glory,
                "has_archeo": has_archeo,
                "has_campaign": "10994" in ach_ids,
                "total_tints": total_tints,
                "unlocked_tints": unlocked_tints,
                "user_classes": user_classes,
                "artifacts": enriched_artifacts,
            }

    def _resolve_lua_path(self) -> str:
        self.detected_files = find_saved_variables_files()
        configured = (self.config.get("saved_vars_path") or "").strip()
        if configured and os.path.isfile(configured):
            return configured
        if self.detected_files:
            return self.detected_files[0]
        return configured

    def reload_lua(self) -> None:
        with self.lock:
            path = self._resolve_lua_path()
            self.lua_path = path
            if not path or not os.path.isfile(path):
                self.db = {"account": {}, "characters": {}}
                self.last_error = (
                    "No se encontró WoWProgressTracker.lua. Configúralo en el botón 'API / Config'."
                )
                return

            try:
                parsed = parse_wow_saved_variables(path, "WoWProgressTrackerDB")
                self.db = {
                    "account": parsed.get("account") or {},
                    "characters": parsed.get("characters") or {},
                }
                self.last_error = ""
            except LuaParseError as exc:
                self.db = {"account": {}, "characters": {}}
                self.last_error = f"Error leyendo SavedVariables: {exc}"
                return
            except Exception as exc:
                self.db = {"account": {}, "characters": {}}
                self.last_error = f"Error inesperado leyendo SavedVariables: {exc}"
                return

            if not self.config.get("saved_vars_path"):
                self.config["saved_vars_path"] = path
                try:
                    save_config(self.config)
                except Exception:
                    pass

    def resolve_secret(self, body: dict[str, Any]) -> str:
        with self.lock:
            secret = (body.get("blizzard_client_secret") or "").strip()
            if not secret:
                secret = (self.config.get("blizzard_client_secret") or "").strip()
            return secret

    def _media_urls(self, realm: str, name: str, res: MediaResult) -> dict[str, Any]:
        qs = f"realm={quote(realm)}&name={quote(name)}&v={self.media_version}"
        return {
            "has_render": bool(res.render_path and os.path.isfile(res.render_path)),
            "has_avatar": bool(res.avatar_path and os.path.isfile(res.avatar_path)),
            "source": res.source or "",
            "error": res.error or "",
            "render_url": f"/api/image-file?{qs}&kind=render" if res.render_path else "",
            "avatar_url": f"/api/image-file?{qs}&kind=avatar" if res.avatar_path else "",
        }

    def _collect_bank_item_ids(self) -> set[str]:
        ids: set[str] = set()

        def _add_items(raw_items: Any) -> None:
            iterable = raw_items.values() if isinstance(raw_items, dict) else (raw_items if isinstance(raw_items, list) else ())
            for it in iterable:
                if isinstance(it, dict) and it.get("itemID") is not None:
                    try:
                        ids.add(str(int(it["itemID"])))
                    except (TypeError, ValueError):
                        pass

        acc = self.db.get("account") or {}
        _add_items((acc.get("warbandBank") or {}).get("items"))
        for cdata in (self.db.get("characters") or {}).values():
            _add_items(((cdata or {}).get("bank") or {}).get("items"))
        return ids

    def _collect_realm_names(self) -> list[str]:
        realms: set[str] = set()
        for cdata in (self.db.get("characters") or {}).values():
            r = ((cdata or {}).get("basic") or {}).get("realm")
            if r:
                realms.add(str(r))
        return sorted(realms)

    def build_market_payload(self, market_override: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        with self.lock:
            market = market_override or self.media_client.get_cached_market()
            comm = market.get("commodities") or {}
            realm_map = market.get("realmMap") or {}
            realm_prices = market.get("realmPrices") or {}
            item_ids = self._collect_bank_item_ids()

            prices: dict[str, dict[str, Any]] = {}
            for iid in item_ids:
                if iid in comm:
                    try:
                        prices[iid] = {"unitGold": round(int(comm[iid]) / 10000, 2), "source": "AH Región"}
                    except (TypeError, ValueError):
                        pass
                    continue
                best_realm_copper: Optional[int] = None
                for cr_dict in realm_prices.values():
                    if isinstance(cr_dict, dict) and iid in cr_dict:
                        try:
                            val = int(cr_dict[iid])
                        except (TypeError, ValueError):
                            continue
                        if best_realm_copper is None or val < best_realm_copper:
                            best_realm_copper = val
                if best_realm_copper is not None:
                    prices[iid] = {"unitGold": round(best_realm_copper / 10000, 2), "source": "AH Reino"}

            try:
                tok_gold = int(market.get("tokenGold") or 0)
            except (TypeError, ValueError):
                tok_gold = 0

            out = {
                "has_blizzard_credentials": self.media_client.has_blizzard_credentials(),
                "tokenGold": tok_gold,
                "tokenUpdatedAt": market.get("tokenUpdatedAt") or "",
                "ahUpdatedAt": market.get("ahUpdatedAt") or "",
                "commoditiesCount": len(comm),
                "realmsTracked": len(realm_map),
                "prices": prices,
            }
            if market_override and market_override.get("error"):
                out["error"] = str(market_override["error"])
            return out

    def build_payload(self) -> dict[str, Any]:
        with self.lock:
            chars = self.db.get("characters") or {}
            media_summary: dict[str, Any] = {}
            armory_summary: dict[str, Any] = {}
            for char_key, cdata in chars.items():
                basic = (cdata or {}).get("basic") or {}
                realm = basic.get("realm") or ""
                name = basic.get("name") or ""
                if not realm or not name:
                    continue
                res = self.media_client.get_cached_media(realm, name)
                if res.render_path or res.avatar_path:
                    media_summary[char_key] = self._media_urls(realm, name, res)
                arm = self.media_client.get_cached_armory(realm, name)
                if arm and not arm.get("error"):
                    prof = arm.get("profile") or {}
                    mp = arm.get("mythicPlus") or {}
                    try:
                        armory_summary[char_key] = {
                            "level": int(prof.get("level") or 0),
                            "ilvlAvg": int(prof.get("ilvlAvg") or 0),
                            "ilvlEquipped": int(prof.get("ilvlEquipped") or 0),
                            "activeSpec": prof.get("activeSpec") or "",
                            "guild": prof.get("guild") or "",
                            "lastLogin": prof.get("lastLogin") or "",
                            "mplusRating": float(mp.get("rating") or 0),
                            "mplusColor": mp.get("color") or "",
                            "fetchedAt": arm.get("fetchedAt") or "",
                        }
                    except (TypeError, ValueError):
                        pass

            safe_cfg = {
                "region": self.config.get("region", "eu"),
                "blizzard_client_id": self.config.get("blizzard_client_id", ""),
                "has_secret": bool((self.config.get("blizzard_client_secret") or "").strip()),
                "saved_vars_path": self.config.get("saved_vars_path", ""),
            }
            return {
                "ok": not bool(self.last_error),
                "error": self.last_error,
                "lua_path": self.lua_path,
                "detected_files": self.detected_files,
                "db": self.db,
                "config": safe_cfg,
                "media_summary": media_summary,
                "armory_summary": armory_summary,
                "market": self.build_market_payload(),
            }

    def get_armory_data(self, realm: str, name: str, force_refresh: bool) -> dict[str, Any]:
        return self.media_client.fetch_armory(realm, name, force_refresh=force_refresh)

    def refresh_market(self, kind: str) -> dict[str, Any]:
        with self._market_refresh_lock:
            with self.lock:
                realms = self._collect_realm_names()
            err = ""
            if kind in ("token", "all"):
                res_t = self.media_client.fetch_wow_token(force=True)
                if res_t.get("error"):
                    err = str(res_t["error"])
            if kind in ("ah", "all"):
                res_a = self.media_client.fetch_ah_prices(realm_names=realms, force=True)
                if res_a.get("error"):
                    err = str(res_a["error"])
            payload = self.build_market_payload()
            if err:
                payload["error"] = err
            return payload

    def get_media_info(self, realm: str, name: str, force_refresh: bool) -> dict[str, Any]:
        with self.lock:
            client = self.media_client
        if force_refresh:
            res = client.fetch_media(realm, name, force_refresh=True)
            with self.lock:
                self.media_version += 1
        else:
            cached = client.get_cached_media(realm, name)
            if cached.render_path or cached.avatar_path:
                res = cached
            else:
                res = client.fetch_media(realm, name, force_refresh=False)
        with self.lock:
            return self._media_urls(realm, name, res)

    def get_image_path(self, realm: str, name: str, kind: str) -> Optional[str]:
        cached = self.media_client.get_cached_media(realm, name)
        target = cached.avatar_path if kind == "avatar" else cached.render_path
        if target and os.path.isfile(target):
            return target
        return None

    def start_fetch_all(self) -> bool:
        with self.lock:
            if self.fetch_all_state["running"]:
                return False
            chars = [
                (k, (v or {}).get("basic") or {})
                for k, v in (self.db.get("characters") or {}).items()
            ]
            self.fetch_all_state = {
                "running": True,
                "done": 0,
                "total": len(chars),
                "ok": 0,
                "current": "",
            }

        def worker() -> None:
            ok_count = 0
            try:
                has_blizz = self.media_client.has_blizzard_credentials()
                if has_blizz:
                    try:
                        self.media_client.fetch_wow_token(force=False)
                    except Exception:
                        pass
                for idx, (char_key, basic) in enumerate(chars, start=1):
                    with self.lock:
                        self.fetch_all_state["current"] = char_key
                    realm = basic.get("realm") or ""
                    name = basic.get("name") or ""
                    if realm and name:
                        try:
                            res = self.media_client.fetch_media(realm, name, force_refresh=False)
                            if has_blizz:
                                self.media_client.fetch_armory(realm, name, force_refresh=False)
                            if res.render_path or res.avatar_path:
                                ok_count += 1
                        except Exception:
                            pass
                    with self.lock:
                        self.fetch_all_state["done"] = idx
                        self.fetch_all_state["ok"] = ok_count
            finally:
                with self.lock:
                    self.media_version += 1
                    self.fetch_all_state["running"] = False
                    self.fetch_all_state["current"] = ""

        threading.Thread(target=worker, daemon=True).start()
        return True


def make_handler(app_state: AppState) -> type[BaseHTTPRequestHandler]:
    class ArmoryHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self) -> None:
            super().setup()
            try:
                self.request.settimeout(15.0)
            except Exception:
                pass

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_bytes(
            self,
            status: int,
            content_type: str,
            body: bytes,
            cache_control: str = "no-store, no-cache, must-revalidate",
        ) -> None:
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", cache_control)
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                pass

        def _send_json(self, status: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, "application/json; charset=utf-8", raw)

        def _read_json_body(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                return {}
            if length <= 0 or length > 2_000_000:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}

        def _serve_static(self, rel_path: str) -> None:
            target = (UI_DIR / rel_path.lstrip("/")).resolve()
            if UI_DIR.resolve() not in target.parents or not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Archivo no encontrado"})
                return
            ext = target.suffix.lower()
            ctype = STATIC_MIME_TYPES.get(ext)
            if not ctype:
                mime, _ = mimetypes.guess_type(str(target))
                if mime and (mime.startswith("text/") or mime == "application/javascript"):
                    ctype = f"{mime}; charset=utf-8"
                else:
                    ctype = mime or "application/octet-stream"
            self._send_bytes(HTTPStatus.OK, ctype, target.read_bytes())

        def do_GET(self) -> None:  # noqa: N802
            try:
                self._handle_get()
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Error interno: {exc}"})

        def _handle_get(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/":
                self._serve_static("index.html")
                return
            if path in ("/styles.css", "/app.js"):
                self._serve_static(path.lstrip("/"))
                return
            if path == "/api/data":
                self._send_json(HTTPStatus.OK, app_state.build_payload())
                return
            if path == "/api/artifacts":
                self._send_json(HTTPStatus.OK, app_state.build_artifacts_payload())
                return
            if path == "/api/artifact-img":
                fname = (qs.get("file") or [""])[0]
                raw = app_state.get_artifact_image_bytes(fname)
                if not raw:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Imagen de artefacto no encontrada"})
                    return
                self._send_bytes(
                    HTTPStatus.OK,
                    _detect_image_mime(raw),
                    raw,
                    cache_control="public, max-age=31536000, immutable",
                )
                return
            if path == "/api/media-info":
                realm = (qs.get("realm") or [""])[0]
                name = (qs.get("name") or [""])[0]
                refresh = (qs.get("refresh") or ["0"])[0] == "1"
                if not slugify_realm(realm) or not name.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Faltan parámetros realm/name válidos"})
                    return
                info = app_state.get_media_info(realm, name, refresh)
                self._send_json(HTTPStatus.OK, info)
                return
            if path == "/api/armory":
                realm = (qs.get("realm") or [""])[0]
                name = (qs.get("name") or [""])[0]
                refresh = (qs.get("refresh") or ["0"])[0] == "1"
                if not slugify_realm(realm) or not name.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Faltan parámetros realm/name válidos"})
                    return
                self._send_json(HTTPStatus.OK, app_state.get_armory_data(realm, name, refresh))
                return
            if path == "/api/item-icon":
                try:
                    media_id = int((qs.get("id") or ["0"])[0])
                except ValueError:
                    media_id = 0
                raw = app_state.media_client.get_item_icon_bytes(media_id)
                if not raw:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Icono no disponible"})
                    return
                self._send_bytes(
                    HTTPStatus.OK,
                    _detect_image_mime(raw),
                    raw,
                    cache_control="public, max-age=31536000, immutable",
                )
                return
            if path == "/api/market":
                self._send_json(HTTPStatus.OK, app_state.build_market_payload())
                return
            if path == "/api/image-file":
                realm = (qs.get("realm") or [""])[0]
                name = (qs.get("name") or [""])[0]
                kind = (qs.get("kind") or ["render"])[0]
                img_path = app_state.get_image_path(realm, name, kind)
                if not img_path:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Imagen no cacheada"})
                    return
                try:
                    raw = Path(img_path).read_bytes()
                except OSError:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Error leyendo imagen en caché"})
                    return
                self._send_bytes(
                    HTTPStatus.OK,
                    _detect_image_mime(raw),
                    raw,
                    cache_control="private, max-age=86400",
                )
                return
            if path == "/api/fetch-all-status":
                with app_state.lock:
                    st = dict(app_state.fetch_all_state)
                self._send_json(HTTPStatus.OK, st)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Ruta desconocida: {path}"})

        def do_POST(self) -> None:  # noqa: N802
            origin = self.headers.get("Origin")
            if origin and not origin.startswith(("http://127.0.0.1:", "http://localhost:")):
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Origen no permitido"})
                return
            try:
                self._handle_post()
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Error interno: {exc}"})

        def _handle_post(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/reload":
                with app_state.lock:
                    app_state.reload_lua()
                self._send_json(HTTPStatus.OK, app_state.build_payload())
                return

            if path == "/api/fetch-all":
                started = app_state.start_fetch_all()
                self._send_json(HTTPStatus.OK, {"started": started})
                return

            if path == "/api/market/refresh":
                body = self._read_json_body()
                kind = str(body.get("kind") or "all")
                if kind not in ("token", "ah", "all"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Tipo de mercado no válido"})
                    return
                res = app_state.refresh_market(kind)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/autodetect":
                files = find_saved_variables_files()
                self._send_json(HTTPStatus.OK, {"path": files[0] if files else "", "files": files})
                return

            if path == "/api/browse-lua":
                with app_state.lock:
                    win = app_state.window
                chosen = _browse_lua_dialog(win)
                self._send_json(HTTPStatus.OK, {"path": chosen})
                return

            if path == "/api/test-api":
                body = self._read_json_body()
                with app_state.lock:
                    test_cfg = {
                        "region": (body.get("region") or app_state.config.get("region", "eu")).strip() or "eu",
                        "blizzard_client_id": (body.get("blizzard_client_id") or "").strip(),
                        "blizzard_client_secret": app_state.resolve_secret(body),
                    }
                ok, msg = CharacterMediaClient(test_cfg).test_blizzard_credentials()
                self._send_json(HTTPStatus.OK, {"ok": ok, "message": msg})
                return

            if path == "/api/config":
                body = self._read_json_body()
                with app_state.lock:
                    new_cfg = {
                        "region": (body.get("region") or "eu").strip() or "eu",
                        "blizzard_client_id": (body.get("blizzard_client_id") or "").strip(),
                        "blizzard_client_secret": app_state.resolve_secret(body),
                        "saved_vars_path": (body.get("saved_vars_path") or "").strip(),
                    }
                    app_state.config = new_cfg
                    save_config(new_cfg)
                    app_state.media_client.update_config(new_cfg)
                    app_state.reload_lua()
                self._send_json(HTTPStatus.OK, app_state.build_payload())
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Ruta desconocida: {path}"})

    return ArmoryHandler


def _browse_lua_dialog(window: Any) -> str:
    if window is not None:
        try:
            import webview

            dialog_type = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or getattr(
                webview, "OPEN_DIALOG", 10
            )
            res = window.create_file_dialog(
                dialog_type,
                allow_multiple=False,
                file_types=("Lua SavedVariables (*.lua)", "Todos (*.*)"),
            )
            if res and len(res) > 0:
                return str(res[0])
            return ""
        except Exception:
            pass

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        chosen = filedialog.askopenfilename(
            title="Seleccionar WoWProgressTracker.lua",
            filetypes=[("Lua SavedVariables", "*.lua"), ("Todos los archivos", "*.*")],
        )
        root.destroy()
        return chosen or ""
    except Exception:
        return ""


def start_local_server(app_state: Optional[AppState] = None) -> tuple[ThreadingHTTPServer, AppState, str]:
    state = app_state or AppState()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    host, port = server.server_address
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state, f"http://{host}:{port}"


def main() -> None:
    server, state, base_url = start_local_server()
    try:
        import webview

        window = webview.create_window(
            "WoW Progress Tracker · Armory & Warband",
            url=base_url,
            width=1420,
            height=900,
            min_size=(1120, 720),
            background_color="#070a0f",
            text_select=True,
        )
        with state.lock:
            state.window = window
        icon_arg = str(ICON_PATH) if ICON_PATH.is_file() else None
        webview.start(icon=icon_arg)
    except (ImportError, RuntimeError):
        webbrowser.open(base_url)
        try:
            import ctypes as _ctypes

            _ctypes.windll.user32.MessageBoxW(
                0,
                f"Abierto en el navegador ({base_url}). Pulsa Aceptar para cerrar el servidor local cuando termines.",
                "WoW Progress Tracker",
                0x40,
            )
        except Exception:
            pass
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
