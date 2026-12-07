import pytest


@pytest.fixture
def case_dict():
    def make(**over):
        base = {"id": "x1", "utterance": "open settings",
                "targets": [{"id": "t_settings", "name": "Settings", "in_viewport": True}],
                "expected": {"route": "command", "target": "t_settings"},
                "set": "general", "screen_type": "settings", "source": "synthetic"}
        return base | over
    return make
