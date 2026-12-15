from terrafound.addr import parse as P
from terrafound.plan import Pending
from terrafound.stateonly import patch


class FakeTf:
    def __init__(self, resources: list[dict]):
        self.state = {"version": 4, "serial": 1, "resources": resources}
        self.state_edits: dict[str, set[str]] = {}
        self.written = None

    def read_state(self) -> dict:
        return self.state

    def write_state(self, state: dict) -> None:
        self.written = state


def res(type_: str, name: str, attrs: dict) -> dict:
    return {"mode": "managed", "type": type_, "name": name, "instances": [{"attributes": attrs}]}


def pending(address: str, type_: str, after: dict, after_unknown: dict | None = None) -> Pending:
    return Pending(address, P(address), type_, "registry.terraform.io/hashicorp/aws", after, after_unknown or {},
                   None, None)


def attrs_of(tf: FakeTf) -> dict:
    return tf.written["resources"][0]["instances"][0]["attributes"]


def test_task_definition_keeps_skip_destroy_for_a_replace():
    # The provider's Delete reads skip_destroy from state, including for the old object in a replace.
    tf = FakeTf([res("aws_ecs_task_definition", "app", {"family": "app", "skip_destroy": False,
                                                        "track_latest": False})])
    p = pending("aws_ecs_task_definition.app", "aws_ecs_task_definition",
                {"family": "app", "skip_destroy": True, "track_latest": True})
    assert patch(tf, {p.address: p}, {p.address}) == 2
    assert attrs_of(tf)["skip_destroy"] is True
    assert attrs_of(tf)["track_latest"] is True
    assert tf.state_edits == {p.address: {"skip_destroy", "track_latest"}}


def test_known_nested_block_is_set():
    block = [{"strategy": "Rolling", "preferences": [{"min_healthy_percentage": 50}], "triggers": ["tag"]}]
    tf = FakeTf([res("aws_autoscaling_group", "web", {"name": "web", "force_delete": False,
                                                      "wait_for_capacity_timeout": "10m", "instance_refresh": []})])
    p = pending("aws_autoscaling_group.web", "aws_autoscaling_group",
                {"name": "web", "force_delete": True, "wait_for_capacity_timeout": "0", "instance_refresh": block},
                # What terraform 1.14 and provider 6.54 write for a known instance_refresh block: truthy.
                {"instance_refresh": [{"preferences": [{"alarm_specification": []}], "triggers": [False]}]})
    assert patch(tf, {p.address: p}, {p.address}) == 3
    a = attrs_of(tf)
    assert (a["force_delete"], a["wait_for_capacity_timeout"], a["instance_refresh"]) == (True, "0", block)


def test_nested_block_with_an_unknown_value_is_left_alone():
    tf = FakeTf([res("aws_athena_database", "logs", {"name": "logs", "encryption_configuration": []})])
    p = pending("aws_athena_database.logs", "aws_athena_database",
                {"name": "logs", "encryption_configuration": [{"encryption_option": "SSE_KMS", "kms_key": None}]},
                {"encryption_configuration": [{"kms_key": True}]})
    assert patch(tf, {p.address: p}, {p.address}) == 0
    assert tf.written is None


def test_unset_computed_argument_is_left_alone():
    # allow_overwrite is Optional+Computed: when the config omits it, the plan has it unknown.
    tf = FakeTf([res("aws_route53_record", "www", {"name": "www", "allow_overwrite": None})])
    p = pending("aws_route53_record.www", "aws_route53_record", {"name": "www"}, {"allow_overwrite": True})
    assert patch(tf, {p.address: p}, {p.address}) == 0


def test_athena_create_time_inputs_are_set():
    tf = FakeTf([res("aws_athena_database", "logs", {"name": "logs", "bucket": None, "workgroup": None,
                                                     "force_destroy": False})])
    p = pending("aws_athena_database.logs", "aws_athena_database",
                {"name": "logs", "bucket": "results", "workgroup": "analytics", "force_destroy": True})
    assert patch(tf, {p.address: p}, {p.address}) == 3
    assert {k: attrs_of(tf)[k] for k in ("bucket", "workgroup", "force_destroy")} == {
        "bucket": "results", "workgroup": "analytics", "force_destroy": True}


def launch_template(default: int, latest: int) -> FakeTf:
    return FakeTf([res("aws_launch_template", "web", {"id": "lt-0web", "default_version": default,
                                                     "latest_version": latest, "update_default_version": None})])


LT = "aws_launch_template.web"


def test_update_default_version_is_set_when_the_default_is_the_latest():
    tf = launch_template(4, 4)
    p = pending(LT, "aws_launch_template", {"update_default_version": True})
    assert patch(tf, {p.address: p}, {p.address}) == 1
    assert attrs_of(tf)["update_default_version"] is True
    assert tf.state_edits == {LT: {"update_default_version"}}


def test_update_default_version_is_left_when_an_apply_would_move_the_default(capsys):
    # An apply would call ModifyLaunchTemplate with DefaultVersion 5, so the plan has to show it.
    tf = launch_template(3, 5)
    p = pending(LT, "aws_launch_template", {"update_default_version": True})
    assert patch(tf, {p.address: p}, {p.address}) == 0
    assert tf.written is None and tf.state_edits == {}
    assert "left update_default_version for the plan to show" in capsys.readouterr().err


def test_update_default_version_false_is_always_set():
    # With false, an update calls neither CreateLaunchTemplateVersion nor ModifyLaunchTemplate.
    tf = launch_template(3, 5)
    p = pending(LT, "aws_launch_template", {"update_default_version": False})
    assert patch(tf, {p.address: p}, {p.address}) == 1
    assert attrs_of(tf)["update_default_version"] is False
