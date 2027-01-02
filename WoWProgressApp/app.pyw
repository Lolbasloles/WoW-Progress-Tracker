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

from blizzard_api import APP_DATA_DIR, CharacterMediaClient, MediaResult, load_config, save_config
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


def _detect_image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and b"WEBP" in data[:16]:
        return "image/webp"
    return "image/png"


class AppState:
    """Thread-safe application state shared between the HTTP API and WebView2 window."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.config: dict[str, str] = load_config()
        self.media_client = CharacterMediaClient(self.config)
        self.db: dict[str, Any] = {"account": {}, "characters": {}}
        self.lua_path: str = ""
        self.last_error: str = ""
        self.detected_files: list[str] = []
        self.media_version: int = int(time.time())
        self.window: Any = None
        self.artifact_catalog: dict[str, Any] = self._load_artifact_catalog()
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
        except Exception:
            return {"artifacts": []}

    def _find_artifact_url(self, fname: str) -> str:
        for art in self.artifact_catalog.get("artifacts") or []:
            for s in art.get("sets") or []:
                for t in s.get("tints") or []:
                    if t.get("imageFile") == fname and t.get("imageUrl"):
                        return str(t["imageUrl"])
        return ""

    def get_artifact_image_bytes(self, fname: str) -> Optional[bytes]:
        if not fname or "/" in fname or "\\" in fname or ".." in fname:
            return None
        ARTIFACT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        local_path = ARTIFACT_CACHE_DIR / fname
        if local_path.is_file() and local_path.stat().st_size > 0:
            return local_path.read_bytes()
        url = self._find_artifact_url(fname)
        if not url:
            return None
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "WoWProgressApp/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
            if data:
                local_path.write_bytes(data)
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

                        if has_exact_scan and sid:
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

                        if tidx <= 4 and not t.get("note"):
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
            if not self.config.get("saved_vars_path"):
                self.config["saved_vars_path"] = path
                save_config(self.config)
            self.last_error = ""
        except LuaParseError as exc:
            self.db = {"account": {}, "characters": {}}
            self.last_error = f"Error leyendo SavedVariables: {exc}"
        except Exception as exc:
            self.db = {"account": {}, "characters": {}}
            self.last_error = f"Error inesperado leyendo SavedVariables: {exc}"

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

    def build_payload(self) -> dict[str, Any]:
        with self.lock:
            chars = self.db.get("characters") or {}
            media_summary: dict[str, Any] = {}
            for char_key, cdata in chars.items():
                basic = (cdata or {}).get("basic") or {}
                realm = basic.get("realm") or ""
                name = basic.get("name") or ""
                if not realm or not name:
                    continue
                res = self.media_client.get_cached_media(realm, name)
                if res.render_path or res.avatar_path:
                    media_summary[char_key] = self._media_urls(realm, name, res)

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
            }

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
            for idx, (char_key, basic) in enumerate(chars, start=1):
                with self.lock:
                    self.fetch_all_state["current"] = char_key
                realm = basic.get("realm") or ""
                name = basic.get("name") or ""
                if realm and name:
                    res = self.media_client.fetch_media(realm, name, force_refresh=False)
                    if res.render_path or res.avatar_path:
                        ok_count += 1
                with self.lock:
                    self.fetch_all_state["done"] = idx
                    self.fetch_all_state["ok"] = ok_count
            with self.lock:
                self.media_version += 1
                self.fetch_all_state["running"] = False
                self.fetch_all_state["current"] = ""

        threading.Thread(target=worker, daemon=True).start()
        return True


def make_handler(app_state: AppState) -> type[BaseHTTPRequestHandler]:
    class ArmoryHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, "application/json; charset=utf-8", raw)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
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
            mime, _ = mimetypes.guess_type(str(target))
            ctype = f"{mime}; charset=utf-8" if mime and mime.startswith("text/") or mime == "application/javascript" else (mime or "application/octet-stream")
            self._send_bytes(HTTPStatus.OK, ctype, target.read_bytes())

        def do_GET(self) -> None:  # noqa: N802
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
                self._send_bytes(HTTPStatus.OK, _detect_image_mime(raw), raw)
                return
            if path == "/api/media-info":
                realm = (qs.get("realm") or [""])[0]
                name = (qs.get("name") or [""])[0]
                refresh = (qs.get("refresh") or ["0"])[0] == "1"
                if not realm or not name:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Faltan parámetros realm/name"})
                    return
                info = app_state.get_media_info(realm, name, refresh)
                self._send_json(HTTPStatus.OK, info)
                return
            if path == "/api/image-file":
                realm = (qs.get("realm") or [""])[0]
                name = (qs.get("name") or [""])[0]
                kind = (qs.get("kind") or ["render"])[0]
                img_path = app_state.get_image_path(realm, name, kind)
                if not img_path:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Imagen no cacheada"})
                    return
                raw = Path(img_path).read_bytes()
                self._send_bytes(HTTPStatus.OK, _detect_image_mime(raw), raw)
                return
            if path == "/api/fetch-all-status":
                with app_state.lock:
                    st = dict(app_state.fetch_all_state)
                self._send_json(HTTPStatus.OK, st)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Ruta desconocida: {path}"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/reload":
                with app_state.lock:
                    app_state.reload_lua()
                self._send_json(HTTPStatus.OK, app_state.build_payload())
                return

            if path == "/api/fetch-all":
                app_state.start_fetch_all()
                self._send_json(HTTPStatus.OK, {"started": True})
                return

            if path == "/api/autodetect":
                files = find_saved_variables_files()
                self._send_json(HTTPStatus.OK, {"path": files[0] if files else ""})
                return

            if path == "/api/browse-lua":
                chosen = _browse_lua_dialog(app_state.window)
                self._send_json(HTTPStatus.OK, {"path": chosen})
                return

            if path == "/api/test-api":
                body = self._read_json_body()
                with app_state.lock:
                    secret = (body.get("blizzard_client_secret") or "").strip()
                    if not secret:
                        secret = (app_state.config.get("blizzard_client_secret") or "").strip()
                    test_cfg = {
                        "region": (body.get("region") or app_state.config.get("region", "eu")).strip() or "eu",
                        "blizzard_client_id": (body.get("blizzard_client_id") or "").strip(),
                        "blizzard_client_secret": secret,
                    }
                ok, msg = CharacterMediaClient(test_cfg).test_blizzard_credentials()
                self._send_json(HTTPStatus.OK, {"ok": ok, "message": msg})
                return

            if path == "/api/config":
                body = self._read_json_body()
                with app_state.lock:
                    secret = (body.get("blizzard_client_secret") or "").strip()
                    if not secret:
                        secret = (app_state.config.get("blizzard_client_secret") or "").strip()
                    new_cfg = {
                        "region": (body.get("region") or "eu").strip() or "eu",
                        "blizzard_client_id": (body.get("blizzard_client_id") or "").strip(),
                        "blizzard_client_secret": secret,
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
            width=1380,
            height=880,
            min_size=(1120, 720),
            background_color="#070a0f",
            text_select=True,
        )
        state.window = window
        icon_arg = str(ICON_PATH) if ICON_PATH.is_file() else None
        webview.start(icon=icon_arg)
    except Exception:
        webbrowser.open(base_url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
