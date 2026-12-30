import json

from mielenosoitukset_fi.utils import public_cache


class _Answer:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_invalidation_posts_token_and_id(app):
    seen = {}

    def opener(request, timeout):
        seen["url"], seen["token"], seen["body"] = request.full_url, request.get_header("X-cache-token"), json.loads(request.data)
        return _Answer(200)

    secret = "s" * 40
    with app.app_context():
        app.config.update(TESTING=False, SECRET_KEY=secret)
        try:
            assert public_cache.invalidate_public_demo("64b7f0f0f0f0f0f0f0f0f0f0", opener=opener) is True
        finally:
            app.config["TESTING"] = True
    assert seen["url"] == "http://127.0.0.1:8091/internal/cache/demonstration"
    assert seen["token"] == public_cache.invalidation_token(secret)
    assert seen["body"] == {"id": "64b7f0f0f0f0f0f0f0f0f0f0"}


def test_invalidation_is_best_effort_and_off_in_tests(app):
    def failing(request, timeout):
        raise OSError("connection refused")

    with app.app_context():
        # TESTING is on: nothing is sent.
        assert public_cache.invalidate_public_demo("64b7f0f0f0f0f0f0f0f0f0f0", opener=failing) is False
        app.config.update(TESTING=False, SECRET_KEY="s" * 40)
        try:
            assert public_cache.invalidate_public_demo("64b7f0f0f0f0f0f0f0f0f0f0", opener=failing) is False
            app.config["GO_CACHE_INVALIDATE"] = False
            assert public_cache.invalidate_public_demo("x", opener=lambda *a, **k: _Answer(200)) is False
        finally:
            app.config.update(TESTING=True, GO_CACHE_INVALIDATE=None)
