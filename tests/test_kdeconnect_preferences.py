"""Verify KDE Connect preferences without contacting or pairing devices."""

import pytest

from helpers.portable_preferences import desired_text, normalize, selected_preferences


def test_kdeconnect_preserves_unrelated_configuration():
    original = "[General]\nname=Old\nkeyAlgorithm=RSA\ncustomDevices=192.0.2.1\n[Other]\nkeep=yes\n"
    wanted = {"General.name": "Workstation", "General.customDevices": "192.0.2.10, 192.0.2.11"}
    updated = desired_text("kdeconnect", original, wanted)
    assert "keyAlgorithm=RSA\n" in updated
    assert "[Other]\nkeep=yes\n" in updated
    assert selected_preferences("kdeconnect", updated) == wanted
    assert desired_text("kdeconnect", updated, wanted) == updated


@pytest.mark.parametrize("options", [{"General.keyAlgorithm": "EC"}, {"General.name": "test\nkey=bad"},
                                      {"General.customDevices": "https://example.test"}, {"General.customDevices": "@Invalid()"}])
def test_invalid_kdeconnect_settings(options):
    with pytest.raises(ValueError):
        normalize({"kdeconnect": options})
