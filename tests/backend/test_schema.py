from backend.schema import SCHEMA_PATH, build_schema, render_schema


def test_generated_schema_is_up_to_date() -> None:
    committed = SCHEMA_PATH.read_text(encoding="utf-8")
    assert committed == render_schema(), (
        "run `uv run python -m backend.schema` then `npm --prefix web run gen:types`"
    )


def test_schema_names_every_server_message() -> None:
    names = set(build_schema()["$defs"])
    assert {
        "Snapshot",
        "EventMessage",
        "CatchUpReply",
        "ManagerAnswer",
        "ErrorMessage",
        "SendMessage",
        "CatchUp",
        "Event",
    } <= names
