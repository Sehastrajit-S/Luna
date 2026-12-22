"""One name per thing, for the Visual intelligence object memory.

The vision model names the same object differently from frame to frame ("eyeglasses", "glasses",
"pair of glasses"), so names are normalized before they are compared, voted on or stored:
lowercase, filler words and size adjectives dropped, plurals made singular, and synonyms mapped
to one canonical name. Names too vague to be worth remembering ("object", "white thing", "text")
are recognized here too, and so are generic names ("box", "container") that may stand in for a
more specific one at the same spot.
"""
from __future__ import annotations

import re

PEOPLE = {"person", "people", "man", "woman", "boy", "girl", "child", "kid", "guy", "lady", "human", "face", "user",
          "hand", "arm", "finger", "head", "leg", "foot", "feet"}

# Canonical name for common synonyms (after lowercasing, singular, filler removed).
SYNONYMS = {
    "eyeglass": "glasses", "eyeglasses": "glasses", "spectacles": "glasses", "pair of glasses": "glasses",
    "reading glasses": "glasses",
    "lamp shade": "lampshade",
    "trashcan": "trash can", "garbage can": "trash can", "bin": "trash can", "waste basket": "trash can",
    "wastebasket": "trash can", "garbage bin": "trash can", "trash bin": "trash can", "waste bin": "trash can",
    "cell phone": "phone", "cellphone": "phone", "mobile phone": "phone", "smartphone": "phone", "iphone": "phone",
    "mobile": "phone",
    "laptop computer": "laptop", "notebook computer": "laptop",
    "television": "tv", "tv screen": "tv",
    "sofa": "couch",
    "headphone": "headphones", "headset": "headphones",
    "remote control": "remote", "tv remote": "remote",
    "book shelf": "bookshelf", "bookcase": "bookshelf",
    "christmas tree": "christmas tree", "xmas tree": "christmas tree",
    "computer monitor": "monitor", "computer screen": "monitor", "screen": "monitor",
    "computer mouse": "mouse", "keyboard": "keyboard", "computer keyboard": "keyboard",
    "office chair": "chair", "desk chair": "chair", "gaming chair": "chair",
    "tshirt": "t-shirt", "tee shirt": "t-shirt", "t shirt": "t-shirt", "flip flop": "flip-flops",
    "flip flops": "flip-flops",
    "plant pot": "potted plant", "houseplant": "potted plant", "house plant": "potted plant",
    "water bottle": "bottle", "plastic bottle": "bottle",
    "coffee mug": "mug", "coffee cup": "mug",
    "cardboard box": "box", "carton": "box",
    "pile of clothes": "clothes", "clothing": "clothes", "garment": "clothes", "clothes pile": "clothes",
    "hanging clothes": "clothes", "clothes hanging": "clothes",
    "back pack": "backpack", "rucksack": "backpack",
}

# Words that never name a thing on their own.
_FILLER = {"a", "an", "the", "some", "small", "large", "big", "little", "tiny", "huge", "mini"}
# "bed with black comforter" → "bed": what follows these words describes the thing, it isn't the thing.
_DESCRIBED_BY = re.compile(r"\s+(?:with|on|in|at|near|next to|by|under|behind|hanging on|full of)\s+.*$")
_COLORS = {"white", "black", "gray", "grey", "red", "green", "blue", "yellow", "orange", "purple", "pink", "brown",
           "beige", "silver", "gold", "dark", "light", "clear", "transparent", "colorful", "colored", "striped"}
# Names that aren't a thing worth remembering: parts of the room, light, unreadable bits.
_VAGUE = {"object", "thing", "item", "stuff", "something", "unknown", "text", "writing", "letters", "words", "logo",
          "label", "sign", "light", "lights", "shadow", "reflection", "glare", "wall", "floor", "ceiling", "background",
          "corner", "door frame", "window frame", "surface", "area", "sand", "dust", "pattern", "texture", "blur",
          "noise", "image", "picture area", "room", "space"}
