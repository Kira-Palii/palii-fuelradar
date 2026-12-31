from fuelradar.security import hash_token, new_token


def test_tokens_are_unique_and_long_enough() -> None:
    assert new_token() != new_token()
    assert len(new_token()) >= 30


def test_hash_is_stable_and_fits_the_column() -> None:
    assert hash_token("abc") == hash_token("abc")
    assert hash_token("abc") != hash_token("abd")
    assert len(hash_token("abc")) == 64


def test_hash_does_not_contain_the_token() -> None:
    assert "secret" not in hash_token("secret")
