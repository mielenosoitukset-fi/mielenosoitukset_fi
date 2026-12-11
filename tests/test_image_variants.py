"""Smaller copies of demonstration pictures: keys, encoding, the job and the backfill."""

import argparse
import io

import pytest
from PIL import Image

from config import Config
from mielenosoitukset_fi.utils import image_variants as iv
from mielenosoitukset_fi.utils import s3 as s3_module
from scripts import backfill_image_variants as backfill

CDN = "https://cdn.example.test"


def _jpeg(width=2000, height=900, color=(200, 40, 40)):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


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

    def get_object(self, Bucket, Key):
        return {"Body": _Body(self.objects[Key])}

    def put_object(self, **kwargs):
        self.puts.append(kwargs)
        self.objects[kwargs["Key"]] = kwargs["Body"]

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


def test_variant_keys_and_widths_never_upscale():
    assert iv.variant_key("DEM/demo_pics-60809.jpg", 800, "webp") == "DEM/v1/demo_pics-60809/w800.webp"
    with pytest.raises(ValueError):
        iv.variant_key("PRO/profile-1.jpg", 800, "webp")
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


def test_put_variant_refuses_keys_outside_the_variant_prefix():
    storage = FakeStorage()
    for key in ("DEM/demo_pics-1.jpg", "DEM/v2/demo_pics-1/w800.webp", "DEM/v1/../demo_pics-1.jpg"):
        with pytest.raises(ValueError):
            iv.put_variant(storage, "bucket", key, b"x", "webp")
    assert storage.puts == []


def test_build_stores_variants_and_marks_done_without_touching_the_original(variants_db):
    original = _jpeg()
    storage = FakeStorage({"DEM/demo_pics-7.jpg": original})
    iv.queue(variants_db, "DEM/demo_pics-7.jpg")
    assert iv.build_one_safely(variants_db, storage, "bucket", "DEM/demo_pics-7.jpg")
    assert storage.objects["DEM/demo_pics-7.jpg"] == original
    assert {put["Key"] for put in storage.puts} == {
        "DEM/v1/demo_pics-7/w400.webp", "DEM/v1/demo_pics-7/w800.webp", "DEM/v1/demo_pics-7/w1200.webp",
        "DEM/v1/demo_pics-7/w1600.webp", "DEM/v1/demo_pics-7/w800.jpg",
    }
    assert all(put["CacheControl"] == iv.CACHE_CONTROL for put in storage.puts)
    assert {put["ContentType"] for put in storage.puts} == {"image/webp", "image/jpeg"}
    doc = variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-7.jpg"})
    assert iv.is_done(doc, set(storage.objects))
    assert (doc["width"], doc["height"], doc["bytes"]) == (2000, 900, len(original))
    assert doc["url"] == f"{Config.CDN_BASE_URL}/DEM/demo_pics-7.jpg"


def test_a_broken_original_is_recorded_as_failed_and_retried_three_times(variants_db):
    storage = FakeStorage({"DEM/demo_pics-8.jpg": b"not a picture"})
    iv.queue(variants_db, "DEM/demo_pics-8.jpg")
    for _ in range(iv.MAX_ATTEMPTS):
        assert iv.pending_keys(variants_db) == ["DEM/demo_pics-8.jpg"]
        assert not iv.build_one_safely(variants_db, storage, "bucket", "DEM/demo_pics-8.jpg")
    assert storage.puts == []
    assert iv.pending_keys(variants_db) == []
    doc = variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-8.jpg"})
    assert doc["status"] == "failed" and doc["attempts"] == iv.MAX_ATTEMPTS
    assert not iv.is_done(doc)


def test_queue_ignores_other_keys_and_keeps_a_finished_document(variants_db):
    assert not iv.queue(variants_db, "PRO/profile_picture-1.jpg")
    variants_db[iv.COLLECTION].insert_one({"_id": "DEM/demo_pics-9.jpg", "status": "done", "version": 1, "variants": [{"key": "k"}]})
    assert iv.queue(variants_db, "DEM/demo_pics-9.jpg")
    assert variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-9.jpg"})["status"] == "done"
    assert variants_db[iv.COLLECTION].count_documents({}) == 1


def _patch_upload(monkeypatch, db, storage):
    monkeypatch.setattr(s3_module, "_s3_client", storage)
    monkeypatch.setattr(s3_module, "mongo", db)
    monkeypatch.setattr(s3_module, "generate_next_id", lambda image_type: 41)


