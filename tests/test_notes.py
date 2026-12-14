from terrafound.cli import _placeholder_defaults


def plan(defaults: dict, values: dict) -> dict:
    return {"variables": {k: {"value": v} for k, v in values.items()},
            "configuration": {"root_module": {"variables": {k: {"default": v} for k, v in defaults.items()}}}}


def test_placeholder_default_in_use_is_noted():
    # Shape of `terraform show -json` for variables, checked against terraform 1.14.
    notes = _placeholder_defaults(plan(
        {"image_sha": "unknown", "passed": "changeme", "region": "us-east-1", "token": "TODO"},
        {"image_sha": "unknown", "passed": "real", "region": "us-east-1", "token": "TODO"}))
    assert len(notes) == 2
    assert notes[0].startswith("`var.image_sha` uses its default, `'unknown'`")
    assert notes[1].startswith("`var.token` uses its default, `'TODO'`")


def test_no_plan_no_notes():
    assert _placeholder_defaults(None) == []
    assert _placeholder_defaults(plan({"n": 3}, {"n": 3})) == []
