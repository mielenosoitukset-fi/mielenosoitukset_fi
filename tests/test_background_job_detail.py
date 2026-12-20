from datetime import timedelta

from mielenosoitukset_fi.utils.time_utils import utcnow


class _JobManagerStub:
    def __init__(self, runs):
        self.runs = runs
        self.calls = []

    def get_job_info(self, job_key):
        if job_key != "example_job":
            raise KeyError(job_key)
        return {
            "key": job_key,
            "name": "Example job",
            "description": "Background job detail test",
            "enabled": True,
            "allow_manual_trigger": True,
            "trigger_args": {"minutes": 15},
            "next_run_at": utcnow() + timedelta(minutes=15),
            "last_run_started_at": utcnow(),
            "last_run_status": "success",
            "last_message": "Completed",
        }

    def count_runs(self, job_key):
        assert job_key == "example_job"
        return len(self.runs)

    def get_recent_runs(self, job_key, *, limit, skip):
        assert job_key == "example_job"
        self.calls.append({"limit": limit, "skip": skip})
        return self.runs[skip : skip + limit]

    def get_run(self, job_key, run_id):
        assert job_key == "example_job"
        return next((run for run in self.runs if run["id"] == run_id), None)


def test_background_job_detail_uses_shared_server_pagination(
    app, admin_client
):
    now = utcnow()
    runs = [
        {
            "id": f"run-{index}",
            "started_at": now - timedelta(minutes=index),
            "duration_seconds": index / 10,
            "triggered_by": "scheduler",
            "status": "success",
            "message": f"Run {index}",
            "metadata": {},
            "trace": None,
        }
        for index in range(45)
    ]
    manager = _JobManagerStub(runs)
    app.extensions["job_manager"] = manager

    response = admin_client.get(
        "/admin/background-jobs/example_job?page=2&per_page=20&run_id=run-21"
    )

    assert response.status_code == 200
    assert manager.calls == [{"limit": 20, "skip": 20}]
    html = response.get_data(as_text=True)
    assert "Näytetään 21–40 / 45 kirjauksesta" in html
    assert "Sivu 2 / 3" in html
    assert "page=1" in html
    assert "page=3" in html
    assert "per_page=20" in html
    assert "run_id=run-21" in html
    assert 'class="admin-data-view__footer admin-pagination"' in html


def test_background_job_detail_normalizes_legacy_page_size(app, admin_client):
    manager = _JobManagerStub([])
    app.extensions["job_manager"] = manager

    response = admin_client.get(
        "/admin/background-jobs/example_job?limit=25&page=99"
    )

    assert response.status_code == 200
    assert manager.calls == [{"limit": 20, "skip": 0}]
    html = response.get_data(as_text=True)
    assert "Ei lokitapahtumia" in html
    assert "Sivu 1 / 1" in html


def test_background_job_detail_keeps_selected_run_visible_off_page(
    app, admin_client
):
    now = utcnow()
    runs = [
        {
            "id": f"run-{index}",
            "started_at": now - timedelta(minutes=index),
            "status": "success",
        }
        for index in range(25)
    ]
    manager = _JobManagerStub(runs)
    app.extensions["job_manager"] = manager

    response = admin_client.get(
        "/admin/background-jobs/example_job?page=2&per_page=20&run_id=run-1"
    )

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert '<option value="run-1" selected>' in html


def test_background_job_detail_lists_every_recorded_change_with_before_and_after(
    app, admin_client, db
):
    now = utcnow()
    app.extensions["job_manager"] = _JobManagerStub(
        [{"id": "run-1", "started_at": now, "status": "success"}]
    )
    db.background_job_changes.delete_many({"job_key": "example_job"})
    db.background_job_changes.insert_many(
        [
            {
                "at": now,
                "job_key": "example_job",
                "run_id": "run-1",
                "collection": "cases",
                "op": "update",
                "doc_ids": ["c1"],
                "docs": [
                    {"id": "c1", "kind": "update",
                     "fields": [{"field": "status", "before": "open", "after": "closed"}]}
                ],
                "outcome": {"ok": True, "n": 1},
            },
            {
                "at": now,
                "job_key": "example_job",
                "run_id": "run-2",
                "collection": "tickets",
                "op": "delete",
                "doc_ids": ["t1"],
                "docs": [{"id": "t1", "kind": "delete", "fields": [{"field": "title", "before": "Muu"}]}],
                "outcome": {"ok": True, "n": 1},
            },
        ]
    )

    html = admin_client.get("/admin/background-jobs/example_job").get_data(as_text=True)
    assert "Kaikki työn tekemät muutokset" in html
    assert "<code>cases</code>" in html and "<code>tickets</code>" in html
    assert "open" in html and "closed" in html
    assert "1 kirjausta, 1 asiakirjaa" in html

    filtered = admin_client.get(
        "/admin/background-jobs/example_job?run_id=run-1&collection=cases"
    ).get_data(as_text=True)
    assert "<code>cases</code>" in filtered
    assert "<code>tickets</code></span>" not in filtered


def test_background_job_detail_change_limit_and_object_id_links(app, admin_client, db):
    from bson import ObjectId

    app.extensions["job_manager"] = _JobManagerStub([])
    db.background_job_changes.delete_many({"job_key": "example_job"})
    demo_id = ObjectId()
    db.background_job_changes.insert_one(
        {
            "at": utcnow(),
            "job_key": "example_job",
            "run_id": "run-9",
            "collection": "demonstrations",
            "op": "update",
            "doc_ids": [demo_id],
            "docs": [{"id": demo_id, "kind": "update", "fields": [{"field": "hide", "before": False, "after": True}]}],
            "outcome": {"ok": True, "n": 1},
        }
    )
    for value in ("5000", "-3", "abc"):
        response = admin_client.get(f"/admin/background-jobs/example_job?changes={value}")
        assert response.status_code == 200
    assert f"/admin/demo/{demo_id}" in response.get_data(as_text=True) or str(demo_id) in response.get_data(as_text=True)


def test_background_job_detail_hides_field_values_from_viewers_without_manage_right(app, db, seeded_data):
    from bson import ObjectId

    from tests.conftest import _client_for_user, _user_doc

    app.extensions["job_manager"] = _JobManagerStub([])
    db.background_job_changes.delete_many({"job_key": "example_job"})
    db.background_job_changes.insert_one(
        {
            "at": utcnow(), "job_key": "example_job", "run_id": "run-1", "collection": "secretcoll",
            "op": "update", "doc_ids": ["x"],
            "docs": [{"id": "x", "kind": "update", "fields": [{"field": "f", "before": "hemmetti", "after": "b"}]}],
            "outcome": {"ok": True, "n": 1},
        }
    )
    viewer_id = ObjectId()
    db.users.insert_one(_user_doc(
        f"viewer-{str(viewer_id)[-6:]}", f"viewer-{str(viewer_id)[-6:]}@example.test",
        "ViewerPass1!", _id=viewer_id, role="admin", global_permissions=["VIEW_BACKGROUND_JOBS"],
    ))
    html = _client_for_user(app, viewer_id).get("/admin/background-jobs/example_job").get_data(as_text=True)
    assert "hemmetti" not in html and "secretcoll" not in html
    assert "Tarkat muutokset vaativat" in html
