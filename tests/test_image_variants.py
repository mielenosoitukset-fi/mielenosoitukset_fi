"""Smaller copies of demonstration pictures: keys, encoding, the job, the backfill and the takedown."""

import argparse
import io
import json
import os
import struct
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image, ImageCms, JpegImagePlugin

from config import Config
from mielenosoitukset_fi.utils import image_variants as iv
from mielenosoitukset_fi.utils import s3 as s3_module
from scripts import backfill_image_variants as backfill
from scripts import remove_image_variants as takedown

ROOT = Path(__file__).resolve().parents[1]
CDN = "https://cdn.example.test"
NIGHT = lambda: datetime(2026, 12, 12, 1, 30, tzinfo=timezone.utc)  # 03:30 in Helsinki
DAY = lambda: datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)  # 12:00 in Helsinki


def _jpeg(width=2000, height=900, color=(200, 40, 40), **save):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "JPEG", quality=90, **save)
    return buffer.getvalue()


def _with_xmp(jpeg: bytes, xmp: bytes) -> bytes:
    """Insert an XMP APP1 segment right after the JPEG start marker."""
    payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    return jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + jpeg[2:]


def _webp_chunks(data: bytes) -> list[bytes]:
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    chunks, offset = [], 12
    while offset + 8 <= len(data):
        name, size = data[offset:offset + 4], struct.unpack("<I", data[offset + 4:offset + 8])[0]
        chunks.append(name)
        offset += 8 + size + (size & 1)
    return chunks


class _Body:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data


class _Paginator:
    def __init__(self, client):
        self.client = client

    def paginate(self, Bucket, Prefix):
        keys = sorted(key for key in self.client.objects if key.startswith(Prefix))
        for start in range(0, len(keys), 2):  # small pages exercise the paging
            yield {"Contents": [{"Key": key, "Size": len(self.client.objects[key])} for key in keys[start:start + 2]]}


class FakeStorage:
    def __init__(self, objects=None):
        self.objects = dict(objects or {})
        self.puts = []
        self.deletes = []

    def get_object(self, Bucket, Key):
        return {"Body": _Body(self.objects[Key])}

    def put_object(self, **kwargs):
        self.puts.append(kwargs)
        self.objects[kwargs["Key"]] = kwargs["Body"]

    def delete_object(self, Bucket, Key):
        self.deletes.append(Key)
        del self.objects[Key]

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return _Paginator(self)


@pytest.fixture
def variants_db(db):
    db[iv.COLLECTION].delete_many({})
    db["demonstrations"].delete_many({})
    db["recu_demos"].delete_many({})
    yield db
    db[iv.COLLECTION].delete_many({})


def test_original_key_accepts_only_cdn_originals():
    assert iv.original_key(f"{CDN}/DEM/demo_pics-60809.jpg", CDN) == "DEM/demo_pics-60809.jpg"
    assert iv.original_key(f" {CDN}/DEM/demo_preview-12.jpg?x=1 ", CDN) == "DEM/demo_preview-12.jpg"
    assert iv.original_key("https://other.example/DEM/demo_pics-1.jpg", CDN) is None
    assert iv.original_key("/static/demo_preview/abc.png", CDN) is None
    assert iv.original_key(f"{CDN}/DEM/v1/demo_pics-1/w800.webp", CDN) is None
    assert iv.original_key(f"{CDN}/PRO/profile_picture-3.jpg", CDN) is None
    assert iv.original_key(None, CDN) is None


def test_original_keys_are_matched_whole_and_in_ascii():
    assert iv.is_original_key("DEM/demo_pics-1.jpg")
    for key in ("DEM/demo_pics-1.jpg\n", "DEM/demo_pics-١.jpg", "DEM/demo_pics-1.jpgx", "xDEM/demo_pics-1.jpg",
                "DEM/Demo_pics-1.jpg", "DEM/demo_pics-1.JPG", None):
        assert not iv.is_original_key(key), key


def test_variant_keys_and_widths_never_upscale():
    assert iv.variant_key("DEM/demo_pics-60809.jpg", 800, "webp") == "DEM/v1/demo_pics-60809/w800.webp"
    assert iv.variant_prefix("DEM/demo_pics-1.jpg") == "DEM/v1/demo_pics-1/"
    with pytest.raises(ValueError):
        iv.variant_key("PRO/profile-1.jpg", 800, "webp")
    with pytest.raises(ValueError):
        iv.variant_key("DEM/demo_pics-1.jpg\n", 800, "webp")
    assert iv.planned_widths(4080) == ([400, 800, 1200, 1600], 800)
    assert iv.planned_widths(1200) == ([400, 800, 1200], 800)
    assert iv.planned_widths(300) == ([300], 300)


def test_encode_variants_returns_each_width_in_its_format():
    width, height, out = iv.encode_variants(_jpeg(2000, 900))
    assert (width, height) == (2000, 900)
    assert [(w, fmt) for w, fmt, _ in out] == [(400, "webp"), (800, "webp"), (1200, "webp"), (1600, "webp"), (800, "jpg")]
    for target, fmt, body in out:
        with Image.open(io.BytesIO(body)) as image:
            assert image.format == ("WEBP" if fmt == "webp" else "JPEG")
            assert image.size == (target, round(900 * target / 2000))


def test_a_large_jpeg_is_decoded_at_a_reduced_scale_with_the_full_size_recorded(monkeypatch):
    drafts = []
    real = JpegImagePlugin.JpegImageFile.draft

    def spy(self, mode, size):
        result = real(self, mode, size)
        drafts.append(self.size)
        return result

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", spy)
    monkeypatch.setattr(iv, "MAX_PIXELS", 1_000_000)  # over the cap in full, under it as decoded
    width, height, out = iv.encode_variants(_jpeg(6400, 2000))
    assert (width, height) == (6400, 2000)
    assert drafts == [(1600, 500)]  # a quarter scale still covers the widest copy
    assert [w for w, _, _ in out] == [400, 800, 1200, 1600, 800]


