from pathlib import Path


FOLLOW_TEMPLATES = (
    Path("mielenosoitukset_fi/templates/detail.html"),
    Path("mielenosoitukset_fi/templates/organizations/details.html"),
)


def test_public_follow_failures_use_shared_safe_feedback():
    for template in FOLLOW_TEMPLATES:
        source = template.read_text(encoding="utf-8")

        assert "Seurannan päivittäminen epäonnistui" in source
        assert 'displayFlashMessage(' in source
        assert "|tojson" in source
        assert "alert(" not in source


def test_removal_link_without_token_says_address_was_not_removed():
    screen = Path("frontend/src/app/FollowScreen.tsx").read_text(encoding="utf-8")
    copy = Path("frontend/src/app/follow.ts").read_text(encoding="utf-8")

    assert "message?.text ?? (confirming ? c.badLink : c.removeBad)" in screen
    assert "joten osoitettasi ei ole poistettu" in copy
    assert "so your address has not been removed" in copy
