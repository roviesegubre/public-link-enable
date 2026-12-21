from public_link_enable import __version__, healthcheck


def test_healthcheck() -> None:
    result = healthcheck()
    assert result["status"] == "ok"
    assert result["version"] == __version__