def test_a_rotated_original_is_recorded_upright_and_its_copies_are_upright():
    exif = Image.Exif()
    exif[0x0112] = 6  # turned a quarter: stored 2000x900, shown 900x2000
    width, height, out = iv.encode_variants(_jpeg(2000, 900, exif=exif.tobytes()))
    assert (width, height) == (900, 2000)
    assert [(w, fmt) for w, fmt, _ in out] == [(400, "webp"), (800, "webp"), (900, "webp"), (800, "jpg")]
    for target, _, body in out:
        with Image.open(io.BytesIO(body)) as image:
            assert image.size == (target, round(2000 * target / 900))


def test_an_original_over_the_pixel_limit_is_refused_before_decoding(monkeypatch):
    monkeypatch.setattr(iv, "MAX_PIXELS", 1000)
    with pytest.raises(iv.TooLarge):
        iv.encode_variants(_jpeg(100, 100))


def test_copies_carry_no_location_xmp_or_colour_profile():
    exif = Image.Exif()
    exif[0x010F] = "Camera maker"
    exif[0x8825] = {1: "N", 2: (60.0, 10.0, 0.0)}  # GPS latitude
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    xmp = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description exif:GPSLatitude="60,10N"/></rdf:RDF></x:xmpmeta>'
    original = _with_xmp(_jpeg(2000, 900, exif=exif.tobytes(), icc_profile=icc), xmp)
    with Image.open(io.BytesIO(original)) as image:  # the fixture really carries all three
        assert image.getexif().get_ifd(0x8825) and image.info.get("icc_profile") and "xmp" in image.info
    _, _, out = iv.encode_variants(original)
    for _, fmt, body in out:
        with Image.open(io.BytesIO(body)) as image:
            assert not image.getexif() and not {"exif", "xmp", "icc_profile"} & set(image.info), fmt
        assert b"ns.adobe.com/xap" not in body and b"GPSLatitude" not in body
        if fmt == "webp":
            assert not {b"EXIF", b"XMP ", b"ICCP"} & set(_webp_chunks(body))
        else:
            assert b"Exif\x00\x00" not in body and b"ICC_PROFILE" not in body


@pytest.mark.parametrize("key", [
    "DEM/demo_pics-1.jpg", "DEM/v2/demo_pics-1/w800.webp", "DEM/v1/../demo_pics-1.jpg",
    "DEM/v1/%2e%2e/demo_pics-1.jpg", "DEM/v1/%2E%2E%2Fdemo_pics-1.jpg", "DEM/v1//x", "DEM/v1/", "DEM/v1/./x",
    "DEM/v1/.\\x", "DEM/v1/․․/x", "DEM/v1/．．/x", "DEM/v1/x\x00", "DEM/v1/demo_pics-1/w800.webp\x00",
    "DEM/v1/demo_pics-1/w800.webp\n", "DEM/v1/demo_pics-1//w800.webp", "DEM/v1/demo_pics-1/./w800.webp",
    "DEM/v1/demo_pics-١/w800.webp", "DEM/v1/demo_pics-1/w800.jpg", "/DEM/v1/demo_pics-1/w800.webp", None,
])
def test_put_variant_writes_only_exact_variant_keys(key):
    storage = FakeStorage()
    with pytest.raises(ValueError):
        iv.put_variant(storage, "bucket", key, b"x", "webp")
    assert storage.puts == []


def test_put_variant_accepts_a_variant_key_of_its_format():
    storage = FakeStorage()
    iv.put_variant(storage, "bucket", "DEM/v1/demo_pics-1/w800.webp", b"x", "webp")
    iv.put_variant(storage, "bucket", "DEM/v1/demo_preview-22/w800.jpg", b"y", "jpg")
    assert [put["Key"] for put in storage.puts] == ["DEM/v1/demo_pics-1/w800.webp", "DEM/v1/demo_preview-22/w800.jpg"]


def test_build_stores_variants_and_marks_done_without_touching_the_original(variants_db):
    original = _jpeg()
    storage = FakeStorage({"DEM/demo_pics-7.jpg": original})
    iv.queue(variants_db, "DEM/demo_pics-7.jpg")
    assert iv.build_one_safely(variants_db, storage, "bucket", "DEM/demo_pics-7.jpg") is True
    assert storage.objects["DEM/demo_pics-7.jpg"] == original
    assert {put["Key"] for put in storage.puts} == {
        "DEM/v1/demo_pics-7/w400.webp", "DEM/v1/demo_pics-7/w800.webp", "DEM/v1/demo_pics-7/w1200.webp",
        "DEM/v1/demo_pics-7/w1600.webp", "DEM/v1/demo_pics-7/w800.jpg",
    }
    assert all(put["CacheControl"] == iv.CACHE_CONTROL for put in storage.puts)
    assert {put["ContentType"] for put in storage.puts} == {"image/webp", "image/jpeg"}
    doc = variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-7.jpg"})
    assert iv.is_done(doc, set(storage.objects))
    assert (doc["width"], doc["height"], doc["bytes"], doc["attempts"]) == (2000, 900, len(original), 1)
    assert doc["url"] == f"{Config.CDN_BASE_URL}/DEM/demo_pics-7.jpg"
    assert "claimed_at" not in doc


def test_a_broken_original_is_recorded_as_failed_and_tried_three_times_in_all(variants_db):
    storage = FakeStorage({"DEM/demo_pics-8.jpg": b"not a picture"})
    iv.queue(variants_db, "DEM/demo_pics-8.jpg")
    for _ in range(iv.MAX_ATTEMPTS):
        assert iv.pending_keys(variants_db) == ["DEM/demo_pics-8.jpg"]
        assert iv.build_one_safely(variants_db, storage, "bucket", "DEM/demo_pics-8.jpg") is False
    assert storage.puts == []
    assert iv.pending_keys(variants_db) == []
    assert iv.build_one_safely(variants_db, storage, "bucket", "DEM/demo_pics-8.jpg") is None
    doc = variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-8.jpg"})
    assert doc["status"] == "failed" and doc["attempts"] == iv.MAX_ATTEMPTS
    assert not iv.is_done(doc)


