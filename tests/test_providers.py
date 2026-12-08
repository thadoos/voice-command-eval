from vce.adapters import CallResult
from vce.cases import Case
from vce.jev import design_sha
from vce.models import ModelConfig
from vce.prompt import Parsed
from vce.providers import prompt_version_for
from vce.records import read_records
from vce.runner import pending_calls, run_calls, setup_for

CHAT = ModelConfig(key="m", provider="ollama", base_url="http://x/v1", model="m", tier="small", runs_on="mac")
JEV = ModelConfig(key="jev", provider="typesafe", base_url="https://api.typesafe.ai/v1", model="jev-1.14.0",
                  tier="hosted", runs_on="hosted")


def setup(model, version):
    return setup_for(model, condition="whole_page", temperature=0.0, prompt_version=version,
                     hardware="test", info={})


def test_chat_fingerprints_are_unchanged(tmp_path, case_dict):
    made = setup(CHAT, "route_v2")
    pending = pending_calls(CHAT, [Case(**case_dict())], made, tmp_path, 1, "route_v2")
    assert (pending[0].request_sha, made["prompt_sha"]) == ("d21f9fa1870b43c4", "030c9e79be24")


def test_jev_calls_are_logged_and_reused(tmp_path, case_dict):
    cases, made = [Case(**case_dict())], setup(JEV, "jev_v1")
    assert made["prompt_sha"] == design_sha("jev_v1")
    pending = pending_calls(JEV, cases, made, tmp_path, 1, "jev_v1")

    def call(*args):
        return CallResult(parsed=Parsed(route="other", target="none"), valid=True, latency_ms=5,
                          probabilities={"is_command": 0.1})

    path = run_calls(JEV, None, pending, setup=made, run_id="r", runs_dir=tmp_path,
                     prompt_version="jev_v1", info={}, call=call)
    record = list(read_records(path))[0]
    assert record["method"] == "jev_api" and record["probabilities"] == {"is_command": 0.1}
    assert pending_calls(JEV, cases, made, tmp_path, 1, "jev_v1") == []


def test_each_kind_of_model_takes_its_own_wording():
    assert prompt_version_for(JEV, "route_v1") == "jev_v1"
    assert prompt_version_for(JEV, "route_v1", "jev_v2") == "jev_v2"
    assert prompt_version_for(CHAT, "route_v1", "jev_v2") == "route_v1"


def test_jev_designs_do_not_share_results():
    assert setup(JEV, "jev_v1")["prompt_sha"] != setup(JEV, "jev_v2")["prompt_sha"]


def test_temperature_does_not_split_jev_results():
    made = setup_for(JEV, condition="whole_page", temperature=0.7, prompt_version="jev_v1", hardware=None, info={})
    assert made["temperature"] == 0.0
