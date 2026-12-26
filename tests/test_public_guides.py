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
    assert (
        "Linkin esikatselussa (esimerkiksi somessa ja pikaviesteissä) kuva voidaan rajata kuvasuhteeseen noin 1,91:1, jolloin ylä- ja alareunasta jää hieman pois. "
        "Pidä siksi tärkeä sisältö irti ylä- ja alareunoista."
    ) in body
    assert (
        "Oma kuvasi näkyy myös linkin esikatselussa. "
        "Ilman omaa kuvaa käytetään automaattisesti tehtyä esikatselukuvaa."
    ) in body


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

    assert (
        "<p>Linkin esikatselussa (esimerkiksi somessa ja pikaviesteissä) kuva voidaan rajata kuvasuhteeseen noin 1,91:1, jolloin ylä- ja alareunasta jää hieman pois. "
        "Pidä siksi tärkeä sisältö irti ylä- ja alareunoista.</p>"
    ) in finnish
    assert (
        "<p>Oma kuvasi näkyy myös linkin esikatselussa. "
        "Ilman omaa kuvaa käytetään automaattisesti tehtyä esikatselukuvaa.</p>"
    ) in finnish
    assert (
        "<p>A link preview (for example on social media or in a messaging app) may crop the picture to about 1.91:1, which cuts a little from the top and the bottom. "
        "Keep important content away from those edges.</p>"
    ) in english
    assert (
        "<p>Your own picture is also shown in link previews. "
        "Without one, an automatically made preview picture is used.</p>"
    ) in english
