"""Safe media, Anki package and PDF ingestion helpers.

All user files stay server-side. The helpers deliberately avoid loading Anki
code or rendering arbitrary HTML/templates from imported packages.
"""

import csv
import hashlib
import io
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException, UploadFile
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Asset, ImportJob, PdfDocument

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_ASSET_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 400
MAX_IMPORT_CARDS = 5000
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
AUDIO_TYPES = {"audio/mpeg", "audio/mp4", "audio/ogg", "audio/wav", "audio/x-wav"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def data_dir(name: str) -> Path:
    path = Path(os.getenv(name, {"MEDIA_DIR": "/media", "PDF_DIR": "/pdfs", "IMPORT_DIR": "/data/imports"}[name]))
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_filename(name: str) -> str:
    clean = re.sub(r"[^\w.() -]", "_", Path(name or "upload").name, flags=re.UNICODE).strip(" .")
    return clean[:180] or "upload"


def file_type(name: str, sample: bytes = b"") -> str:
    guessed = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if sample.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if sample.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if sample.startswith(b"RIFF") and sample[8:12] == b"WEBP":
        return "image/webp"
    if sample.startswith((b"ID3", b"\xff\xfb", b"\xff\xf3")):
        return "audio/mpeg"
    if sample.startswith(b"OggS"):
        return "audio/ogg"
    if sample.startswith(b"RIFF") and sample[8:12] == b"WAVE":
        return "audio/wav"
    return guessed


async def read_upload(upload: UploadFile, maximum: int = MAX_UPLOAD_BYTES) -> tuple[bytes, str, str]:
    data = await upload.read(maximum + 1)
    if len(data) > maximum:
        raise HTTPException(status_code=413, detail=f"Dosya sınırı {maximum // (1024 * 1024)} MB")
    if not data:
        raise HTTPException(status_code=422, detail="Boş dosya yüklenemez")
    filename = safe_filename(upload.filename or "upload")
    return data, filename, hashlib.sha256(data).hexdigest()


def save_asset(db: Session, owner_id: str, filename: str, data: bytes) -> Asset:
    if len(data) > MAX_ASSET_BYTES:
        raise HTTPException(status_code=413, detail="Medya dosyası 20 MB'dan büyük olamaz")
    mime_type = file_type(filename, data[:32])
    if mime_type not in IMAGE_TYPES | AUDIO_TYPES:
        raise HTTPException(status_code=415, detail="Yalnızca JPEG, PNG, WebP, GIF, MP3, M4A, OGG veya WAV desteklenir")
    checksum = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Asset).where(Asset.owner_id == owner_id, Asset.checksum == checksum))
    if existing:
        return existing
    extension = Path(filename).suffix.lower() or mimetypes.guess_extension(mime_type) or ""
    storage_name = f"{checksum}{extension}"
    target = data_dir("MEDIA_DIR") / storage_name
    if not target.exists():
        target.write_bytes(data)
    asset = Asset(
        id=str(uuid.uuid4()), owner_id=owner_id, filename=filename, storage_name=storage_name,
        checksum=checksum, mime_type=mime_type, size_bytes=len(data),
    )
    db.add(asset)
    db.flush()
    return asset


def asset_path(asset: Asset) -> Path:
    return data_dir("MEDIA_DIR") / asset.storage_name


def media_markdown(value: str, asset_ids: dict[str, str]) -> str:
    """Convert common Anki media references into safe application markdown."""
    def image(match: re.Match[str]) -> str:
        filename = Path(match.group(1)).name
        asset_id = asset_ids.get(filename)
        return f"![{filename}](media://{asset_id})" if asset_id else ""

    def sound(match: re.Match[str]) -> str:
        filename = Path(match.group(1)).name
        asset_id = asset_ids.get(filename)
        return f"[sound:media://{asset_id}]" if asset_id else ""

    value = re.sub(r'<img[^>]+src=["\']([^"\']+)["\'][^>]*>', image, value, flags=re.IGNORECASE)
    return re.sub(r"\[sound:([^\]]+)\]", sound, value, flags=re.IGNORECASE)


def csv_candidates(data: bytes) -> dict[str, Any]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(status_code=422, detail="CSV UTF-8 olarak kaydedilmelidir") from error
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    usable = [[cell.strip() for cell in row] for row in rows if any(cell.strip() for cell in row)]
    labels = [item.casefold() for item in usable[0]] if usable else []
    front_names, back_names = {"front", "question", "soru", "ön", "on"}, {"back", "answer", "cevap", "arka"}
    front_index = next((index for index, label in enumerate(labels) if label in front_names), 0)
    back_index = next((index for index, label in enumerate(labels) if label in back_names), 1)
    has_header = bool(labels) and (labels[front_index] in front_names or (back_index < len(labels) and labels[back_index] in back_names))
    data_rows = usable[1:] if has_header else usable
    cards = [
        {"front": row[front_index] if front_index < len(row) else "", "back": row[back_index] if back_index < len(row) else "", "raw": row}
        for row in data_rows[:MAX_IMPORT_CARDS]
        if len(row) > max(front_index, back_index)
    ]
    return {
        "delimiter": dialect.delimiter,
        "columns": max((len(row) for row in usable), default=0),
        "cards": cards,
        "total_rows": len(data_rows),
    }


