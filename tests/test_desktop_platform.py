from flashcard_guru_remote.desktop.platform_info import (
    anki_supports_send_to_guruowl,
    detect_platform,
    parse_anki_version_tuple,
)


def test_parse_anki_version():
    assert parse_anki_version_tuple("23.10") == (23, 10)
    assert parse_anki_version_tuple("25.02.1") == (25, 2, 1)
    assert parse_anki_version_tuple("2.1.66") == (2, 1, 66)


def test_anki_supports_send_gate():
    assert anki_supports_send_to_guruowl("23.10") is True
    assert anki_supports_send_to_guruowl("23.10.1") is True
    assert anki_supports_send_to_guruowl("24.11") is True
    assert anki_supports_send_to_guruowl("25.07") is True
    assert anki_supports_send_to_guruowl("23.9") is False
    assert anki_supports_send_to_guruowl("2.1.66") is False


def test_detect_platform_known():
    assert detect_platform() in {"mac", "win", "linux"}
