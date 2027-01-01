import pytest

from harnesslite.config import ConfigError, Flags, load

ENV = {"HARNESSLITE_API_URL": "http://env", "HARNESSLITE_MODEL": "env-model"}


def test_environment_is_used_without_flags() -> None:
    config = load(Flags(), ENV)
    assert (config.api_url, config.model) == ("http://env", "env-model")
    assert config.api_key is None


def test_flags_win_over_environment() -> None:
    config = load(Flags("http://flag", "flag-model"), ENV)
    assert (config.api_url, config.model) == ("http://flag", "flag-model")


@pytest.mark.parametrize(
    ("missing", "flag"),
    [("HARNESSLITE_API_URL", "--api-url"), ("HARNESSLITE_MODEL", "--model")],
)
def test_missing_setting_says_what_to_set(missing: str, flag: str) -> None:
    env = {name: value for name, value in ENV.items() if name != missing}
    with pytest.raises(ConfigError) as error:
        load(Flags(), env)
    assert missing in str(error.value)
    assert flag in str(error.value)


def test_key_comes_from_environment_and_is_not_in_repr() -> None:
    config = load(Flags(), {**ENV, "HARNESSLITE_API_KEY": "sk-secret"})
    assert config.api_key == "sk-secret"
    assert "sk-secret" not in repr(config)
