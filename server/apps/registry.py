"""Validate app packages and store installed apps on a Luna server."""

import io
import json
import re
import sqlite3
import zipfile
from contextlib import closing

from server.config import DATA_DIR

MAX_PACKAGE = 2 * 1024 * 1024
APP_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _open_registry():
    connection = sqlite3.connect(DATA_DIR / "imported-apps.sqlite3")
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS apps ("
            "id TEXT PRIMARY KEY, manifest TEXT NOT NULL, html TEXT NOT NULL)"
        )
    except Exception:
        connection.close()
        raise
    return connection


def read_package(package: bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            entries = archive.infolist()
            if len(entries) > 16 or sum(entry.file_size for entry in entries) > MAX_PACKAGE:
                raise ValueError("The unpacked app must be under 2 MB.")
            manifests = [entry for entry in entries if entry.filename.endswith("/app.json")
                         or entry.filename == "app.json"]
            if len(manifests) != 1:
                raise ValueError("Include exactly one app.json file.")
            prefix = manifests[0].filename.removesuffix("app.json")
            if len({entry.filename for entry in entries}) != len(entries):
                raise ValueError("The ZIP contains duplicate file names.")
            manifest = json.loads(archive.read(manifests[0]).decode("utf-8-sig"))
            html = archive.read(prefix + "index.html").decode("utf-8-sig")
    except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, UnicodeError) as exc:
        raise ValueError("Choose a readable ZIP containing app.json and index.html.") from exc

    return validate_app(manifest, html)


def validate_app(manifest, html):
    if not isinstance(manifest, dict):
        raise ValueError("app.json must contain a JSON object.")
    fields = {"id": 64, "name": 80, "description": 200, "version": 32}
    for field, limit in fields.items():
        value = manifest.get(field)
        if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
            raise ValueError(f"app.json needs a {field} between 1 and {limit} characters.")
    metadata = {field: manifest[field].strip() for field in fields}
    if not APP_ID.fullmatch(metadata["id"]):
        raise ValueError("Use lowercase letters, numbers, and hyphens for the app ID.")
    if not isinstance(html, str) or not html.strip():
        raise ValueError("The app needs an index.html page.")
    try:
        size = len(html.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ValueError("The app page must be valid UTF-8.") from exc
    if size > MAX_PACKAGE:
        raise ValueError("The app page must be under 2 MB.")
    return metadata, html


def save_app(metadata, html, *, allow_existing=False):
    metadata, html = validate_app(metadata, html)
    record = (metadata["id"], json.dumps(metadata), html)
    with closing(_open_registry()) as connection, connection:
        try:
            connection.execute("INSERT INTO apps (id, manifest, html) VALUES (?, ?, ?)", record)
        except sqlite3.IntegrityError:
            if not allow_existing:
                raise
            existing = connection.execute(
                "SELECT id, manifest, html FROM apps WHERE id = ?", (metadata["id"],)
            ).fetchone()
            if existing != record:
                raise
    return metadata


def list_apps():
    with closing(_open_registry()) as connection:
        rows = connection.execute("SELECT manifest FROM apps ORDER BY id").fetchall()
    return [json.loads(row[0]) for row in rows]


def get_app_html(app_id):
    with closing(_open_registry()) as connection:
        row = connection.execute("SELECT html FROM apps WHERE id = ?", (app_id,)).fetchone()
    return row[0] if row else None


def remove_app(app_id):
    with closing(_open_registry()) as connection, connection:
        connection.execute("DELETE FROM apps WHERE id = ?", (app_id,))
