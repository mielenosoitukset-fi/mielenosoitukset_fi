"""Admin links between demonstrations that are practically the same event."""
from bson import ObjectId

from mielenosoitukset_fi.utils import related_demos


def _post(admin_client, demo_id, action, **form):
    return admin_client.post(f"/admin/demo/{demo_id}/related/{action}", data=form, follow_redirects=False)


def _ids(db, demo_id):
    return related_demos.related_ids(db.demonstrations.find_one({"_id": ObjectId(str(demo_id))}))


def test_target_parsing_accepts_urls_slugs_and_numbers():
    parse = related_demos._identifier_from_text
    assert parse("https://mielenosoitukset.fi/demonstration/66fec0de7f843d954b25b34e/children?occurrence=fridays-for-future-74") == "fridays-for-future-74"
    assert parse("https://mielenosoitukset.fi/demonstration/6b16e57c1ccdfcdd7f4d01ca") == "6b16e57c1ccdfcdd7f4d01ca"
    assert parse("fridays-for-future-74") == "fridays-for-future-74"
    assert parse("42") == "42"
    assert parse("   ") is None


def test_link_is_symmetric_and_audited(admin_client, db, seeded_data):
    first, second = seeded_data["demo_id"], seeded_data["pending_demo_id"]
    response = _post(admin_client, first, "add", target=str(second))
    assert response.status_code == 302
    assert ObjectId(str(second)) in _ids(db, first)
    assert ObjectId(str(first)) in _ids(db, second)
    for demo_id in (first, second):
        row = db.demo_audit_logs.find_one({"demo_id": str(demo_id), "action": "related_demo_linked"})
        assert row and row["details"]["related_demo_id"] in {str(first), str(second)}
    # Linking again changes nothing and adds no duplicate.
    _post(admin_client, first, "add", target=str(second))
    assert _ids(db, first).count(ObjectId(str(second))) == 1
    assert db.demo_audit_logs.count_documents({"demo_id": str(first), "action": "related_demo_linked"}) == 1


def test_command_center_lists_links_and_removal_clears_both_sides(admin_client, db, seeded_data):
    first, second = seeded_data["demo_id"], seeded_data["pending_demo_id"]
    _post(admin_client, first, "add", target=f"https://mielenosoitukset.fi/demonstration/{second}")
    page = admin_client.get(f"/admin/demo/command-center/{first}").get_data(as_text=True)
    assert "Liittyy mielenosoitukseen" in page
    assert f"/admin/demo/command-center/{second}" in page
    _post(admin_client, first, "remove", target_id=str(second))
    assert _ids(db, first) == [] and _ids(db, second) == []
    assert db.demo_audit_logs.count_documents({"action": "related_demo_unlinked"}) == 2


def test_cannot_link_to_itself_or_unknown_demo(admin_client, db, seeded_data):
    first = seeded_data["demo_id"]
    _post(admin_client, first, "add", target=str(first))
    _post(admin_client, first, "add", target=str(ObjectId()))
    _post(admin_client, first, "add", target="not-a-demo-anywhere")
    assert _ids(db, first) == []


def test_limit_of_related_demos(db):
    ids = [db.demonstrations.insert_one({"title": f"Demo {i}"}).inserted_id for i in range(related_demos.MAX_RELATED + 1)]
    for other in ids[1:related_demos.MAX_RELATED + 1]:
        related_demos.link(db, ids[0], other)
    extra = db.demonstrations.insert_one({"title": "Extra"}).inserted_id
    try:
        related_demos.link(db, ids[0], extra)
    except related_demos.RelatedDemoError:
        pass
    else:
        raise AssertionError("eleventh link accepted")
    assert extra not in related_demos.related_ids(db.demonstrations.find_one({"_id": ids[0]}))


def test_detail_urls_and_messages_carry_related_copy(app):
    from mielenosoitukset_fi.utils.react_detail import detail_messages, detail_urls
    with app.test_request_context("/"):
        assert detail_messages()["relatedTo"] == "Liittyy mielenosoitukseen"
        assert detail_urls()["detailPrefix"].endswith("/demonstration/")


def test_merge_moves_links_to_primary_and_dead_entries_can_be_removed(admin_client, db):
    primary, secondary, other = (db.demonstrations.insert_one({"title": name}).inserted_id for name in ("P", "S", "O"))
    related_demos.link(db, secondary, other)
    db.demonstrations.delete_one({"_id": secondary})
    related_demos.repoint_after_merge(db, primary, [secondary])
    assert related_demos.related_ids(db.demonstrations.find_one({"_id": other})) == [primary]
    assert related_demos.related_ids(db.demonstrations.find_one({"_id": primary})) == [other]
    # A dead entry (target deleted some other way) is removable from the UI.
    ghost = ObjectId()
    db.demonstrations.update_one({"_id": primary}, {"$addToSet": {"related_demos": ghost}})
    _post(admin_client, primary, "remove", target_id=str(ghost))
    assert ghost not in related_demos.related_ids(db.demonstrations.find_one({"_id": primary}))