def _safe_zip_names(archive: zipfile.ZipFile) -> list[str]:
    names = archive.namelist()
    if len(names) > 10000 or sum(item.file_size for item in archive.infolist()) > MAX_UPLOAD_BYTES * 5:
        raise HTTPException(status_code=422, detail="Paket çok fazla veya çok büyük dosya içeriyor")
    if any(Path(name).is_absolute() or ".." in Path(name).parts for name in names):
        raise HTTPException(status_code=422, detail="Paket güvenli olmayan dosya yolu içeriyor")
    return names


def apkg_candidates(path: Path) -> dict[str, Any]:
    if not zipfile.is_zipfile(path):
        raise HTTPException(status_code=422, detail="Geçerli bir .apkg paketi değil")
    with zipfile.ZipFile(path) as archive:
        names = _safe_zip_names(archive)
        collection = next((name for name in names if Path(name).name in {"collection.anki2", "collection.anki21"}), None)
        if not collection:
            raise HTTPException(status_code=422, detail="Paket Anki koleksiyon veritabanı içermiyor")
        with tempfile.TemporaryDirectory(prefix="apkg-") as temp_dir:
            database_path = Path(temp_dir) / "collection.sqlite"
            database_path.write_bytes(archive.read(collection))
            connection = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
            connection.row_factory = sqlite3.Row
            try:
                col = connection.execute("SELECT models, decks, crt FROM col LIMIT 1").fetchone()
                notes = {row["id"]: row for row in connection.execute("SELECT id, mid, flds FROM notes")}
                cards = list(connection.execute("SELECT id, nid, did, ord, type, queue, due, ivl, reps, lapses FROM cards"))
            except sqlite3.DatabaseError as error:
                raise HTTPException(status_code=422, detail="Bu yeni Anki paket biçimi henüz desteklenmiyor") from error
            finally:
                connection.close()
        models = json.loads(col["models"] or "{}") if col else {}
        decks = json.loads(col["decks"] or "{}") if col else {}
        collection_created = datetime.fromtimestamp((col["crt"] or 0), timezone.utc) if col else utcnow()
        candidates: list[dict[str, Any]] = []
        skipped = 0
        for card in cards[:MAX_IMPORT_CARDS]:
            note = notes.get(card["nid"])
            model = models.get(str(note["mid"])) if note else None
            fields = (note["flds"].split("\x1f") if note else [])
            if not model or len(fields) < 2:
                skipped += 1
                continue
            front, back = fields[0], fields[1]
            model_name = (model.get("name") or "").lower()
            if int(card["ord"]) > 0 and "revers" in model_name:
                front, back = back, front
            state = "review" if int(card["type"]) == 2 else "learning" if int(card["type"]) in {1, 3} else "new"
            if state == "review":
                due_at = (collection_created + timedelta(days=max(0, int(card["due"])))).isoformat()
            elif int(card["due"]) > 1_000_000_000:
                due_at = datetime.fromtimestamp(int(card["due"]) / (1000 if int(card["due"]) > 10_000_000_000 else 1), timezone.utc).isoformat()
            else:
                due_at = utcnow().isoformat()
            deck = decks.get(str(card["did"]), {}).get("name", "İçe Aktarılan Deste")
            candidates.append({
                "front": front, "back": back, "deck": deck, "state": state, "due_at": due_at,
                "interval_days": float(card["ivl"] or 0), "reps": int(card["reps"] or 0),
                "lapses": int(card["lapses"] or 0), "source_key": f"anki:{card['id']}",
            })
        media_map: dict[str, str] = {}
        if "media" in names:
            try:
                media_map = {Path(value).name: key for key, value in json.loads(archive.read("media")).items()}
            except (json.JSONDecodeError, UnicodeDecodeError):
                media_map = {}
    return {"cards": candidates, "skipped": skipped, "media": media_map, "collection_created": collection_created.isoformat()}


def extract_pdf_pages(path: Path) -> list[dict[str, Any]]:
    try:
        reader = PdfReader(path)
    except Exception as error:
        raise HTTPException(status_code=422, detail="PDF okunamadı") from error
    if reader.is_encrypted:
        raise HTTPException(status_code=422, detail="Şifreli PDF desteklenmiyor")
    if len(reader.pages) > MAX_PDF_PAGES:
        raise HTTPException(status_code=413, detail=f"PDF en fazla {MAX_PDF_PAGES} sayfa olabilir")
    pages: list[dict[str, Any]] = []
    for number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        pages.append({"page": number, "text": text, "ocr_needed": len(text) < 80})
    return pages


