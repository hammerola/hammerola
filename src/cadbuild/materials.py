#!/usr/bin/env python3
"""The materials a catalogue entry may name, and what each one looks like.

`"material": "brushed-aluminum"` in parts() is how a part is drawn in the
viewer's Studio mode and in the standalone GLB; the ordinary view paints by
kind and does not read it.

A value is what the view document carries for it (`views.shaped_document`):
`color` in sRGB, the glTF factors (`metalness`, `roughness`, `clearcoat`,
`clearcoatRoughness`, `transmission`, `ior`) and, where the real surface has
one, `grain`: a relief of period `size` and height `depth`, both in
millimetres of the part, `noise` the same every way and `brushed` drawn out
along the part's longest side.
"""


def _noise(size, depth):
    return {"type": "noise", "size": size, "depth": depth}


def _brushed(size, depth):
    return {"type": "brushed", "size": size, "depth": depth}


def _surface(color, metalness, roughness, **more):
    return {"color": color, "metalness": metalness, "roughness": roughness,
            **more}


MATERIALS = {
    # Polished metals.
    "chrome": _surface("#fafafa", 1.0, 0.05),
    "polished-steel": _surface("#e8e8eb", 1.0, 0.1),
    "polished-aluminum": _surface("#f5f6f6", 1.0, 0.1),
    "gold": _surface("#ffe496", 1.0, 0.1),
    "copper": _surface("#fad1c2", 1.0, 0.15),
    "brass": _surface("#f2e6b2", 1.0, 0.15),
    # Matte and brushed metals.
    "stainless-steel": _surface("#e8e8eb", 1.0, 0.4,
                                grain=_brushed(0.15, 0.006)),
    "brushed-aluminum": _surface("#f5f6f6", 1.0, 0.35,
                                 grain=_brushed(0.15, 0.008)),
    "cast-iron": _surface("#adadb0", 0.9, 0.7, grain=_noise(0.6, 0.08)),
    "titanium": _surface("#cfc9c4", 1.0, 0.45, grain=_brushed(0.15, 0.006)),
    "galvanized": _surface("#e0e0e6", 0.8, 0.5),
    # Plastics.
    "plastic-glossy": _surface("#e8e8e8", 0.0, 0.4),
    "plastic-matte": _surface("#e8e8e8", 0.0, 0.6, grain=_noise(0.3, 0.025)),
    "abs-black": _surface("#404040", 0.0, 0.4, grain=_noise(0.3, 0.02)),
    "nylon": _surface("#f2f0eb", 0.0, 0.55, grain=_noise(0.25, 0.02)),
    "acrylic-clear": _surface("#ffffff", 0.0, 0.0, transmission=0.95,
                              ior=1.49),
    # Glass.
    "glass-clear": _surface("#ffffff", 0.0, 0.0, transmission=1.0, ior=1.52),
    "glass-tinted": _surface("#cce8f2", 0.0, 0.0, transmission=0.9, ior=1.52),
    "glass-frosted": _surface("#ffffff", 0.0, 0.3, transmission=0.85,
                              ior=1.52),
    # Rubber.
    "rubber-black": _surface("#4f4f4f", 0.0, 0.9, grain=_noise(0.3, 0.02)),
    "rubber-gray": _surface("#a1a1a1", 0.0, 0.85, grain=_noise(0.3, 0.02)),
    "rubber-red": _surface("#d95959", 0.0, 0.8, grain=_noise(0.3, 0.02)),
    # Painted surfaces.
    "paint-matte": _surface("#e8e8e8", 0.0, 0.7, grain=_noise(0.4, 0.015)),
    "paint-glossy": _surface("#e8e8e8", 0.0, 0.15),
    "paint-metallic": _surface("#e8e8e8", 0.5, 0.25),
    "car-paint": _surface("#e80000", 0.5, 0.2, clearcoat=1.0,
                          clearcoatRoughness=0.03),
    # Natural and other.
    "ceramic-white": _surface("#fafaf7", 0.0, 0.1),
    "carbon-fiber": _surface("#404040", 0.3, 0.35),
    "concrete": _surface("#d4d1cc", 0.0, 0.85, grain=_noise(0.6, 0.1)),
}
