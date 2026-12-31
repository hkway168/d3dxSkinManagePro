# -*- coding: utf-8 -*-

import pytest

from module import updater


@pytest.mark.parametrize("text, expected", [
    ("v1.3.2", (1, 3, 2)),
    ("V 1.3", (1, 3)),
    ("1.3.2-fix", (1, 3, 2)),
    ("2", (2,)),
    ("beta", None),
    ("", None),
    (None, None),
])
def test_parse_version(text, expected):
    assert updater.parse_version(text) == expected


@pytest.mark.parametrize("latest, current, expected", [
    ("v1.3.5", "1.3.4", True),
    ("v1.4", "1.3.9", True),
    ("v1.3.4", "1.3.4", False),
    ("v1.3", "1.3.0", False),
    ("v1.3.0.1", "1.3", True),
    ("v1.3.3", "1.3.4", False),
    ("v1.10.0", "1.9.9", True),
    ("nightly", "1.3.4", False),
])
def test_is_newer(latest, current, expected):
    assert updater.is_newer(latest, current) is expected
