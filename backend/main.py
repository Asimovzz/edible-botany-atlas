import asyncio
import hashlib
import io
import json
import logging
import mimetypes
import os
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .credentials import CredentialStore
from .recognition import QwenRecognition


# Some Windows installations have no WebP entry in the system MIME registry.
mimetypes.add_type("image/webp", ".webp")

ROOT = Path(__file__).resolve().parents[1]
COOKIE = "botany_session"
MAX_FILE = 12 * 1024 * 1024
MAX_PIXELS = 60_000_000
DRAFT_LIFETIME = 24 * 60 * 60
SWEEP_INTERVAL = 60 * 60
logger = logging.getLogger(__name__)

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS sessions (owner TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS favorites (
    owner TEXT NOT NULL REFERENCES sessions, slug TEXT NOT NULL, PRIMARY KEY(owner, slug)
);
CREATE TABLE IF NOT EXISTS photos (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES sessions,
    request_id TEXT NOT NULL, mode TEXT NOT NULL, digest TEXT NOT NULL, prediction TEXT,
    touched_at INTEGER, UNIQUE(owner, request_id)
);
CREATE TABLE IF NOT EXISTS observations (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES sessions,
    photo_id TEXT UNIQUE NOT NULL REFERENCES photos, name TEXT NOT NULL,
    slug TEXT, note TEXT NOT NULL, shared INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS revisions (
    observation_id TEXT NOT NULL REFERENCES observations,
    previous_name TEXT NOT NULL, previous_slug TEXT, previous_note TEXT NOT NULL,
    changed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS observations_owner ON observations(owner, created_at DESC);
CREATE INDEX IF NOT EXISTS observations_shared ON observations(shared, created_at DESC);
"""


@contextmanager
def database(directory):
    connection = sqlite3.connect(directory / "botany.sqlite3", timeout=15)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_photos(directory):
    with database(directory) as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        if "touched_at" not in {r["name"] for r in db.execute("PRAGMA table_info(photos)")}:
            db.execute("ALTER TABLE photos ADD COLUMN touched_at INTEGER")
        # Existing photos have no reliable upload time. Give them a full grace period.
        db.execute("UPDATE photos SET touched_at=? WHERE touched_at IS NULL", (int(time.time()),))
        db.execute("CREATE INDEX IF NOT EXISTS photos_touched ON photos(touched_at)")


def remove_draft(directory, photo_id, *, owner=None, cutoff=None):
    if not re.fullmatch(r"[0-9a-f]{32}", photo_id):
        return False
    with database(directory) as db:
        # The owner discards a draft, or the sweeper rechecks its age under the write lock.
        # Keep the row on a failed unlink so the next sweep can retry.
        deleted = db.execute(
            "DELETE FROM photos WHERE id=? AND (owner=? OR touched_at<=?) "
            "AND NOT EXISTS (SELECT 1 FROM observations WHERE photo_id=photos.id)",
            (photo_id, owner, cutoff),
        )
        if not deleted.rowcount:
            if owner and db.execute("SELECT 1 FROM photos WHERE id=? AND owner=?", (photo_id, owner)).fetchone():
                raise HTTPException(409, "这张照片已存入标本册。")
            return False
        (directory / "photos" / f"{photo_id}.jpg").unlink(missing_ok=True)
        return True


def clean_expired_drafts(directory):
    cutoff = int(time.time()) - DRAFT_LIFETIME
    with database(directory) as db:
        expired = db.execute(
            "SELECT id FROM photos WHERE touched_at<=? "
            "AND NOT EXISTS (SELECT 1 FROM observations WHERE photo_id=photos.id)", (cutoff,)
        ).fetchall()
    for row in expired:
        try:
            remove_draft(directory, row["id"], cutoff=cutoff)
        except OSError:
            logger.warning("暂时无法清理一张过期照片，下次将重试。")


async def sweep_drafts(directory):
    while True:
        await asyncio.sleep(SWEEP_INTERVAL)
        try:
            await run_in_threadpool(clean_expired_drafts, directory)
        except sqlite3.Error:
            logger.warning("暂时无法检查过期照片，下次将重试。")


def create_jpeg(raw):
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.width * source.height > MAX_PIXELS:
                raise HTTPException(413, "照片分辨率过大，请缩小后重试。")
            if source.format not in {"JPEG", "PNG", "WEBP", "GIF", "BMP", "AVIF", "HEIF"}:
                raise HTTPException(415, "请选择 JPG、PNG 或 WebP 等照片格式。")
            photo = ImageOps.exif_transpose(source)
            photo.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            if "A" in photo.getbands() or "transparency" in photo.info:
                rgba = photo.convert("RGBA")
                background = Image.new("RGB", rgba.size, "white")
                background.paste(rgba, mask=rgba.getchannel("A"))
                photo = background
            out = io.BytesIO()
            photo.convert("RGB").save(out, format="JPEG", quality=84)
            return out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError, UnidentifiedImageError):
        raise HTTPException(415, "无法读取这张照片，请改用 JPG 或 PNG。") from None


def observation_dict(row):
    return {
        "id": row["id"], "name": row["name"], "slug": row["slug"],
        "note": row["note"], "shared": bool(row["shared"]),
        "photo_url": f"/api/photos/{row['photo_id']}", "created_at": row["created_at"],
    }


def cookie_owner(request):
    token = request.cookies.get(COOKIE, "")
    return hashlib.sha256(token.encode()).hexdigest() if 0 < len(token) <= 128 else None


class ObservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    photo_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    slug: str | None = Field(default=None, max_length=100)
    note: str = Field(default="", max_length=2000)


class ObservationEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    slug: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=2000)
    shared: bool | None = None


def create_app(data_dir=None, content_file=None, dist_dir=None, *, setup_port=None, phone_url=None):
    directory = Path(data_dir or os.getenv("BOTANY_DATA_DIR", ROOT / "data")).resolve()
    photos_dir = directory / "photos"
    cards_path = Path(content_file or ROOT / "content" / "plants.json")
    dist = Path(dist_dir or ROOT / "frontend" / "dist").resolve()

    @asynccontextmanager
    async def lifespan(app):
        photos_dir.mkdir(parents=True, exist_ok=True)
        initialize_photos(directory)
        await run_in_threadpool(clean_expired_drafts, directory)
        cards = json.loads(cards_path.read_text(encoding="utf-8-sig"))
        app.state.cards = cards
        app.state.by_id = {card["id"]: card for card in cards}
        app.state.request_locks = [asyncio.Lock() for _ in range(64)]
        async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5)) as client:
            app.state.credentials = CredentialStore(directory)
            app.state.recognizer = QwenRecognition(client, api_key=app.state.credentials.load())
            sweeper = asyncio.create_task(sweep_drafts(directory))
            try:
                yield
            finally:
                sweeper.cancel()
                with suppress(asyncio.CancelledError):
                    await sweeper

    app = FastAPI(title="舌尖上的植物学", lifespan=lifespan)
    campus_network = os.getenv("BOTANY_CAMPUS_NETWORK")
    if campus_network:
        from .campus import install_campus
        install_campus(app, campus_network, os.environ["BOTANY_CAMPUS_HOST"])

    @app.middleware("http")
    async def api_headers(request, call_next):
        private_api = request.url.path.startswith("/api/")
        if private_api and request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "请直接打开本应用后再提交。"}, status_code=403)
            length = request.headers.get("content-length", "")
            if length.isdigit() and int(length) > MAX_FILE + 128 * 1024:
                return JSONResponse({"detail": "照片过大，请选择小于 12 MB 的文件。"}, status_code=413)
        response = await call_next(request)
        if private_api:
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    if setup_port:
        from .local_setup import install_setup
        install_setup(app, setup_port, phone_url)

    def session(request: Request, response: Response):
        owner = cookie_owner(request)
        with database(directory) as db:
            if owner and db.execute("SELECT 1 FROM sessions WHERE owner=?", (owner,)).fetchone():
                return owner
            token = secrets.token_urlsafe(32)
            owner = hashlib.sha256(token.encode()).hexdigest()
            db.execute("INSERT INTO sessions(owner) VALUES (?)", (owner,))
        response.set_cookie(COOKIE, token, max_age=365 * 24 * 3600, httponly=True,
                            samesite="lax", secure=request.url.scheme == "https")
        return owner

    def validate_slug(slug):
        if slug is not None and slug not in app.state.by_id:
            raise HTTPException(422, "课程图鉴中没有该条目。")

    @app.get("/api/plants")
    def list_plants():
        return app.state.cards

    @app.get("/api/me")
    def me(owner: str = Depends(session)):
        with database(directory) as db:
            favorites = db.execute("SELECT slug FROM favorites WHERE owner=? ORDER BY rowid DESC",
                                   (owner,)).fetchall()
            observations = db.execute(
                "SELECT * FROM observations WHERE owner=? ORDER BY created_at DESC, rowid DESC", (owner,)
            ).fetchall()
        result = {"favorites": [r["slug"] for r in favorites],
                  "observations": [observation_dict(r) for r in observations]}
        if campus_network and not app.state.recognizer.key:
            result["manual_only"] = True
        return result

    @app.put("/api/favorites/{slug}")
    def favorite(slug: str, owner: str = Depends(session)):
        validate_slug(slug)
        with database(directory) as db:
            db.execute("INSERT OR IGNORE INTO favorites VALUES (?,?)", (owner, slug))
        return {"slug": slug, "favorite": True}

    @app.delete("/api/favorites/{slug}")
    def unfavorite(slug: str, owner: str = Depends(session)):
        with database(directory) as db:
            db.execute("DELETE FROM favorites WHERE owner=? AND slug=?", (owner, slug))
        return {"slug": slug, "favorite": False}

    @app.post("/api/identify")
    async def identify(
        file: Annotated[UploadFile, File()],
        request_id: Annotated[str, Form(min_length=1, max_length=96)],
        mode: Annotated[Literal["auto", "plant", "food", "manual"], Form()] = "auto",
        owner: str = Depends(session),
    ):
        mode = "manual" if mode == "manual" else "auto"
        raw = await file.read(MAX_FILE + 1)
        if len(raw) > MAX_FILE:
            raise HTTPException(413, "照片过大，请选择小于 12 MB 的文件。")
        digest = hashlib.sha256(raw).hexdigest()
        # Serialize retries of the same request while allowing unrelated users to upload.
        lock_key = hash((owner, request_id)) % len(app.state.request_locks)
        async with app.state.request_locks[lock_key]:
            with database(directory) as db:
                db.execute("BEGIN IMMEDIATE")
                saved = db.execute("SELECT * FROM photos WHERE owner=? AND request_id=?",
                                   (owner, request_id)).fetchone()
                if saved:
                    if (saved["mode"] == "manual") != (mode == "manual") or saved["digest"] != digest:
                        raise HTTPException(409, "此请求已用于另一张照片或另一种识别方式。")
                    db.execute("UPDATE photos SET touched_at=? WHERE id=?", (int(time.time()), saved["id"]))
            if saved and saved["prediction"]:
                previous = json.loads(saved["prediction"])
                if previous["status"] not in {"error", "unavailable"}:
                    return {"photo_id": saved["id"], **previous}
            if saved:
                photo_id = saved["id"]
                try:
                    image_bytes = (photos_dir / f"{photo_id}.jpg").read_bytes()
                except FileNotFoundError:
                    raise HTTPException(404, "照片已失效，请重新选择。") from None
            else:
                image_bytes = await run_in_threadpool(create_jpeg, raw)
                photo_id = uuid.uuid4().hex
                path = photos_dir / f"{photo_id}.jpg"
                try:
                    path.write_bytes(image_bytes)
                    with database(directory) as db:
                        db.execute("INSERT INTO photos(id,owner,request_id,mode,digest,touched_at) VALUES (?,?,?,?,?,?)",
                                   (photo_id, owner, request_id, mode, digest, int(time.time())))
                except Exception:
                    path.unlink(missing_ok=True)
                    raise
            if mode == "manual":
                prediction = {"status": "manual", "message": "照片已暂存，可以填写植物名称和观察笔记。", "candidates": []}
            else:
                prediction = await app.state.recognizer.identify(image_bytes, mode, app.state.cards)
            with database(directory) as db:
                updated = db.execute("UPDATE photos SET prediction=?,touched_at=? WHERE id=?",
                                     (json.dumps(prediction, ensure_ascii=False), int(time.time()), photo_id))
                if not updated.rowcount:
                    raise HTTPException(404, "照片已失效，请重新选择。")
            return {"photo_id": photo_id, **prediction}

    @app.delete("/api/photos/{photo_id}", status_code=204)
    def discard_photo(photo_id: str, request: Request):
        owner = cookie_owner(request)
        try:
            if not owner or not remove_draft(directory, photo_id, owner=owner):
                raise HTTPException(404, "找不到这张照片。")
        except OSError:
            raise HTTPException(503, "照片暂时无法清理，请稍后重试。") from None
        return Response(status_code=204)

    @app.post("/api/observations")
    def save_observation(body: ObservationCreate, owner: str = Depends(session)):
        validate_slug(body.slug)
        with database(directory) as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM photos WHERE id=? AND owner=?",
                              (body.photo_id, owner)).fetchone():
                raise HTTPException(404, "照片已失效，请重新选择。")
            db.execute(
                "INSERT INTO observations(id, owner, photo_id, name, slug, note) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(photo_id) DO NOTHING",
                (uuid.uuid4().hex, owner, body.photo_id, body.name, body.slug, body.note),
            )
            row = db.execute("SELECT * FROM observations WHERE photo_id=?", (body.photo_id,)).fetchone()
        return observation_dict(row)

    @app.patch("/api/observations/{observation_id}")
    def edit_observation(observation_id: str, body: ObservationEdit, owner: str = Depends(session)):
        changes = body.model_dump(exclude_unset=True)
        validate_slug(changes.get("slug"))
        if any(value is None and key != "slug" for key, value in changes.items()):
            raise HTTPException(422, "名称、笔记和分享状态需要有效的值。")
        with database(directory) as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT * FROM observations WHERE id=? AND owner=?",
                                  (observation_id, owner)).fetchone()
            if not previous:
                raise HTTPException(404, "找不到这条观察记录。")
            if any(key in changes and changes[key] != previous[key] for key in ("name", "slug", "note")):
                db.execute(
                    "INSERT INTO revisions(observation_id,previous_name,previous_slug,previous_note) VALUES (?,?,?,?)",
                    (observation_id, previous["name"], previous["slug"], previous["note"]),
                )
            if changes:
                assignments = ", ".join(f"{key}=?" for key in changes)
                db.execute(f"UPDATE observations SET {assignments} WHERE id=? AND owner=?",
                           (*changes.values(), observation_id, owner))
            row = db.execute("SELECT * FROM observations WHERE id=? AND owner=?",
                             (observation_id, owner)).fetchone()
        return observation_dict(row)

    @app.delete("/api/observations/{observation_id}", status_code=204)
    def delete_observation(observation_id: str, request: Request):
        owner = cookie_owner(request)
        try:
            with database(directory) as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT o.photo_id FROM observations o JOIN photos p ON p.id=o.photo_id "
                    "WHERE o.id=? AND o.owner=? AND p.owner=o.owner", (observation_id, owner)
                ).fetchone()
                if not row or not re.fullmatch(r"[0-9a-f]{32}", row["photo_id"]):
                    raise HTTPException(404, "找不到这份标本。")
                db.execute("DELETE FROM revisions WHERE observation_id=?", (observation_id,))
                db.execute("DELETE FROM observations WHERE id=? AND owner=?", (observation_id, owner))
                db.execute("DELETE FROM photos WHERE id=? AND owner=?", (row["photo_id"], owner))
                # A locked photo must roll back the record and its sharing state as well.
                (photos_dir / f"{row['photo_id']}.jpg").unlink(missing_ok=True)
        except (OSError, sqlite3.OperationalError):
            raise HTTPException(503, "暂时无法删除标本，请稍后重试。") from None
        return Response(status_code=204)

    @app.get("/api/observations/{observation_id}/history")
    def observation_history(observation_id: str, owner: str = Depends(session)):
        with database(directory) as db:
            photo = db.execute(
                "SELECT p.prediction FROM observations o JOIN photos p ON o.photo_id=p.id "
                "WHERE o.id=? AND o.owner=?", (observation_id, owner),
            ).fetchone()
            if not photo:
                raise HTTPException(404, "找不到这条观察记录。")
            revisions = db.execute(
                "SELECT previous_name,previous_slug,previous_note,changed_at FROM revisions "
                "WHERE observation_id=? ORDER BY rowid DESC", (observation_id,),
            ).fetchall()
        return {"prediction": json.loads(photo["prediction"]) if photo["prediction"] else None,
                "revisions": [dict(row) for row in revisions]}

    @app.get("/api/photos/{photo_id}")
    def get_photo(photo_id: str, request: Request):
        with database(directory) as db:
            row = db.execute(
                "SELECT p.id FROM photos p LEFT JOIN observations o ON o.photo_id=p.id "
                "WHERE p.id=? AND (p.owner=? OR o.shared=1)", (photo_id, cookie_owner(request))
            ).fetchone()
        if not row:
            raise HTTPException(404, "找不到这张照片。")
        return FileResponse(photos_dir / f"{row['id']}.jpg", media_type="image/jpeg")

    @app.get("/api/gallery")
    def gallery():
        with database(directory) as db:
            rows = db.execute("SELECT * FROM observations WHERE shared=1 ORDER BY created_at DESC, rowid DESC").fetchall()
        return [observation_dict(r) for r in rows]

    @app.get("/api/shared/{observation_id}")
    def shared(observation_id: str):
        with database(directory) as db:
            row = db.execute("SELECT * FROM observations WHERE id=? AND shared=1", (observation_id,)).fetchone()
        if not row:
            raise HTTPException(404, "这条观察尚未公开，或分享已撤回。")
        return observation_dict(row)

    @app.get("/api/{path:path}", include_in_schema=False)
    def unknown_api(path: str):
        raise HTTPException(404, "未找到该接口。")

    # Let client-side routes open directly, including links copied from the exhibition.
    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str, request: Request):
        if not (dist / "index.html").is_file():
            raise HTTPException(503, "前端尚未构建，请先运行前端构建命令。")
        assets = StaticFiles(directory=dist)
        full_path, stat = await run_in_threadpool(assets.lookup_path, path)
        if stat and Path(full_path).is_file():
            return await assets.get_response(path, request.scope)
        if Path(path).suffix:
            raise HTTPException(404, "未找到文件。")
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