def test_attempts_are_counted_when_claimed_so_a_crashing_build_stops_being_retried(variants_db):
    key = "DEM/demo_pics-12.jpg"
    iv.queue(variants_db, key)
    now = datetime.now(timezone.utc)
    for attempt in range(1, iv.MAX_ATTEMPTS + 1):  # each claim is followed by a crash: no status update
        assert iv.claim(variants_db, key, now=now)
        assert variants_db[iv.COLLECTION].find_one({"_id": key})["attempts"] == attempt
        assert iv.pending_keys(variants_db, now=now) == []  # a fresh claim is not taken again
        assert not iv.claim(variants_db, key, now=now)
        now += iv.STALE_CLAIM + timedelta(minutes=1)
    assert iv.pending_keys(variants_db, now=now) == []
    assert not iv.claim(variants_db, key, now=now)


def test_an_original_over_the_pixel_limit_fails_once_and_is_not_retried(variants_db, monkeypatch):
    monkeypatch.setattr(iv, "MAX_PIXELS", 1000)
    storage = FakeStorage({"DEM/demo_pics-13.jpg": _jpeg(100, 100)})
    iv.queue(variants_db, "DEM/demo_pics-13.jpg")
    assert iv.build_one_safely(variants_db, storage, "bucket", "DEM/demo_pics-13.jpg") is False
    assert iv.pending_keys(variants_db) == [] and storage.puts == []


def test_queue_ignores_other_keys_and_resets_a_reused_key(variants_db):
    assert not iv.queue(variants_db, "PRO/profile_picture-1.jpg")
    variants_db[iv.COLLECTION].insert_one({"_id": "DEM/demo_pics-9.jpg", "status": "done", "version": 1, "attempts": 1,
                                           "url": "u", "variants": [{"key": "k"}]})
    assert iv.queue(variants_db, "DEM/demo_pics-9.jpg")  # a new upload under a key used before
    doc = variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-9.jpg"})
    assert (doc["status"], doc["attempts"]) == ("pending", 0)
    assert "variants" not in doc and "url" not in doc
    assert variants_db[iv.COLLECTION].count_documents({}) == 1


def _use_storage(monkeypatch, storage):
    """Uploads use _s3_client; the job, the backfill and the takedown use the short-timeout copy client."""
    monkeypatch.setattr(s3_module, "_s3_client", storage)
    monkeypatch.setattr(s3_module, "s3_variants_client", lambda: storage)


def _patch_upload(monkeypatch, db, storage):
    _use_storage(monkeypatch, storage)
    monkeypatch.setattr(s3_module, "mongo", db)
    monkeypatch.setattr(s3_module, "generate_next_id", lambda image_type: 41)


def test_upload_queues_variants_for_demonstration_pictures(variants_db, monkeypatch):
    storage = FakeStorage()
    _patch_upload(monkeypatch, variants_db, storage)
    url = s3_module.upload_image_fileobj("bucket", io.BytesIO(_jpeg()), "a.jpg", "demo_pics")
    assert url == f"{Config.CDN_BASE_URL}/DEM/demo_pics-41.jpg"
    assert variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-41.jpg"})["status"] == "pending"
    assert [put["Key"] for put in storage.puts] == ["DEM/demo_pics-41.jpg"]


def test_upload_still_succeeds_when_queueing_fails_and_never_retries_it(variants_db, monkeypatch):
    storage = FakeStorage()
    _patch_upload(monkeypatch, variants_db, storage)
    calls = []

    def broken(db, key):
        calls.append(key)
        raise RuntimeError("database away")

    monkeypatch.setattr(iv, "queue", broken)
    url = s3_module.upload_image_fileobj("bucket", io.BytesIO(_jpeg()), "a.jpg", "demo_pics")
    assert url == f"{Config.CDN_BASE_URL}/DEM/demo_pics-41.jpg"
    assert calls == ["DEM/demo_pics-41.jpg"]
    assert [put["Key"] for put in storage.puts] == ["DEM/demo_pics-41.jpg"]
    assert variants_db[iv.COLLECTION].count_documents({}) == 0


