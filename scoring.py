"""
Point scoring for Total Battle Chest Tracker

This is the ONLY place chest points are calculated. The public reports
(database_manager.py) and the leadership reports (members_manager.py) both
call it, so the same chests always give the same total.
"""

import re

DEFAULT_POINTS = 10

# OCR sometimes picks up only the chest's name, with no source. These are
# not real entries and score nothing.
CHEST_NAME_PREFIXES = {
    'fire chest', 'stone chest', 'barbarian chest', 'bone chest',
    'cobra chest', 'orc chest', 'elegant chest', 'infernal chest',
    'mayan chest', 'gnome workshop chest', "gladiator's chest"
}


def is_ocr_garbage(chest_type):
    """True for entries that are OCR noise rather than a real chest."""
    return (
        len(chest_type) < 3
        or chest_type.startswith('From:')
        or chest_type in ('Clan', 'lar')
        or chest_type.lower() in CHEST_NAME_PREFIXES
    )


def source_of(chest_type):
    """'Fire Chest - Level 20 Crypt' -> 'Level 20 Crypt'"""
    return chest_type.split(' - ', 1)[1] if ' - ' in chest_type else chest_type


def _fix_ocr_digits(text):
    """Fix the letter o read in place of a zero: 'Level 2o' -> 'Level 20'"""
    return re.sub(r'(?<=\d)o\b', '0', text)


def points_for(chest_type, point_values):
    """Points for ONE chest, given its full stored type and the 'points'
    section of config.json."""
    if is_ocr_garbage(chest_type) or is_ocr_garbage(source_of(chest_type)):
        return 0

    lookup = {name.lower(): value for name, value in point_values.items()}
    full = _fix_ocr_digits(chest_type).lower()
    source = source_of(full)

    # 1. Exact match on the source, then on the whole text
    for candidate in (source, full):
        if candidate in lookup:
            return lookup[candidate]

    # 2. Truncated or slightly longer text, e.g. "...of the Ancients"
    #    against a configured "...of the Ancient"
    for name, value in lookup.items():
        if name.startswith(source) or source.startswith(name):
            return value

    # 3. The chest's own name, e.g. "Mimic Chest - <unlisted source>"
    if ' - ' in full:
        chest_name = full.split(' - ', 1)[0]
        if chest_name in lookup:
            return lookup[chest_name]

    return DEFAULT_POINTS


def total_points(chest_counts, point_values):
    """Total for a {chest_type: count} dictionary."""
    return sum(
        points_for(chest_type, point_values) * count
        for chest_type, count in chest_counts.items()
    )