# Names so unspecific they may stand in for any more specific one at the same spot ("device" there is the
# "speaker"). Concrete words like box, bag or container are NOT generic: a trash can isn't a "black box".
GENERIC = {"object", "thing", "item", "stuff", "device", "gadget", "furniture", "electronic", "electronics"}
_IRREGULAR = {"shelves": "shelf", "knives": "knife", "leaves": "leaf", "loaves": "loaf", "wolves": "wolf",
              "scarves": "scarf", "halves": "half", "mice": "mouse", "geese": "goose", "teeth": "tooth"}
# Plural-looking names that are already singular.
_KEEP_S = {"glasses", "headphones", "earphones", "earbuds", "pants", "jeans", "shorts", "scissors", "clothes",
           "sunglasses", "binoculars", "tongs", "pliers", "slippers", "flip-flops", "sneakers", "trousers", "leggings",
           "goggles", "tweezers", "series", "species", "dress", "glass", "grass", "class", "chess", "bus", "cactus",
           "lens", "canvas", "flip-flops", "mattress", "address", "compass", "harness", "iris", "tennis", "speakers", "drawers",
           "blinds", "curtains", "stairs", "boots", "shoes", "socks", "gloves", "chopsticks", "dumbbells", "weights"}


def _singular(word: str) -> str:
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if word.endswith("'s"):                   # a possessive ("reese's"), not a plural
        return word
    if word in _KEEP_S or len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def canonical(label: str) -> str:
    """'Pair of Eyeglasses' → 'glasses'; 'small Christmas trees' → 'christmas tree'; 'Trash-can' → 'trash can'."""
    text = re.sub(r"[^\w\s']", " ", str(label or "").lower().replace("-", " ")).replace("_", " ")
    text = " ".join(w for w in text.split() if w not in _FILLER)
    if text in SYNONYMS:
        return SYNONYMS[text]
    text = _DESCRIBED_BY.sub("", text)
    # "can of nuts" → "nut can", "pile of papers" → "paper pile": the thing is the first part, its contents name it.
    if " of " in f" {text} ":
        head, _, rest = text.partition(" of ")
        if head in ("pair", "set") and rest:     # "pair of eyeglasses" is the eyeglasses
            text = rest
        elif head and rest:
            rest = rest.split()
            text = " ".join(rest[:-1] + [_singular(rest[-1]), head])
    words = text.split()
    if not words:
        return ""
    phrase = " ".join(words)
    if phrase in SYNONYMS:
        return SYNONYMS[phrase]
    if phrase in _KEEP_S:
        return phrase
    words[-1] = _singular(words[-1])        # the head noun is the last word: "coffee mugs" → "coffee mug"
    phrase = " ".join(words)
    return SYNONYMS.get(phrase, phrase)[:40]


def _core(name: str) -> list[str]:
    """The words of a canonical name that aren't colors: 'black bag' → ['bag']."""
    return [w for w in name.split() if w not in _COLORS]


def is_person(name: str) -> bool:
    return bool(set(canonical(name).split()) & PEOPLE)


def is_vague(name: str) -> bool:
    """Not worth remembering: 'object', 'white thing', 'text', 'wall', a color alone, a person."""
    name = canonical(name)
    core = _core(name)
    if not core or is_person(name):
        return True
    return " ".join(core) in _VAGUE or all(w in _VAGUE for w in core)


def is_generic(name: str) -> bool:
    core = _core(canonical(name))
    return bool(core) and core[-1] in GENERIC


def compatible(a: str, b: str) -> bool:
    """Could these two names be the same thing? Same canonical name, the same object with or without a color
    ('bag' / 'black bag'), or one is a generic name for the other ('box' / 'shoe box', 'container' / 'jar')."""
    a, b = canonical(a), canonical(b)
    if not a or not b:
        return False
    if a == b:
        return True
    ca, cb = _core(a), _core(b)
    if ca and cb and ca[-1] == cb[-1]:            # same head noun: "bag" / "black bag" / "gym bag"
        return True
    return is_generic(a) or is_generic(b)
