from types import SimpleNamespace

from mielenosoitukset_fi.utils.demo_slugs import (
    demo_slug_is_available,
    normalize_demo_slug,
    recurring_child_slug,
)
from mielenosoitukset_fi.utils.media_helpers import (
    get_demo_cover_image,
    get_demo_gallery_images,
)


class _RecordingCollection:
    def __init__(self, document=None):
        self.document = document
        self.queries = []

    def find_one(self, query, projection=None):
        self.queries.append((query, projection))
        return self.document


def test_normalize_demo_slug_returns_none_when_nothing_is_left():
    for value in (None, "", "   ", "!?.,:;-_", "Мир 平和"):
        assert normalize_demo_slug(value) is None


def test_normalize_demo_slug_lowercases_and_hyphenates():
    assert normalize_demo_slug("Ilmasto Marssi Ääni!") == "ilmasto-marssi-aani"
    assert normalize_demo_slug("  --Rauha & Työ__2030 / Åbo--  ") == (
        "rauha-tyo-2030-abo"
    )


def test_normalize_demo_slug_cuts_to_160_characters():
    assert normalize_demo_slug("a" * 160) == "a" * 160
    assert normalize_demo_slug("a" * 200) == "a" * 160


def test_normalize_demo_slug_has_no_trailing_hyphen_after_cut():
    assert normalize_demo_slug("a" * 159 + " bcd") == "a" * 159


def test_demo_slug_is_available_without_query_for_empty_slug():
    for slug in (None, ""):
        collection = _RecordingCollection({"_id": "demo-1"})

        assert demo_slug_is_available(collection, slug) is True
        assert collection.queries == []


def test_demo_slug_is_available_reflects_lookup_result():
    taken = _RecordingCollection({"_id": "demo-1"})
    free = _RecordingCollection()

    assert demo_slug_is_available(taken, "esimerkki") is False
    assert demo_slug_is_available(free, "esimerkki") is True
    assert taken.queries == [({"slug": "esimerkki"}, {"_id": 1})]
    assert free.queries == [({"slug": "esimerkki"}, {"_id": 1})]


def test_demo_slug_is_available_excludes_given_id():
    collection = _RecordingCollection()

    assert demo_slug_is_available(collection, "esimerkki", exclude_id="demo-1")
    assert collection.queries == [
        ({"slug": "esimerkki", "_id": {"$ne": "demo-1"}}, {"_id": 1})
    ]


def test_recurring_child_slug_joins_parent_and_date():
    assert recurring_child_slug("Viikoittainen Mielenosoitus!", "2030-05-17") == (
        "viikoittainen-mielenosoitus-2030-05-17"
    )


def test_recurring_child_slug_returns_none_when_a_part_is_missing():
    for parent in (None, "", "   ", "!!!"):
        assert recurring_child_slug(parent, "2030-05-17") is None
    for occurrence_date in (None, "", "   "):
        assert recurring_child_slug("esimerkki", occurrence_date) is None


def _gallery_fields():
    return {
        "preview_image": "preview.png",
        "cover_image": "cover-image.png",
        "cover_picture": "cover-picture.png",
        "img": "img.png",
        "images": ["legacy.png"],
        "gallery_images": ["gallery-2.png", "gallery-1.png"],
    }


_ORDERED_IMAGES = [
    "gallery-2.png",
    "gallery-1.png",
    "legacy.png",
    "img.png",
    "cover-picture.png",
    "cover-image.png",
    "preview.png",
]


def test_get_demo_gallery_images_keeps_field_order_for_dict_and_object():
    assert get_demo_gallery_images(_gallery_fields()) == _ORDERED_IMAGES
    assert get_demo_gallery_images(SimpleNamespace(**_gallery_fields())) == (
        _ORDERED_IMAGES
    )


def test_get_demo_gallery_images_strips_and_drops_empty_and_duplicates():
    demo = {
        "gallery_images": [" one.png ", "", "   ", None, "one.png"],
        "images": ("two.png", "one.png"),
        "img": "  two.png\n",
    }

    assert get_demo_gallery_images(demo) == ["one.png", "two.png"]


def test_get_demo_gallery_images_accepts_string_and_collections():
    demo = {
        "gallery_images": "string.png",
        "images": ["list.png"],
        "img": ("tuple.png",),
        "cover_picture": {"set.png"},
    }

    assert get_demo_gallery_images(demo) == [
        "string.png",
        "list.png",
        "tuple.png",
        "set.png",
    ]


def test_get_demo_gallery_images_ignores_other_value_types():
    demo = {
        "gallery_images": {"url": "mapping.png"},
        "images": 7,
        "img": True,
        "cover_picture": b"bytes.png",
        "cover_image": "kept.png",
    }

    assert get_demo_gallery_images(demo) == ["kept.png"]


def test_get_demo_gallery_images_can_leave_out_preview():
    for demo in (_gallery_fields(), SimpleNamespace(**_gallery_fields())):
        assert get_demo_gallery_images(demo, include_preview=False) == (
            _ORDERED_IMAGES[:-1]
        )


def test_get_demo_cover_image_returns_first_gallery_image():
    assert get_demo_cover_image(_gallery_fields()) == "gallery-2.png"
    assert get_demo_cover_image({"preview_image": " preview.png "}) == "preview.png"


def test_get_demo_cover_image_returns_hash_without_images():
    for demo in ({}, SimpleNamespace(), {"gallery_images": ["  "], "img": None}):
        assert get_demo_cover_image(demo) == "#"
