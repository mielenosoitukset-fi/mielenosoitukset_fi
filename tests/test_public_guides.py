from pathlib import Path

INFORMATION = Path(__file__).resolve().parents[1] / "frontend/src/app/information"


def test_public_guides_are_accessible_without_login(client):
    response = client.get("/ohjeet")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Selkeät ohjeet kaikille järjestäjille" in body
    assert "Ohjekeskus" in body
    assert "Jos ilmoituksen lähetys ei mene heti läpi" in body
    assert "yritä tarvittaessa uudelleen" in body
    assert "vähintään 1200 × 675 pikseliä" in body
    assert "Jätä reunavaraa: esikatselu voi rajata ylä- ja alareunaa</li>" in body
    assert "Esikatselussa näkyy oma kuvasi, muuten automaattinen kuva." in body


def test_submit_page_links_to_guides_for_submission_help(client):
    response = client.get("/submit")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'href="/ohjeet#submit-help"' in body or 'href="/ohjeet/#submit-help"' in body
    assert "Jos lähetys takkuaa, katso ohjeet" in body
    assert "Vaakasuuntainen kuva näkyy parhaiten" in body


def test_react_guides_say_how_link_previews_show_the_picture():
    finnish = (INFORMATION / "GuidesContent.tsx").read_text(encoding="utf-8")
    english = (INFORMATION / "en.tsx").read_text(encoding="utf-8")

    assert "/> Jätä reunavaraa: esikatselu voi rajata ylä- ja alareunaa</li>" in finnish
    assert "<p>Esikatselussa näkyy oma kuvasi, muuten automaattinen kuva.</p>" in finnish
    assert "/> Leave margins: previews may crop the top and bottom</li>" in english
    assert "<p>Previews show your own picture, or else an automatic one.</p>" in english