def test_upload_queues_variants_for_demonstration_pictures(variants_db, monkeypatch):
    storage = FakeStorage()
    _patch_upload(monkeypatch, variants_db, storage)
    url = s3_module.upload_image_fileobj("bucket", io.BytesIO(_jpeg()), "a.jpg", "demo_pics")
    assert url == f"{Config.CDN_BASE_URL}/DEM/demo_pics-41.jpg"
    assert variants_db[iv.COLLECTION].find_one({"_id": "DEM/demo_pics-41.jpg"})["status"] == "pending"
    assert [put["Key"] for put in storage.puts] == ["DEM/demo_pics-41.jpg"]


def test_upload_still_succeeds_when_queueing_fails(variants_db, monkeypatch):
    storage = FakeStorage()
    _patch_upload(monkeypatch, variants_db, storage)

    def broken(db, key):
        raise RuntimeError("database away")

    monkeypatch.setattr(iv, "queue", broken)
    url = s3_module.upload_image_fileobj("bucket", io.BytesIO(_jpeg()), "a.jpg", "demo_pics")
    assert url == f"{Config.CDN_BASE_URL}/DEM/demo_pics-41.jpg"
    assert variants_db[iv.COLLECTION].count_documents({}) == 0


def _seed_backfill(db):
    base = Config.CDN_BASE_URL
    db["demonstrations"].insert_many([
        {"title": "past", "in_past": True, "img": f"{base}/DEM/demo_pics-1.jpg"},
        {"title": "soon", "in_past": False, "gallery_images": f"{base}/DEM/demo_pics-2.jpg\n{base}/DEM/demo_pics-3.jpg",
         "preview_image": f"{base}/DEM/demo_preview-4.jpg", "cover_picture": "/static/demo_preview/x.png"},
    ])
    db["recu_demos"].insert_one({"title": "series", "cover_picture": f"{base}/DEM/demo_pics-1.jpg", "img": "https://elsewhere.example/a.jpg"})
    return FakeStorage({
        "DEM/demo_pics-1.jpg": _jpeg(), "DEM/demo_pics-2.jpg": _jpeg(1200, 630), "DEM/demo_preview-4.jpg": _jpeg(1200, 630),
        "DEM/demo_pics-99.jpg": _jpeg(),  # stored but unused: not processed
    })


def _args(apply=False, limit=0):
    return argparse.Namespace(apply=apply, limit=limit, rate=0)


def test_backfill_dry_run_counts_and_writes_nothing(variants_db):
    storage = _seed_backfill(variants_db)
    out = io.StringIO()
    result = backfill.run(_args(), variants_db, storage, "bucket", out)
    assert storage.puts == []
    assert variants_db[iv.COLLECTION].count_documents({}) == 0
    assert result["referenced"] == 4 and result["upcoming"] == 3
    assert result["missing_from_storage"] == ["DEM/demo_pics-3.jpg"]
    assert result["to_process"] == ["DEM/demo_pics-2.jpg", "DEM/demo_preview-4.jpg", "DEM/demo_pics-1.jpg"]
    assert "dry run: nothing written" in out.getvalue()


def test_backfill_apply_builds_once_and_a_rerun_skips_finished_originals(variants_db):
    storage = _seed_backfill(variants_db)
    first = backfill.run(_args(apply=True, limit=2), variants_db, storage, "bucket", io.StringIO())
    assert (first["built"], first["failed"]) == (2, 0)
    assert all(put["Key"].startswith("DEM/v1/") for put in storage.puts)
    written = len(storage.puts)
    second = backfill.run(_args(apply=True), variants_db, storage, "bucket", io.StringIO())
    assert second["already_done"] == 2 and second["to_process"] == ["DEM/demo_pics-1.jpg"]
    third = backfill.run(_args(), variants_db, storage, "bucket", io.StringIO())
    assert third["already_done"] == 3 and third["to_process"] == []
    assert len(storage.puts) > written


def test_backfill_redoes_an_original_whose_recorded_variant_is_missing(variants_db):
    storage = _seed_backfill(variants_db)
    backfill.run(_args(apply=True), variants_db, storage, "bucket", io.StringIO())
    del storage.objects["DEM/v1/demo_pics-2/w400.webp"]
    result = backfill.run(_args(), variants_db, storage, "bucket", io.StringIO())
    assert result["to_process"] == ["DEM/demo_pics-2.jpg"]
