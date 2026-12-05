"""The shared inherited palette editor applied to level-up card elements."""

import copy

from ky_bot.design.embed_styling import validate as validate_style

TARGETS = {
    "overall": "Overall palette",
    "header": "Floral artwork",
    "title": "Card heading",
    "body": "Member name",
    "accent": "Frame & accent",
}


def validate(value):
    value = validate_style(value)
    if value and set(value["overrides"]) - (TARGETS.keys() - {"overall"}):
        raise ValueError("Choose an available level-up card color element.")
    return value


def seed(value=None, palettes=None, colors=None):
    state = copy.deepcopy(validate(value)) or dict(
        version=2, overall=dict(mode="silver_neon", palette=None), overrides={}, saved={}, colors={}
    )
    state["saved"] = (palettes or {}) | state["saved"]
    state["colors"] = (colors or {}) | state["colors"]
    return validate(state)