def test_the_registered_job_builds_what_an_upload_queued_and_nothing_else(variants_db, monkeypatch):
    """The job is scheduled every 2 minutes; an upload only queues, the job encodes and stores."""
    from mielenosoitukset_fi.background_jobs.definitions import JOB_DEFINITION_MAP

    job = JOB_DEFINITION_MAP["build_image_variants"]
    assert job.func is iv.run_job
    assert job.default_trigger == {"trigger": "interval", "trigger_args": {"hours": 0, "minutes": 2, "days": 0}}
    storage = FakeStorage({"DEM/demo_pics-3.jpg": _jpeg()})  # an original nobody queued
    _patch_upload(monkeypatch, variants_db, storage)
    s3_module.upload_image_fileobj("bucket", io.BytesIO(_jpeg()), "a.jpg", "demo_pics")  # queues DEM/demo_pics-41.jpg
    assert variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-41.jpg"})["status"] == "pending"
    puts_before = len(storage.puts)
    assert job.func() == {"built": 1, "failed": 0}
    assert iv.is_done(variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-41.jpg"}), set(storage.objects))
    assert {put["Key"].split("/")[1] for put in storage.puts[puts_before:]} == {"v1"}  # only copies are written
    assert variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-3.jpg"}) is None
    assert job.func() == {"built": 0, "failed": 0}


def _seed_backfill(db):
    base = Config.CDN_BASE_URL
    db["demonstrations"].insert_many([
        {"title": "past", "approved": True, "in_past": True, "img": f"{base}/DEM/demo_pics-1.jpg"},
        {"title": "soon", "approved": True, "hide": False, "in_past": False,
         "gallery_images": f"{base}/DEM/demo_pics-2.jpg\n{base}/DEM/demo_pics-3.jpg",
         "preview_image": f"{base}/DEM/demo_preview-4.jpg", "cover_picture": "/static/demo_preview/x.png"},
        # Not public: their pictures are left alone.
        {"title": "waiting", "approved": False, "in_past": False, "img": f"{base}/DEM/demo_pics-5.jpg"},
        {"title": "hidden", "approved": True, "hide": True, "in_past": False, "img": f"{base}/DEM/demo_pics-6.jpg"},
        {"title": "rejected", "approved": True, "rejected": True, "in_past": False, "img": f"{base}/DEM/demo_pics-7.jpg"},
    ])
    db["recu_demos"].insert_many([
        {"title": "series", "approved": True, "cover_picture": f"{base}/DEM/demo_pics-1.jpg", "img": "https://elsewhere.example/a.jpg"},
        {"title": "series draft", "approved": False, "cover_picture": f"{base}/DEM/demo_pics-8.jpg"},
    ])
    return FakeStorage({
        "DEM/demo_pics-1.jpg": _jpeg(), "DEM/demo_pics-2.jpg": _jpeg(1200, 630), "DEM/demo_preview-4.jpg": _jpeg(1200, 630),
        "DEM/demo_pics-5.jpg": _jpeg(), "DEM/demo_pics-6.jpg": _jpeg(), "DEM/demo_pics-7.jpg": _jpeg(), "DEM/demo_pics-8.jpg": _jpeg(),
        "DEM/demo_pics-99.jpg": _jpeg(),  # stored but unused: not processed
    })


def _args(apply=False, limit=0, stop_file="/nonexistent/backfill.stop", retry_failed=False):
    return argparse.Namespace(apply=apply, limit=limit, rate=0, stop_file=stop_file, retry_failed=retry_failed)


def test_backfill_dry_run_counts_public_pictures_and_writes_nothing(variants_db):
    storage = _seed_backfill(variants_db)
    out = io.StringIO()
    result = backfill.run(_args(), variants_db, storage, "bucket", out, now=NIGHT)
    assert storage.puts == []
    assert variants_db[iv.COLLECTION].count_documents({}) == 0
    assert result["referenced"] == 4 and result["upcoming"] == 3
    assert result["missing_from_storage"] == ["DEM/demo_pics-3.jpg"]
    assert result["to_process"] == ["DEM/demo_pics-2.jpg", "DEM/demo_preview-4.jpg", "DEM/demo_pics-1.jpg"]
    assert "dry run: nothing written" in out.getvalue()


def test_backfill_apply_builds_once_and_a_rerun_skips_finished_originals(variants_db):
    storage = _seed_backfill(variants_db)
    first = backfill.run(_args(apply=True, limit=2), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    assert (first["built"], first["failed"]) == (2, 0)
    assert all(put["Key"].startswith("DEM/v1/") for put in storage.puts)
    written = len(storage.puts)
    second = backfill.run(_args(apply=True), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    assert second["already_done"] == 2 and second["to_process"] == ["DEM/demo_pics-1.jpg"]
    third = backfill.run(_args(), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    assert third["already_done"] == 3 and third["to_process"] == []
    assert len(storage.puts) > written


def test_backfill_redoes_an_original_whose_recorded_variant_is_missing(variants_db):
    storage = _seed_backfill(variants_db)
    backfill.run(_args(apply=True), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    del storage.objects["DEM/v1/demo_pics-2/w400.webp"]
    result = backfill.run(_args(), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    assert result["to_process"] == ["DEM/demo_pics-2.jpg"]
    rerun = backfill.run(_args(apply=True), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    assert rerun["built"] == 1 and "DEM/v1/demo_pics-2/w400.webp" in storage.objects


def test_backfill_skips_originals_that_failed_every_attempt_unless_asked(variants_db):
    storage = _seed_backfill(variants_db)
    variants_db[iv.COLLECTION].insert_one({"_id": "DEM/demo_pics-2.jpg", "status": "failed", "version": 1,
                                           "attempts": iv.MAX_ATTEMPTS, "error": "bad file"})
    out = io.StringIO()
    result = backfill.run(_args(), variants_db, storage, "bucket", out, now=NIGHT)
    assert "DEM/demo_pics-2.jpg" not in result["to_process"] and result["gave_up_on"] == 1
    assert "--retry-failed" in out.getvalue()
    retried = backfill.run(_args(retry_failed=True), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    assert "DEM/demo_pics-2.jpg" in retried["to_process"] and retried["gave_up_on"] == 0
    built = backfill.run(_args(apply=True, retry_failed=True), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    assert built["built"] == 3 and iv.is_done(variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-2.jpg"}))


def test_backfill_stops_at_the_stop_file_and_at_the_end_of_the_night(variants_db, tmp_path):
    storage = _seed_backfill(variants_db)
    stop = tmp_path / "stop"
    stop.write_text("")
    result = backfill.run(_args(apply=True, stop_file=str(stop)), variants_db, storage, "bucket", io.StringIO(), now=NIGHT)
    assert (result["built"], result["stopped"]) == (0, "stop file")
    result = backfill.run(_args(apply=True), variants_db, storage, "bucket", io.StringIO(), now=DAY)
    assert (result["built"], result["stopped"]) == (0, "end of the night window")
    assert storage.puts == []


def test_backfill_refuses_to_run_in_the_daytime():
    out = io.StringIO()
    assert backfill.main([], now=DAY, out=out) == 3
    assert "refusing to run outside" in out.getvalue()


QUIET_FLAGS = ("ENABLE_BACKGROUND_JOBS", "DISABLE_BACKGROUND_JOBS", "ENABLE_PANIC_THREAD", "ENABLE_EMAIL_WORKER",
               "ENFORCE_RATELIMIT")


def _keep_config(monkeypatch):
    """main() switches these off for its own process; restore them for the tests that follow."""
    for name in QUIET_FLAGS:
        monkeypatch.setattr(Config, name, getattr(Config, name, None), raising=False)


def test_backfill_apply_needs_the_database_name_typed(variants_db, monkeypatch):
    storage = _seed_backfill(variants_db)
    _keep_config(monkeypatch)
    _use_storage(monkeypatch, storage)
    out = io.StringIO()
    assert backfill.main(["--apply"], now=NIGHT, ask=lambda prompt: "production", out=out) == 4
    assert storage.puts == [] and variants_db[iv.COLLECTION].count_documents({}) == 0
    assert f"database: {variants_db.name}" in out.getvalue() and "bucket: " in out.getvalue()


def test_backfill_process_starts_no_app_or_email_worker_and_exits_by_itself():
    """The backfill must not import the web app: create_app() starts the email
    worker, which sends queued mail, and the rate limiter, whose storage keeps
    the process from exiting. The probe sets the worker and the rate limiter to
    their defaults (on) first, so the test does not depend on the test config."""
    probe = textwrap.dedent("""
        import json, sys, threading
        from datetime import datetime, timezone
        from config import Config
        from scripts import backfill_image_variants as backfill
        from mielenosoitukset_fi.utils import s3
        s3.s3_variants_client = lambda: object()
        backfill.run = lambda *args, **kwargs: {"failed": 0}
        Config.ENABLE_EMAIL_WORKER = True  # the application's defaults, whatever the test config says
        Config.ENFORCE_RATELIMIT = True
        rc = backfill.main([], now=lambda: datetime(2026, 12, 12, 1, 30, tzinfo=timezone.utc), out=sys.stderr)
        print(json.dumps({"rc": rc, "worker": Config.ENABLE_EMAIL_WORKER, "ratelimit": Config.ENFORCE_RATELIMIT,
                          "threads": [t.name for t in threading.enumerate()],
                          "modules": sorted(m for m in sys.modules if m.startswith("mielenosoitukset_fi."))}))
    """)
    done = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["rc"] == 0
    assert report["worker"] is False and report["ratelimit"] is False  # switched off from their defaults
    assert "mielenosoitukset_fi.app" not in report["modules"]
    assert "mielenosoitukset_fi.basic_routes" not in report["modules"]
    assert not any(module.startswith("mielenosoitukset_fi.emailer") for module in report["modules"])
    assert not any(name.startswith("email-worker") for name in report["threads"])


def _takedown_storage():
    return FakeStorage({
        "DEM/demo_pics-1.jpg": _jpeg(),
        "DEM/v1/demo_pics-1/w400.webp": b"a", "DEM/v1/demo_pics-1/w800.jpg": b"b",
        "DEM/v1/demo_pics-1/notes.txt": b"c",  # not a copy: left alone
        "DEM/v1/demo_pics-10/w400.webp": b"d",  # another picture with a longer number
    })


def test_takedown_dry_run_lists_only_this_pictures_copies_and_changes_nothing(variants_db):
    storage = _takedown_storage()
    out = io.StringIO()
    result = takedown.run("DEM/demo_pics-1.jpg", variants_db, storage, "bucket", CDN, apply=False, out=out)
    assert result["copies"] == ["DEM/v1/demo_pics-1/w400.webp", "DEM/v1/demo_pics-1/w800.jpg"]
    assert storage.deletes == [] and variants_db[iv.COLLECTION].count_documents({}) == 0
    assert "left alone (not a copy of this picture): DEM/v1/demo_pics-1/notes.txt" in out.getvalue()


def test_takedown_removes_the_copies_and_blocks_every_rebuild(variants_db):
    storage = _takedown_storage()
    key = "DEM/demo_pics-1.jpg"
    iv.queue(variants_db, key)
    out = io.StringIO()
    result = takedown.run(key, variants_db, storage, "bucket", CDN, apply=True, out=out)
    assert sorted(storage.deletes) == ["DEM/v1/demo_pics-1/w400.webp", "DEM/v1/demo_pics-1/w800.jpg"] == result["deleted"]
    assert {"DEM/demo_pics-1.jpg", "DEM/v1/demo_pics-1/notes.txt", "DEM/v1/demo_pics-10/w400.webp"} <= set(storage.objects)
    assert f"{CDN}/DEM/v1/demo_pics-1/w400.webp" in out.getvalue()
    assert variants_db[iv.COLLECTION].find_one({"_id": key})["status"] == "removed"
    assert iv.pending_keys(variants_db) == []
    assert not iv.claim(variants_db, key) and not iv.claim(variants_db, key, manual=True)
    plan = backfill.plan({key: True}, {key: 1}, {key: variants_db[iv.COLLECTION].find_one({"_id": key})}, iv.is_done)
    assert plan["to_process"] == [] and plan["taken_down"] == 1


def test_takedown_apply_needs_the_database_name_typed(variants_db, monkeypatch):
    storage = _takedown_storage()
    _keep_config(monkeypatch)
    _use_storage(monkeypatch, storage)
    out = io.StringIO()
    assert takedown.main(["DEM/demo_pics-1.jpg", "--apply"], ask=lambda prompt: "production", out=out) == 4
    assert storage.deletes == [] and variants_db[iv.COLLECTION].count_documents({}) == 0
    assert f"database: {variants_db.name}" in out.getvalue()


class _BuildRace(FakeStorage):
    """Runs a takedown in the middle of a build, as a second operator would."""

    def __init__(self, objects, takedown_call):
        super().__init__(objects)
        self.takedown_call = takedown_call
        self.during = None

    def put_object(self, **kwargs):
        super().put_object(**kwargs)
        if self.during is None:
            self.during = self.takedown_call()


class _CopyReappears(FakeStorage):
    """A build that was still running stores one more copy while the takedown deletes."""

    def delete_object(self, Bucket, Key):
        super().delete_object(Bucket, Key)
        self.objects.setdefault("DEM/v1/demo_pics-1/w1600.webp", b"late")


def _stored_copies(storage):
    return sorted(key for key in storage.objects if key.startswith("DEM/v1/"))


def test_takedown_refuses_while_a_build_holds_the_record_and_deletes_nothing(variants_db):
    storage = _takedown_storage()
    key = "DEM/demo_pics-1.jpg"
    iv.queue(variants_db, key)
    assert iv.claim(variants_db, key)
    before = _stored_copies(storage)
    out = io.StringIO()
    result = takedown.run(key, variants_db, storage, "bucket", CDN, apply=True, out=out)
    assert result["code"] == takedown.EXIT_BUILD_RUNNING and result["deleted"] == []
    assert storage.deletes == [] and _stored_copies(storage) == before
    assert variants_db[iv.COLLECTION].find_one({"_id": key})["status"] == "building"
    assert "retry in a minute" in out.getvalue()
    dry = takedown.run(key, variants_db, storage, "bucket", CDN, apply=False, out=io.StringIO())
    assert dry["code"] == 0 and storage.deletes == []  # a dry run is always allowed


def test_a_takedown_during_a_build_changes_nothing_and_the_retry_removes_every_copy(variants_db):
    key = "DEM/demo_pics-14.jpg"
    storage = _BuildRace({key: _jpeg()}, lambda: takedown.run(key, variants_db, storage, "bucket", CDN, apply=True, out=io.StringIO()))
    iv.queue(variants_db, key)
    assert iv.build_one_safely(variants_db, storage, "bucket", key) is True
    assert storage.during["code"] == takedown.EXIT_BUILD_RUNNING and storage.during["deleted"] == []
    assert variants_db[iv.COLLECTION].find_one({"_id": key})["status"] == "done"
    copies = _stored_copies(storage)
    assert len(copies) == 5
    retry = takedown.run(key, variants_db, storage, "bucket", CDN, apply=True, out=io.StringIO())
    assert retry["code"] == 0 and sorted(retry["deleted"]) == copies
    assert _stored_copies(storage) == [] and key in storage.objects
    assert variants_db[iv.COLLECTION].find_one({"_id": key})["status"] == "removed"


def test_a_takedown_takes_over_a_claim_older_than_the_stale_window(variants_db):
    storage = _takedown_storage()
    key = "DEM/demo_pics-1.jpg"
    iv.queue(variants_db, key)
    assert iv.claim(variants_db, key, now=datetime.now(timezone.utc) - iv.STALE_CLAIM - timedelta(minutes=1))
    result = takedown.run(key, variants_db, storage, "bucket", CDN, apply=True, out=io.StringIO())
    assert result["code"] == takedown.EXIT_TOOK_OVER and len(result["deleted"]) == 2
    assert variants_db[iv.COLLECTION].find_one({"_id": key})["status"] == "removed"


def test_a_takedown_that_finds_copies_after_deleting_says_to_run_it_again(variants_db):
    storage = _CopyReappears(_takedown_storage().objects)
    out = io.StringIO()
    result = takedown.run("DEM/demo_pics-1.jpg", variants_db, storage, "bucket", CDN, apply=True, out=out)
    assert result["code"] == takedown.EXIT_COPIES_LEFT and result["left"] == ["DEM/v1/demo_pics-1/w1600.webp"]
    assert "run this again" in out.getvalue() and f"{CDN}/DEM/v1/demo_pics-1/w1600.webp" in out.getvalue()


def test_takedown_main_exits_with_the_busy_code(variants_db, monkeypatch):
    storage = _takedown_storage()
    _keep_config(monkeypatch)
    _use_storage(monkeypatch, storage)
    iv.queue(variants_db, "DEM/demo_pics-1.jpg")
    assert iv.claim(variants_db, "DEM/demo_pics-1.jpg")
    code = takedown.main(["DEM/demo_pics-1.jpg", "--apply"], ask=lambda prompt: variants_db.name, out=io.StringIO())
    assert code == takedown.EXIT_BUILD_RUNNING and storage.deletes == []


class _TakeoverDuringBuild(FakeStorage):
    """Runs a takedown while the ``at``-th put of a build is in flight: after the build's own claim check, before the object lands."""

    def __init__(self, objects, at, takedown_call):
        super().__init__(objects)
        self.at, self.calls, self.takedown_call, self.during = at, 0, takedown_call, None

    def put_object(self, **kwargs):
        self.calls += 1
        if self.calls == self.at:
            self.during = self.takedown_call()
        super().put_object(**kwargs)


def _stale_claim(db, key):
    """A build that claimed the picture more than 30 minutes ago and is still running."""
    iv.queue(db, key)
    return iv.claim(db, key, now=datetime.now(timezone.utc) - iv.STALE_CLAIM - timedelta(minutes=1))


def _run_takedown(db, storage, key):
    return takedown.run(key, db, storage, "bucket", CDN, apply=True, out=io.StringIO())


def test_a_build_whose_stale_claim_was_taken_over_stops_writing(variants_db):
    key = "DEM/demo_pics-15.jpg"
    storage = _TakeoverDuringBuild({key: _jpeg()}, 1, lambda: _run_takedown(variants_db, storage, key))
    claim_id = _stale_claim(variants_db, key)
    with pytest.raises(iv.ClaimLost):
        iv.build(variants_db, storage, "bucket", key, claim_id)
    assert storage.during["took_over"] and storage.during["code"] == takedown.EXIT_TOOK_OVER
    assert storage.calls == 1  # the put in flight lands, and no further one is made
    assert _stored_copies(storage) == ["DEM/v1/demo_pics-15/w400.webp"]
    assert variants_db[iv.COLLECTION].find_one({"_id": key})["status"] == "removed"
    again = _run_takedown(variants_db, storage, key)  # runbook: run it again and purge the leftover too
    assert again["code"] == 0 and again["deleted"] == ["DEM/v1/demo_pics-15/w400.webp"]
    assert _stored_copies(storage) == [] and key in storage.objects


def test_a_build_that_ends_after_a_takedown_does_not_bring_the_record_back(variants_db):
    key = "DEM/demo_pics-16.jpg"
    storage = _TakeoverDuringBuild({key: _jpeg()}, 5, lambda: _run_takedown(variants_db, storage, key))  # the last put
    claim_id = _stale_claim(variants_db, key)
    with pytest.raises(iv.ClaimLost):
        iv.build(variants_db, storage, "bucket", key, claim_id)
    assert storage.calls == 5 and len(storage.during["deleted"]) == 4
    record = variants_db[iv.COLLECTION].find_one({"_id": key})
    assert record["status"] == "removed" and "variants" not in record and "claim_id" not in record
    assert _stored_copies(storage) == ["DEM/v1/demo_pics-16/w800.jpg"]
    assert not iv.is_done(record, set(storage.objects))
    again = _run_takedown(variants_db, storage, key)
    assert again["code"] == 0 and _stored_copies(storage) == []


def test_a_build_with_an_old_claim_stops_when_the_job_has_taken_the_claim_over(variants_db):
    key = "DEM/demo_pics-17.jpg"
    storage = FakeStorage({key: _jpeg()})
    old_claim = _stale_claim(variants_db, key)
    assert iv.build_one_safely(variants_db, storage, "bucket", key) is True  # the job finds the claim stale
    written = len(storage.puts)
    with pytest.raises(iv.ClaimLost):
        iv.build(variants_db, storage, "bucket", key, old_claim)  # the old build wakes up
    assert len(storage.puts) == written
    assert iv.is_done(variants_db[iv.COLLECTION].find_one({"_id": key}), set(storage.objects))


def test_a_build_that_lost_its_claim_is_not_recorded_as_a_failure(variants_db, monkeypatch):
    key = "DEM/demo_pics-18.jpg"
    iv.queue(variants_db, key)
    storage = FakeStorage({key: _jpeg()})
    claim = iv.claim

    def claim_then_take_down(db, k, manual=False, now=None):
        claim_id = claim(db, k, manual=manual, now=now)
        iv.remove(db, k, now=datetime.now(timezone.utc) + iv.STALE_CLAIM + timedelta(minutes=1))  # 31 minutes later
        return claim_id

    monkeypatch.setattr(iv, "claim", claim_then_take_down)
    assert iv.build_one_safely(variants_db, storage, "bucket", key) is None
    record = variants_db[iv.COLLECTION].find_one({"_id": key})
    assert record["status"] == "removed" and "error" not in record and storage.puts == []


class _OnPut(FakeStorage):
    """Runs ``hook`` once, while the ``at``-th put is in flight."""

    def __init__(self, objects, at, hook):
        super().__init__(objects)
        self.at, self.hook, self.calls = at, hook, 0

    def put_object(self, **kwargs):
        self.calls += 1
        if self.calls == self.at:
            self.hook()
        super().put_object(**kwargs)


class _OnRead(FakeStorage):
    def __init__(self, objects, hook):
        super().__init__(objects)
        self.hook = hook

    def get_object(self, Bucket, Key):
        self.hook()
        return super().get_object(Bucket=Bucket, Key=Key)


def test_an_old_build_that_resumes_while_a_newer_claim_is_building_writes_nothing(variants_db):
    key = "DEM/demo_pics-20.jpg"
    storage = FakeStorage({key: _jpeg()})
    old_claim = _stale_claim(variants_db, key)
    newer_claim = iv.claim(variants_db, key)  # the job takes the stale claim over and is still building
    assert newer_claim and newer_claim != old_claim
    with pytest.raises(iv.ClaimLost):
        iv.build(variants_db, storage, "bucket", key, old_claim)
    assert storage.puts == []
    record = variants_db[iv.COLLECTION].find_one({"_id": key})
    assert record["status"] == "building" and record["claim_id"] == newer_claim and record["attempts"] == 2
    iv.build(variants_db, storage, "bucket", key, newer_claim)  # the newer build is unaffected and finishes
    record = variants_db[iv.COLLECTION].find_one({"_id": key})
    assert iv.is_done(record, set(storage.objects)) and "claim_id" not in record


def test_an_old_build_that_ends_while_a_newer_claim_is_building_does_not_finish_the_record(variants_db):
    key = "DEM/demo_pics-21.jpg"
    taken = {}
    storage = _OnPut({key: _jpeg()}, 5, lambda: taken.setdefault("id", iv.claim(variants_db, key)))  # during the last put
    old_claim = _stale_claim(variants_db, key)
    with pytest.raises(iv.ClaimLost):
        iv.build(variants_db, storage, "bucket", key, old_claim)
    assert storage.calls == 5 and taken["id"] and taken["id"] != old_claim
    record = variants_db[iv.COLLECTION].find_one({"_id": key})
    assert record["status"] == "building" and record["claim_id"] == taken["id"] and "variants" not in record
    iv.build(variants_db, storage, "bucket", key, taken["id"])
    assert iv.is_done(variants_db[iv.COLLECTION].find_one({"_id": key}), set(storage.objects))


def test_an_old_build_that_fails_while_a_newer_claim_is_building_does_not_mark_it_failed(variants_db, monkeypatch):
    key = "DEM/demo_pics-22.jpg"
    iv.queue(variants_db, key)
    claim = iv.claim
    taken = {}
    stale = datetime.now(timezone.utc) - iv.STALE_CLAIM - timedelta(minutes=1)
    monkeypatch.setattr(iv, "claim", lambda db, k, manual=False, now=None: claim(db, k, manual=manual, now=stale))
    storage = _OnRead({key: b"not a picture"}, lambda: taken.setdefault("id", claim(variants_db, key)))
    assert iv.build_one_safely(variants_db, storage, "bucket", key) is False  # the old build's own result
    record = variants_db[iv.COLLECTION].find_one({"_id": key})
    assert record["status"] == "building" and record["claim_id"] == taken["id"] and "error" not in record
    assert record["attempts"] == 2


class _ForbiddenClient:
    """The upload client: the job, the backfill and the takedown must not use it."""

    def __getattr__(self, name):
        raise AssertionError(f"the picture copy code used the upload client ({name})")


def _only_the_copy_client(monkeypatch, storage):
    monkeypatch.setattr(s3_module, "_s3_client", _ForbiddenClient())
    monkeypatch.setattr(s3_module, "s3_variants_client", lambda: storage)


def test_the_job_the_backfill_and_the_takedown_use_the_short_timeout_copy_client(variants_db, monkeypatch):
    _keep_config(monkeypatch)
    storage = FakeStorage({"DEM/demo_pics-23.jpg": _jpeg()})
    _only_the_copy_client(monkeypatch, storage)
    iv.queue(variants_db, "DEM/demo_pics-23.jpg")
    assert iv.run_job() == {"built": 1, "failed": 0} and len(storage.puts) == 5

    seeded = _seed_backfill(variants_db)
    _only_the_copy_client(monkeypatch, seeded)
    assert backfill.main(["--apply"], now=NIGHT, ask=lambda prompt: variants_db.name, out=io.StringIO()) == 0
    assert seeded.puts

    taken_down = _takedown_storage()
    _only_the_copy_client(monkeypatch, taken_down)
    code = takedown.main(["DEM/demo_pics-1.jpg", "--apply"], ask=lambda prompt: variants_db.name, out=io.StringIO())
    assert code == 0 and taken_down.deletes


class _RecordsStatusAtListing(FakeStorage):
    def __init__(self, objects, db, key):
        super().__init__(objects)
        self.db, self.key, self.seen = db, key, []

    def get_paginator(self, name):
        record = self.db[iv.COLLECTION].find_one({"_id": self.key})
        self.seen.append(record["status"] if record else None)
        return super().get_paginator(name)


def test_takedown_lists_the_copies_only_after_the_record_is_flipped(variants_db):
    key = "DEM/demo_pics-1.jpg"
    storage = _RecordsStatusAtListing(_takedown_storage().objects, variants_db, key)
    iv.queue(variants_db, key)
    takedown.run(key, variants_db, storage, "bucket", CDN, apply=False, out=io.StringIO())
    assert storage.seen == ["pending"]  # a dry run lists without changing anything
    storage.seen.clear()
    _run_takedown(variants_db, storage, key)
    assert storage.seen == ["removed", "removed"]  # the listing, and the check after the deletes


def test_takedown_of_a_picture_without_a_record_still_blocks_a_rebuild(variants_db):
    storage = _takedown_storage()
    key = "DEM/demo_pics-1.jpg"
    assert variants_db[iv.COLLECTION].find_one({"_id": key}) is None
    result = _run_takedown(variants_db, storage, key)
    assert result["code"] == 0 and len(result["deleted"]) == 2 and not result["took_over"]
    assert variants_db[iv.COLLECTION].find_one({"_id": key})["status"] == "removed"
    assert not iv.claim(variants_db, key, manual=True)
    assert backfill.plan({key: True}, {key: 1}, {key: variants_db[iv.COLLECTION].find_one({"_id": key})}, iv.is_done)["taken_down"] == 1


def test_a_takedown_that_takes_over_a_stale_claim_says_so_with_its_own_exit_code(variants_db):
    storage = _takedown_storage()
    key = "DEM/demo_pics-1.jpg"
    _stale_claim(variants_db, key)
    out = io.StringIO()
    result = takedown.run(key, variants_db, storage, "bucket", CDN, apply=True, out=out)
    assert result["code"] == takedown.EXIT_TOOK_OVER == 7 and result["took_over"] and len(result["deleted"]) == 2
    assert "took over a claim older than 30 minutes" in out.getvalue() and "after 30 minutes" in out.getvalue()


def test_a_requeued_picture_is_built_again_after_a_takedown(variants_db):
    key = "DEM/demo_pics-19.jpg"
    storage = FakeStorage({key: _jpeg()})
    iv.queue(variants_db, key)
    assert iv.build_one_safely(variants_db, storage, "bucket", key) is True
    _run_takedown(variants_db, storage, key)
    assert iv.build_one_safely(variants_db, storage, "bucket", key) is None  # removed: never rebuilt by itself
    assert iv.queue(variants_db, key)  # the undo in the runbook
    assert iv.build_one_safely(variants_db, storage, "bucket", key) is True


def test_the_copy_client_has_short_timeouts_and_a_build_cannot_outlive_its_claim(monkeypatch):
    monkeypatch.setattr(s3_module, "_s3_client", object())
    monkeypatch.setattr(s3_module, "_s3_variants_client", None)
    client = s3_module.s3_variants_client()
    config = client.meta.config
    assert (config.connect_timeout, config.read_timeout) == (s3_module.S3_VARIANTS_CONNECT_TIMEOUT, s3_module.S3_VARIANTS_READ_TIMEOUT)
    assert config.retries["total_max_attempts"] == s3_module.S3_VARIANTS_ATTEMPTS
    requests = 1 + len(iv.WEBP_WIDTHS) + 1  # read the original, store each copy
    worst = requests * s3_module.S3_VARIANTS_ATTEMPTS * (s3_module.S3_VARIANTS_CONNECT_TIMEOUT + s3_module.S3_VARIANTS_READ_TIMEOUT)
    assert worst < iv.STALE_CLAIM.total_seconds() / 2


def test_takedown_accepts_a_cdn_address_and_refuses_anything_else():
    assert takedown.resolve_key(f"{Config.CDN_BASE_URL}/DEM/demo_pics-3.jpg") == "DEM/demo_pics-3.jpg"
    assert takedown.resolve_key("DEM/demo_pics-3.jpg") == "DEM/demo_pics-3.jpg"
    for value in ("DEM/v1/demo_pics-3/w400.webp", "DEM/demo_pics-3.jpg\n../x", "https://other.example/DEM/demo_pics-3.jpg"):
        assert takedown.resolve_key(value) is None, value
