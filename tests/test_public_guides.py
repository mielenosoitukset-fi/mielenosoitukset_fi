def test_public_guides_are_accessible_without_login(client):
    response = client.get("/ohjeet")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Selkeät ohjeet kaikille järjestäjille" in body
    assert "Ohjekeskus" in body
    assert "Jos ilmoituksen lähetys ei mene heti läpi" in body
    assert "yritä tarvittaessa uudelleen" in body
    assert "vähintään 1200 × 675 pikseliä" in body
    assert "erillistä automaattista esikatselukuvaa" in body


def test_submit_page_links_to_guides_for_submission_help(client):
    response = client.get("/submit")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'href="/ohjeet#submit-help"' in body or 'href="/ohjeet/#submit-help"' in body
    assert "Jos lähetys takkuaa, katso ohjeet" in body
    assert "vähintään 1200 × 675 px" in body


def test_public_guides_show_version_and_history(client):
    from mielenosoitukset_fi.utils import public_guides

    body = client.get("/ohjeet").get_data(as_text=True)
    newest = public_guides.GUIDE_VERSIONS[0]
    assert f"Ohjeiden versio {newest['version']}" in body
    assert 'id="guide-history"' in body
    assert "Mitä ohjeissa on muutettu" in body
    for entry in public_guides.GUIDE_VERSIONS:
        assert f"Versio {entry['version']}," in body


def test_public_guide_versions_are_ordered_and_valid():
    from mielenosoitukset_fi.utils import public_guides

    numbers = [entry["version"] for entry in public_guides.GUIDE_VERSIONS]
    assert numbers == sorted(numbers, reverse=True) and len(set(numbers)) == len(numbers)
    dates = [entry["date"] for entry in public_guides.GUIDE_VERSIONS]
    assert dates == sorted(dates, reverse=True)
    for entry in public_guides.versions_for_page():
        assert entry["changes"] and entry["date_fi"].count(".") == 2


def test_public_guides_have_one_main_landmark_and_plain_terms(client):
    body = client.get("/ohjeet").get_data(as_text=True)
    assert body.count("<main") == 1
    for jargon in ("WebP", "16:9", "PNG"):
        assert jargon not in body
