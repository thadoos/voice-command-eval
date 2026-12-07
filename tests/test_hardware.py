import sys

import pytest

import run
from vce.hardware import detect_hardware


def commands(outputs):
    def fake(args):
        if args[0] not in outputs:
            raise FileNotFoundError(args[0])
        value = outputs[args[0]]
        return value[args[-1]] if isinstance(value, dict) else value
    return fake


def test_apple_silicon():
    mac = {"sysctl": {"machdep.cpu.brand_string": "Apple M3 Pro\n", "hw.memsize": "19327352832\n"}}
    assert detect_hardware("Darwin", commands(mac)) == "M3 Pro 18GB"


def test_nvidia_card():
    pc = {"nvidia-smi": "NVIDIA GeForce RTX 5070, 12227\n"}
    assert detect_hardware("Windows", commands(pc)) == "RTX 5070 12GB"


def test_unknown_machine_is_not_guessed():
    assert detect_hardware("Windows", commands({})) is None
    assert detect_hardware("Linux", commands({"nvidia-smi": ""})) is None


def test_run_asks_for_a_label_when_none_can_be_found(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run.py", "--model", "qwen3-8b-local"])
    monkeypatch.setattr(run, "load_dotenv", lambda path: None)
    monkeypatch.delenv("VCE_HARDWARE", raising=False)
    monkeypatch.setattr(run, "detect_hardware", lambda: None)
    with pytest.raises(SystemExit):
        run.main()
    assert "--hardware" in capsys.readouterr().err
