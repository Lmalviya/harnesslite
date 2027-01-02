import pytest

from harnesslite.config import DEFAULT_MAX_TURNS, ConfigError, Flags, load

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


@pytest.mark.parametrize(
    ("flag", "env", "expected"),
    [
        (None, {}, DEFAULT_MAX_TURNS),
        (None, {"HARNESSLITE_MAX_TURNS": "7"}, 7),
        (3, {"HARNESSLITE_MAX_TURNS": "7"}, 3),
    ],
)
def test_max_turns(flag: int | None, env: dict[str, str], expected: int) -> None:
    assert load(Flags(max_turns=flag), {**ENV, **env}).max_turns == expected


@pytest.mark.parametrize("value", ["0", "-1", "sk-secret"])
def test_invalid_max_turns_is_named_but_not_shown(value: str) -> None:
    with pytest.raises(ConfigError, match="HARNESSLITE_MAX_TURNS") as error:
        load(Flags(), {**ENV, "HARNESSLITE_MAX_TURNS": value})
    assert value not in str(error.value).replace("greater than 0", "")
