"""Tests des détecteurs sur des captures étiquetées (non publiées : images du jeu).

Captures : $DEEPVALE_FIXTURES (défaut /data/screenshots/fixtures), étiquettes dans labels.json :
  {"capture.jpg": {"bag_pct": 65, "sell_prompt": "sell", "bag_full_banner": false,
                   "stones": true, "sell_platform": false, "in_field": true}, ...}
Seules les clés présentes sont vérifiées. Sans captures, les tests sont ignorés.
"""
import json
import os

import cv2
import pytest

import vision

FIX = os.environ.get("DEEPVALE_FIXTURES", "/data/screenshots/fixtures")
LABELS = os.path.join(FIX, "labels.json")
CASES = json.load(open(LABELS)) if os.path.exists(LABELS) else {}

pytestmark = pytest.mark.skipif(not CASES, reason="pas de captures étiquetées")


def _img(name):
    img = cv2.imread(os.path.join(FIX, name))
    assert img is not None, name
    return img


def _cases(key):
    return [(n, lab[key]) for n, lab in sorted(CASES.items()) if key in lab]


@pytest.mark.parametrize("name,expected", _cases("bag_pct"))
def test_bag_pct(name, expected):
    pct, conf = vision.bag_fill(_img(name))
    assert conf >= 0.9
    assert abs(pct - expected) <= 8


@pytest.mark.parametrize("name,expected", _cases("sell_prompt"))
def test_sell_prompt(name, expected):
    assert vision.sell_prompt(_img(name))[0] == expected


@pytest.mark.parametrize("name,expected", _cases("bag_full_banner"))
def test_bag_full_banner(name, expected):
    assert vision.bag_full_banner(_img(name))[0] == expected


@pytest.mark.parametrize("name,expected", _cases("stones"))
def test_stones(name, expected):
    assert (vision.find(_img(name), "stones", 0.68)[0] is not None) == expected


@pytest.mark.parametrize("name,expected", _cases("sell_platform"))
def test_sell_platform(name, expected):
    assert (vision.find(_img(name), "sell_platform", 0.8)[0] is not None) == expected


@pytest.mark.parametrize("name,expected", _cases("in_field"))
def test_in_field(name, expected):
    assert (vision.purple_ratio(_img(name)) > 0.10) == expected
