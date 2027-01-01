"""Direct tests for ``BaseModel`` and the storage retry helper."""

import importlib.util
import sys
import time
import types
from pathlib import Path

from bson import ObjectId

PACKAGE = Path(__file__).resolve().parents[1] / "mielenosoitukset_fi"


def _stand_in(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


def _load_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeDatabaseManager:
    def get_instance(self):
        return self

    def get_db(self):
        return object()


class FakeConfig:
    ACCESS_KEY = None
    S3_SECRET_KEY = None
    ENDPOINT_URL = None


class SilentLogger:
    def info(self, message):
        pass

    warning = error = info


def _load_modules_under_test():
    """Load the modules from their files so that importing reaches no service."""
    names = [
        "boto3",
        "botocore.exceptions",
        "PIL",
        "config",
        "mielenosoitukset_fi.utils.logger",
        "mielenosoitukset_fi.database_manager",
        "mielenosoitukset_fi.utils.database",
    ]
    saved = {name: sys.modules.get(name) for name in names}
    stand_ins = [
        _stand_in("boto3", client=lambda *args, **kwargs: object()),
        _stand_in("botocore.exceptions", NoCredentialsError=Exception, ClientError=Exception),
        _stand_in("PIL", Image=None, ImageOps=None),
        _stand_in("config", Config=FakeConfig),
        _stand_in("mielenosoitukset_fi.utils.logger", logger=SilentLogger()),
        _stand_in("mielenosoitukset_fi.database_manager", DatabaseManager=FakeDatabaseManager),
    ]
    try:
        for module in stand_ins:
            sys.modules[module.__name__] = module
        # The real helper module, loaded on top of the fake database manager.
        sys.modules["mielenosoitukset_fi.utils.database"] = _load_file(
            "mielenosoitukset_fi.utils.database", PACKAGE / "utils" / "database.py"
        )
        base_model = _load_file("base_model_under_test", PACKAGE / "utils" / "classes" / "BaseModel.py")
        s3 = _load_file("s3_under_test", PACKAGE / "utils" / "s3.py")
    finally:
        for name, original in saved.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original
    return base_model.BaseModel, s3.retry_with_graze


BaseModel, retry_with_graze = _load_modules_under_test()


class Record(BaseModel):
    def __init__(self, **fields):
        self.__dict__.update(fields)


ID_TEXT = "0123456789abcdef01234567"
OTHER_ID_TEXT = "89abcdef0123456789abcdef"


def test_from_dict_converts_string_id_without_changing_input():
    data = {"_id": ID_TEXT, "title": "Example event", "count": 3}

    record = Record.from_dict(data)

    assert isinstance(record._id, ObjectId)
    assert record._id == ObjectId(ID_TEXT)
    assert record.title == "Example event"
    assert record.count == 3
    assert data == {"_id": ID_TEXT, "title": "Example event", "count": 3}


def test_to_dict_returns_object_id_without_changing_instance():
    record = Record(_id=ID_TEXT, title="Example event")

    data = record.to_dict()

    assert isinstance(data["_id"], ObjectId)
    assert data["_id"] == ObjectId(ID_TEXT)
    assert data["title"] == "Example event"
    assert record._id == ID_TEXT


def test_to_dict_json_stringifies_top_level_and_nested_object_ids():
    record = Record(
        _id=ObjectId(ID_TEXT),
        owner_id=ObjectId(OTHER_ID_TEXT),
        nested={"ref": ObjectId(OTHER_ID_TEXT), "items": [{"ref": ObjectId(ID_TEXT)}]},
        refs=[ObjectId(ID_TEXT)],
    )

    data = record.to_dict(json=True)

    assert data == {
        "_id": ID_TEXT,
        "owner_id": OTHER_ID_TEXT,
        "nested": {"ref": OTHER_ID_TEXT, "items": [{"ref": ID_TEXT}]},
        "refs": [ID_TEXT],
    }


def test_retry_returns_first_result_and_passes_arguments_through():
    calls = []
    result = object()

    def succeed(*args, **kwargs):
        calls.append((args, kwargs))
        return result

    returned = retry_with_graze(max_retries=3, delay=5)(succeed)("a", 2, key="value")

    assert returned is result
    assert calls == [(("a", 2), {"key": "value"})]


def test_retry_stops_at_first_success_after_a_failure():
    outcomes = [RuntimeError("made-up failure"), "first success", "second success"]
    waits = []

    def flaky():
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    real_sleep = time.sleep
    time.sleep = waits.append
    try:
        returned = retry_with_graze(max_retries=3, delay=5)(flaky)()
    finally:
        time.sleep = real_sleep

    assert returned == "first success"
    assert outcomes == ["second success"]
    assert waits == [5]


def test_retry_backs_off_and_returns_none_when_every_try_fails():
    calls = []
    waits = []

    def fail():
        calls.append(True)
        raise RuntimeError("made-up failure")

    real_sleep = time.sleep
    time.sleep = waits.append
    try:
        returned = retry_with_graze(max_retries=3, delay=5)(fail)()
    finally:
        time.sleep = real_sleep

    assert returned is None
    assert len(calls) == 3
    assert waits == [5, 10]
