import socket

import pytest

import serve


def test_running_sees_a_listening_server():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        assert serve.running(port)
    assert not serve.running(port)


def test_refuses_when_a_server_is_already_running(monkeypatch):
    monkeypatch.setattr(serve, "running", lambda: True)
    with pytest.raises(SystemExit, match="already running"):
        serve.main([])


@pytest.mark.parametrize("argv, wanted", [([], "8192"), (["--context-length", "16384"], "16384")])
def test_starts_ollama_with_the_context_length(monkeypatch, argv, wanted):
    started = {}
    monkeypatch.setattr(serve, "running", lambda: False)
    monkeypatch.setattr(serve.shutil, "which", lambda name: name)
    monkeypatch.setattr(serve.subprocess, "call", lambda command, env: started.update(command=command, env=env) or 0)
    assert serve.main(argv) == 0
    assert started["command"] == ["ollama", "serve"]
    assert started["env"]["OLLAMA_CONTEXT_LENGTH"] == wanted