def ocr_page(pdf_path: Path, page: int) -> str:
    """Best-effort OCR. A missing local OCR binary leaves the page empty."""
    with tempfile.TemporaryDirectory(prefix="pdf-ocr-") as temp_dir:
        prefix = Path(temp_dir) / "page"
        try:
            subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-png", str(pdf_path), str(prefix)], check=True, capture_output=True, timeout=90)
            image = next(Path(temp_dir).glob("page-*.png"))
            result = subprocess.run(["tesseract", str(image), "stdout", "-l", "eng+tur+chi_sim+jpn+kor"], check=True, capture_output=True, text=True, timeout=90)
            return result.stdout.strip()
        except (FileNotFoundError, StopIteration, subprocess.SubprocessError):
            return ""


def fallback_cards(pages: list[dict[str, Any]], maximum: int = 30) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for page in pages:
        sentences = re.split(r"(?<=[.!?。！？])\s+", page["text"])
        for sentence in sentences:
            sentence = sentence.strip()
            words = sentence.split()
            if len(words) < 8:
                continue
            heading = " ".join(words[: min(8, len(words))]).rstrip(".,:;")
            cards.append({"front": f"Bu ifadeyi açıkla: {heading}", "back": sentence, "source_page": page["page"], "source_excerpt": sentence[:280]})
            if len(cards) >= maximum:
                return cards
    return cards


def generate_cards(pages: list[dict[str, Any]], maximum: int = 30) -> list[dict[str, Any]]:
    source = "\n\n".join(f"[Sayfa {item['page']}]\n{item['text'][:5000]}" for item in pages if item["text"])[:50000]
    if not source:
        return []
    provider = os.getenv("LLM_PROVIDER", "openai").lower()
    prompt = (
        "Sadece aşağıdaki PDF kaynak metnine dayanarak Türkçe flashcard üret. "
        "Her kart tek kavram içersin, kaynakta olmayan bilgi ekleme. "
        "Yalnız JSON döndür: {\"cards\":[{\"front\":str,\"back\":str,\"source_page\":int,\"source_excerpt\":str}]}. "
        f"En fazla {maximum} kart üret.\n\n{source}"
    )
    try:
        if provider == "ollama":
            response = httpx.post(os.getenv("OLLAMA_BASE_URL", "http://ollama:11434") + "/api/generate", json={"model": os.getenv("OLLAMA_MODEL", "qwen2.5:7b"), "prompt": prompt, "format": "json", "stream": False}, timeout=180)
            payload = json.loads(response.raise_for_status().json()["response"])
        elif os.getenv("OPENAI_API_KEY"):
            from openai import OpenAI
            client = OpenAI()
            response = client.responses.create(model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), input=prompt)
            payload = json.loads(response.output_text)
        else:
            return fallback_cards(pages, maximum)
        cards = payload.get("cards", []) if isinstance(payload, dict) else []
        return [card for card in cards if isinstance(card, dict) and card.get("front") and card.get("back")][:maximum]
    except Exception:
        # The user can still make a deck locally without configuring an LLM.
        return fallback_cards(pages, maximum)


def process_pdf_job(db: Session, job: ImportJob) -> None:
    payload = json.loads(job.payload_json)
    path = Path(payload["path"])
    job.status = "extracting"
    db.commit()
    pages = extract_pdf_pages(path)
    document_id = payload.get("pdf_document_id")
    document = db.get(PdfDocument, document_id) if document_id else None
    if document:
        document.page_count = len(pages)
    for item in pages:
        if item["ocr_needed"]:
            item["text"] = ocr_page(path, item["page"])
    job.status = "generating"
    job.payload_json = json.dumps({**payload, "pages": [{"page": item["page"], "text": item["text"][:8000]} for item in pages]})
    db.commit()
    cards = generate_cards(pages)
    job.payload_json = json.dumps({**json.loads(job.payload_json), "cards": cards}, ensure_ascii=False)
    job.status = "preview"
    db.commit()


def copy_pdf_to_library(owner_id: str, filename: str, data: bytes) -> tuple[PdfDocument, Path]:
    checksum = hashlib.sha256(data).hexdigest()
    storage_name = f"{checksum}.pdf"
    target = data_dir("PDF_DIR") / storage_name
    target.write_bytes(data)
    document = PdfDocument(id=str(uuid.uuid4()), owner_id=owner_id, filename=filename, storage_name=storage_name, checksum=checksum)
    return document, target
