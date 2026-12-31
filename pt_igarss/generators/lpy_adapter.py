"""LPy tree generator adapter (external generator: openalea.lpy).

LPy (https://lpy.readthedocs.io) is an L-system framework built on
openalea.plantgl; it is an EXTERNAL, user-supplied generator invoked through
this adapter, not redistributed here (CeCILL-licensed, GPL-compatible; this
repo stays MIT). It requires a dedicated environment with openalea.lpy
installed (see README); in environments without it the "lpy" generator is
simply not registered.

Presets (the tree-code dictionary): the generator takes an optional
user-supplied dictionary (see pt_igarss.dictionary) mapping tree codes to
parameter overrides. Per tree, `default_params(tree_code)` resolves the
dictionary entry (exact TREE_CODE match, else GENERAL) and layers it over
the built-in defaults: built-in factory defaults < dictionary entry <
module params. The dictionary entry's "preset" key (generic|fir) selects
the template; it cannot be set via module params (ERROR). Without a
dictionary, every tree uses the generic preset's built-in defaults.

- generic: stochastic spreading tree. Main-axis internode lengths are
  precomputed per tree (jittered, normalized to sum to exactly HT) and
  embedded in the .lpy source as a LENGTHS list; each trunk node at or above
  crown_base draws 0-3 branches with scattered rolls and per-branch
  angle/length jitter, lateral length following a peakable u^a (1-u)^b
  profile (profile_a/profile_b); order-2 sub-branches; leaf sprays at every
  lateral node. Tuned 2026-12-27 against the old-repo SST demo hardwoods.
- fir: whorled conifer. Fixed whorls of n_whorl near-horizontal branches
  per node with cumulative droop, crown lateral length following a peakable
  u^a (1-u)^b profile over the crown span (profile_a/profile_b; legacy
  linear fall-off from the crown base when unset), bare trunk below the
  crown base, narrow needle leaves. Tuned 2026-12-27 against the old-repo
  SST demo conifers.

Both presets are stochastic but seeded: the same seed reproduces the same
tree exactly (rule draws via random.seed() rendered into the source;
generic LENGTHS via a numpy generator seeded with the same seed).

How generation works, per tree:
1. Render the preset's .lpy template from DBH/HT/params to a temp file.
2. Derive the L-system, interpret it to a PlantGL scene.
3. Walk the derived L-string and the scene in parallel. The walk is
   data-driven, not count-based: each scene shape is classified by its
   unwrapped base geometry type (Sphere = @O marker, Cylinder = F wood,
   Extrusion = Sweep leaf blade, whose slice count varies). Walk rules:
   Internode = [Cylinder, Sphere] (marker = end node), Leaf = [Sphere,
   Extrusion...], Apex/Done = [Sphere]. Any deviation raises, and generate()
   reports ERROR (never raises).
4. Sample points on the tessellated cylinders (trunk/branch labels) and
   leaf blades (foliage label), area-weighted; build the SWC skeleton from
   the Internode markers (woody skeleton only; leaves are not skeleton
   nodes).

Turtle semantics learned the hard way (verified by probes, do not "fix"):
- Roll must come BEFORE pitch for azimuthal radiation: `/(roll) +(angle)`
  spreads branches; `+(angle) /(roll)` leaves the heading unchanged.
- Droop past horizontal is `+(d)`, not `-(d)` (pitch axis inverts after a
  near-90 degree pitch).
- `produce` executes at most once per rule application: if/elif branches
  each with their own produce work; loops of produce calls do not
  concatenate (whorl brackets are therefore rendered literally).
- Sweep leaves need NURBS curves with >= 4 control points defined at module
  level (3-point lists segfault PlantGL); leaf extent along the heading
  equals the Sweep `length` argument.

Known approximations (flagged for the owner): HT is exact on the main axis
(enforced at runtime); DBH is approximate (flare + taper); allometry is one
parameter set per preset, not measured species data; generation costs
roughly 7-15 s per tree at the default density (tessellation-bound).
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import openalea.plantgl.all as pgl
from openalea.lpy import Lsystem, generateScene

from pt_igarss.dictionary import DESCRIPTION_KEY, resolve_entry
from pt_igarss.generators.base import (
    STATUS_ERROR,
    STATUS_SUCCESS,
    GeneratorResult,
    PointCloud,
    TreeGenerator,
    TreeRecord,
)
from pt_igarss.registry import register_generator
from pt_igarss.skeleton import ROOT_PARENT, SwcSkeleton

SURFACE_TRUNK = "trunk"
SURFACE_BRANCH = "branch"
SURFACE_FOLIAGE = "foliage"

HEIGHT_EPS_M = 1e-6  # tolerance on the crown-within-HT runtime check

# Parameters shared by both presets (identical values).
COMMON_DEFAULTS: dict[str, Any] = {
    "points_per_m2": 500.0,
    "seed": 0,
    "flare": 1.0,  # base radius as a multiple of DBH/2; 1.0 keeps realized
    # DBH exact when breast height falls inside the first internode
    "marker": 0.01,  # interpretation marker sphere radius, metres
    "leaf_jitter": 0.3,
    "leaf_angle": 55.0,  # leaf opening angle from the branch axis, degrees
    "leaf_angle_jitter": 15.0,
    "leaves_per_node": None,  # leaves per leaf site (order-1/2 node+terminal);
    # None = legacy literal counts (4/3/2/2); set an int to render that many
    # brackets per site at even roll spacing
    # Per-class sampling density multipliers (default 1.0 = uniform per area).
    # The old-repo SST generator samples stem points much more densely per
    # m2 than foliage points; these factors emulate that so point fractions
    # can match inventory-style clouds while leaf area stays large.
    "trunk_density_factor": 1.0,
    "branch_density_factor": 1.0,
    "foliage_density_factor": 1.0,
}

# Generic preset: stochastic spreading tree. Tuned 2026-12-27 against the
# old-repo SST demo hardwoods (examples/plot_demo trees 001/002); per-code
# overrides live in examples/sst_demo_dictionary.json.
GENERIC_DEFAULTS: dict[str, Any] = {
    "n_seg": 14,
    "crown_base": 0.24,  # no laterals below this fraction of HT (snaps to
    # internode boundaries); 0.0 = legacy behaviour (laterals at every node)
    "profile_a": 1.6,  # lateral-length profile u^a (1-u)^b over the trunk,
    "profile_b": 1.0,  # u = (age+1)/(n_seg+1); peak at u = a/(a+b).
    # None, None = legacy age_taper formula
    "length_jitter": 0.2,
    "w0": 0.05,  # branch-count weights for 0/1/2/3 branches per trunk node
    "w1": 0.10,
    "w2": 0.30,
    "w3": 0.55,
    "angle": 68.0,  # branch angle from vertical, degrees
    "angle_jitter": 15.0,
    "len_jitter": 0.25,  # per-branch length jitter
    "lat_len": 0.82,  # lateral internode length as a multiple of parent length
    "lat_rad": 0.65,
    "lat_taper": 0.7,
    "main_taper": 0.8,
    "age_taper": 0.65,  # legacy lateral length reduction (used only when
    # profile_a/profile_b are None)
    "lat_seg": 3,
    "order2_len_frac": 0.6,
    "order2_angle": 50.0,
    "lat_rad2": 0.6,
    "lat2_seg": 1,
    "lat_taper2": 0.7,
    "leaf_size_frac": 0.020,  # leaf length as a fraction of HT
    "leaf_width_factor": 1.0,
}

# Fir preset: whorled conifer. Tuned 2026-12-27 against the old-repo SST demo
# conifers (examples/plot_demo tree 003; tree 004 overrides in
# examples/sst_demo_dictionary.json).
FIR_DEFAULTS: dict[str, Any] = {
    "n_seg": 13,
    "crown_base": 0.30,  # no whorls below this fraction of HT (snaps to
    # internode boundaries)
    "profile_a": 0.25,  # lateral-length profile u^a (1-u)^b over the crown,
    "profile_b": 1.0,  # u = (rel-crown_base)/(1-crown_base); None, None =
    # legacy linear fall-off from the crown base
    "crown_radius_frac": 0.14,  # max lateral length as a fraction of HT
    "n_whorl": 8,
    "whorl_prob": 1.0,
    "branch_angle": 88.0,  # near-horizontal, degrees from vertical
    "angle_jitter": 8.0,
    "roll_jitter": 15.0,
    "lat_seg": 2,
    "lat_rad": 0.07,
    "lat_taper": 0.75,
    "main_taper": 0.92,
    "order2_len_frac": 0.5,
    "order2_angle": 55.0,
    "lat_rad2": 0.12,
    "lat2_seg": 1,
    "lat_taper2": 0.7,
    "droop": 2.0,  # cumulative downward pitch per lateral internode, degrees
    "droop2": 3.0,
    "leaf_size_frac": 0.024,  # needles: small fraction of HT
    "leaf_width_factor": 0.4,  # narrow blades
}

PRESET_DEFAULTS = {"generic": GENERIC_DEFAULTS, "fir": FIR_DEFAULTS}

# The two preset templates share the curves block and the interpretation
# section; keep them in sync when editing one.
_CURVES = """nerve = NurbsCurve2D(ctrlPointList=Point3Array([(0, 0, 1), (0.33, 0.06, 1), (0.66, -0.06, 1), (1, 0, 1)]))
section = NurbsCurve2D(ctrlPointList=Point3Array([(0, -0.5, 1), (0.33, 0, 1), (0.66, 0, 1), (1, 0.5, 1)]))
wcurve = NurbsCurve2D(ctrlPointList=Point3Array([(0, 0.15, 1), (0.33, 0.5, 1), (0.66, 0.5, 1), (1, 0.15, 1)]))
width = QuantisedFunction(wcurve)"""

_INTERPRETATION = """interpretation:
Internode(l, r, order) --> _(r) F(l, r) @O({marker})
Leaf(s) --> @O({marker}) ;(2) Sweep(nerve, section, s, s * 0.1, s * {leaf_width_factor}, width)
Apex(age, l, r, order) --> @O({marker})
Done --> @O({marker})"""

GENERIC_TEMPLATE = """import random
from openalea.plantgl.all import NurbsCurve2D, Point3Array, QuantisedFunction

random.seed({seed})

LENGTHS = {lengths}

""" + _CURVES + """

module Apex(age, length, radius, order), Internode(length, radius, order), Leaf(size), Done

Axiom: Internode(LENGTHS[0], {r0}, 0) Apex(0, LENGTHS[1], {r0}, 0)

derivation length: {n_iter}

production:
Apex(age, l, r, order) :
    if order == 0:
        if age < {n_seg}:
            if (age + 1) / {n_seg_plus_1} >= {crown_base}:
                nb = random.choices([0, 1, 2, 3], weights=[{w0}, {w1}, {w2}, {w3}])[0]
                ll = {ll_expr}
                r1 = random.uniform(0.0, 360.0)
                r2 = r1 + random.uniform(120.0, 240.0)
                r3 = r1 + random.uniform(100.0, 140.0)
                r4 = r1 + random.uniform(220.0, 260.0)
                a1 = {angle} + random.uniform(-{angle_jitter}, {angle_jitter})
                a2 = {angle} + random.uniform(-{angle_jitter}, {angle_jitter})
                a3 = {angle} + random.uniform(-{angle_jitter}, {angle_jitter})
                l1 = ll * random.uniform(1 - {len_jitter}, 1 + {len_jitter})
                l2 = ll * random.uniform(1 - {len_jitter}, 1 + {len_jitter})
                l3 = ll * random.uniform(1 - {len_jitter}, 1 + {len_jitter})
                if nb == 0:
                    produce Internode(l, r, 0) Apex(age + 1, LENGTHS[age + 2], r * {main_taper}, 0)
                elif nb == 1:
                    produce [/(r1) +(a1) Apex(0, l1, r * {lat_rad}, 1)] Internode(l, r, 0) Apex(age + 1, LENGTHS[age + 2], r * {main_taper}, 0)
                elif nb == 2:
                    produce [/(r1) +(a1) Apex(0, l1, r * {lat_rad}, 1)] [/(r2) +(a2) Apex(0, l2, r * {lat_rad}, 1)] Internode(l, r, 0) Apex(age + 1, LENGTHS[age + 2], r * {main_taper}, 0)
                else:
                    produce [/(r1) +(a1) Apex(0, l1, r * {lat_rad}, 1)] [/(r2) +(a2) Apex(0, l2, r * {lat_rad}, 1)] [/(r3) +(a3) Apex(0, l3, r * {lat_rad}, 1)] Internode(l, r, 0) Apex(age + 1, LENGTHS[age + 2], r * {main_taper}, 0)
            else:
                produce Internode(l, r, 0) Apex(age + 1, LENGTHS[age + 2], r * {main_taper}, 0)
        else:
            produce Done
    elif order == 1:
        if age < {lat_seg}:
            ls = {leaf_size} * random.uniform(1 - {leaf_jitter}, 1 + {leaf_jitter})
            la = {leaf_angle} + random.uniform(-{leaf_angle_jitter}, {leaf_angle_jitter})
            l2 = l * {order2_len_frac}
            a2 = {order2_angle} + random.uniform(-{angle_jitter}, {angle_jitter})
            rl2 = random.uniform(0.0, 360.0)
            produce [/(rl2) +(a2) Apex(0, l2, r * {lat_rad2}, 2)]{leaves_o1_node} Internode(l, r, 1) Apex(age + 1, l, r * {lat_taper}, 1)
        else:
            produce {leaves_o1_term} Done
    elif order == 2:
        if age < {lat2_seg}:
            ls = {leaf_size} * random.uniform(1 - {leaf_jitter}, 1 + {leaf_jitter})
            la = {leaf_angle} + random.uniform(-{leaf_angle_jitter}, {leaf_angle_jitter})
            produce {leaves_o2_node} Internode(l, r, 2) Apex(age + 1, l, r * {lat_taper2}, 2)
        else:
            produce {leaves_o2_term} Done

""" + _INTERPRETATION + """

endlsystem
"""

FIR_TEMPLATE = """import random
from openalea.plantgl.all import NurbsCurve2D, Point3Array, QuantisedFunction

random.seed({seed})

""" + _CURVES + """

module Apex(age, length, radius, order), Internode(length, radius, order), Leaf(size), Done

Axiom: Internode({l0}, {r0}, 0) Apex(0, {l0}, {r0}, 0)

derivation length: {n_iter}

production:
Apex(age, l, r, order) :
    if order == 0:
        if age < {n_seg}:
            rel = (age + 1) / {n_seg_plus_1}
            if rel >= {crown_base} and random.random() < {whorl_prob}:
                ll = {ll_expr}
                a = {branch_angle} + random.uniform(-{angle_jitter}, {angle_jitter})
{whorl_preamble}
                produce {whorl} Internode(l, r, 0) Apex(age + 1, l, r * {main_taper}, 0)
            else:
                produce Internode(l, r, 0) Apex(age + 1, l, r * {main_taper}, 0)
        else:
            produce Done
    elif order == 1:
        if age < {lat_seg}:
            ls = {leaf_size} * random.uniform(1 - {leaf_jitter}, 1 + {leaf_jitter})
            la = {leaf_angle} + random.uniform(-{leaf_angle_jitter}, {leaf_angle_jitter})
            l2 = l * {order2_len_frac}
            a2 = {order2_angle} + random.uniform(-{angle_jitter}, {angle_jitter})
            rl2 = random.uniform(0.0, 360.0)
            produce [/(rl2) +(a2) Apex(0, l2, r * {lat_rad2}, 2)]{leaves_o1_node} +({droop}) Internode(l, r, 1) Apex(age + 1, l, r * {lat_taper}, 1)
        else:
            produce {leaves_o1_term} Done
    elif order == 2:
        if age < {lat2_seg}:
            ls = {leaf_size} * random.uniform(1 - {leaf_jitter}, 1 + {leaf_jitter})
            la = {leaf_angle} + random.uniform(-{leaf_angle_jitter}, {leaf_angle_jitter})
            produce {leaves_o2_node} +({droop2}) Internode(l, r, 2) Apex(age + 1, l, r * {lat_taper2}, 2)
        else:
            produce {leaves_o2_term} Done

""" + _INTERPRETATION + """

endlsystem
"""

TEMPLATES = {"generic": GENERIC_TEMPLATE, "fir": FIR_TEMPLATE}

TOKEN_RE = re.compile(r"([A-Za-z_]\w*)(?:\(([^)]*)\))?|([\[\]])|([+\-/\\^&;]\([^)]*\))")
MODULE_NAMES = {"Apex", "Internode", "Leaf", "Done"}


def _format_template(template: str, values: dict[str, Any]) -> str:
    """Format a template; string values pass through raw, others via repr."""
    return template.format(
        **{k: (v if isinstance(v, str) else repr(v)) for k, v in values.items()}
    )


def _leaf_strings(q: dict[str, Any]) -> dict[str, str]:
    """Render the four leaf-bracket strings substituted into the templates.

    `leaves_per_node` None (default) reproduces the legacy literal counts
    (4/3/2/2 across order-1 node/terminal and order-2 node/terminal);
    otherwise every site gets that many brackets at even roll spacing.
    Node sites use the rule locals la/ls (jittered once per node);
    terminal sites use the fixed leaf_angle/leaf_size values. Brackets are
    rendered literally because produce-in-a-loop does not concatenate.
    """
    n = q.get("leaves_per_node")
    fixed_angle = repr(q["leaf_angle"])
    fixed_size = repr(q["leaf_size"])
    if n is None:
        sites = {
            "leaves_o1_node": ("la", "ls", [0, 90, 180, 270]),
            "leaves_o1_term": (fixed_angle, fixed_size, [0, 120, 240]),
            "leaves_o2_node": ("la", "ls", [90, 270]),
            "leaves_o2_term": (fixed_angle, fixed_size, [0, 180]),
        }
    else:
        count = int(n)
        rolls = [360.0 * k / count for k in range(count)]
        sites = {
            "leaves_o1_node": ("la", "ls", rolls),
            "leaves_o1_term": (fixed_angle, fixed_size, rolls),
            "leaves_o2_node": ("la", "ls", rolls),
            "leaves_o2_term": (fixed_angle, fixed_size, rolls),
        }
    return {
        key: "".join(f"[/({roll}) +({angle}) Leaf({size})]" for roll in rolls)
        for key, (angle, size, rolls) in sites.items()
    }


def _profile_norm(a: float, b: float) -> float:
    """Peak value of u^a (1-u)^b on [0, 1]; 1 when a or b is zero."""
    if a <= 0.0 or b <= 0.0:
        return 1.0
    u = a / (a + b)
    return float(u**a * (1.0 - u) ** b)


def _generic_ll_expr(q: dict[str, Any], n_seg: int) -> str:
    """Lateral-length expression for the generic template's order-0 rule.

    Legacy path (profile_a/profile_b unset) reproduces the owner-tuned
    proto4 formula exactly; the profile path peaks the lateral length at
    u = a/(a+b) of the trunk, u = (age+1)/(n_seg+1).
    """
    a, b = q.get("profile_a"), q.get("profile_b")
    if a is None or b is None:
        return f"l * {q['lat_len']!r} * (1 - {q['age_taper']!r} * age / {n_seg})"
    a, b = float(a), float(b)
    u = f"((age + 1) / {n_seg + 1})"
    prof = f"(({u} ** {a!r}) * ((1 - {u}) ** {b!r})) / {_profile_norm(a, b)!r}"
    return f"l * {q['lat_len']!r} * {prof}"


def _fir_ll_expr(q: dict[str, Any]) -> str:
    """Lateral-length expression for the fir template's order-0 rule.

    References the template's `rel` local. Legacy path (profile_a/profile_b
    unset) reproduces the linear fall-off from the crown base exactly; the
    profile path peaks at u = a/(a+b) of the crown span.
    """
    a, b = q.get("profile_a"), q.get("profile_b")
    crown_base = float(q["crown_base"])
    if a is None or b is None:
        prof = f"((1 - rel) / (1 - {crown_base!r}))"
    else:
        a, b = float(a), float(b)
        u = f"((rel - {crown_base!r}) / (1 - {crown_base!r}))"
        prof = f"(({u} ** {a!r}) * ((1 - {u}) ** {b!r})) / {_profile_norm(a, b)!r}"
    return f"{prof} * {float(q['max_len'])!r} / {int(q['lat_seg'])}"


def _render_generic(ht: float, dbh: float, p: dict[str, Any]) -> str:
    """Render the generic template; precomputes the jittered LENGTHS list."""
    q = dict(p)
    n_seg = int(q["n_seg"])
    rng = np.random.default_rng(int(q["seed"]))
    # Jittered internode lengths normalized to sum to exactly HT; padded with
    # one extra entry so LENGTHS[age + 2] never indexes out of range.
    w = rng.uniform(1.0 - q["length_jitter"], 1.0 + q["length_jitter"], size=n_seg + 1)
    lengths = list(w / w.sum() * ht)
    lengths.append(lengths[-1])
    q["lengths"] = repr([round(float(v), 9) for v in lengths])
    q["r0"] = dbh / 2.0 * q["flare"]
    q["leaf_size"] = q["leaf_size_frac"] * ht
    q["n_seg_plus_1"] = n_seg + 1
    q["crown_base"] = float(q["crown_base"])
    q["ll_expr"] = _generic_ll_expr(q, n_seg)
    q.update(_leaf_strings(q))
    return _format_template(GENERIC_TEMPLATE, q)


def _render_fir(ht: float, dbh: float, p: dict[str, Any]) -> str:
    """Render the fir template; renders whorl brackets literally."""
    q = dict(p)
    n_seg = int(q["n_seg"])
    n_whorl = int(q["n_whorl"])
    q["l0"] = ht / (n_seg + 1)
    q["r0"] = dbh / 2.0 * q["flare"]
    q["leaf_size"] = q["leaf_size_frac"] * ht
    q["max_len"] = q["crown_radius_frac"] * ht
    q["n_seg_plus_1"] = n_seg + 1
    q["ll_expr"] = _fir_ll_expr(q)
    q.update(_leaf_strings(q))
    # produce in a loop does not concatenate, so whorl brackets and their
    # roll locals are rendered literally into the rule body.
    preamble_lines = []
    brackets = []
    for k in range(n_whorl):
        roll_k = 360.0 * k / n_whorl
        preamble_lines.append(
            f"                rl{k} = {roll_k} + random.uniform(-{q['roll_jitter']}, {q['roll_jitter']})"
        )
        brackets.append(f"[/(rl{k}) +(a) Apex(0, ll, r * {q['lat_rad']}, 1)]")
    q["whorl_preamble"] = "\n".join(preamble_lines)
    q["whorl"] = "".join(brackets)
    return _format_template(FIR_TEMPLATE, q)


def _parse_lstring(s: str) -> list[tuple[str, str, int]]:
    """Parse a derived L-string into (name, args, parent_internode_ordinal).

    Brackets track the parent internode; turtle commands are skipped.
    Parent ordinal is -1 for modules before the first Internode.
    """
    modules: list[tuple[str, str, int]] = []
    stack: list[int] = []
    current = -1
    n_internodes = 0
    for m in TOKEN_RE.finditer(s):
        name, args, bracket, _cmd = m.groups()
        if bracket == "[":
            stack.append(current)
        elif bracket == "]":
            current = stack.pop()
        elif name in MODULE_NAMES:
            modules.append((name, args or "", current))
            if name == "Internode":
                current = n_internodes
                n_internodes += 1
    return modules


def _base_geometry_type(shape: Any) -> str:
    """Unwrap Translated/Oriented/Scaled wrappers to the base geometry type."""
    g = shape.geometry
    while hasattr(g, "geometry"):
        g = g.geometry
    return type(g).__name__


def _tessellate(shape: Any) -> tuple[np.ndarray, np.ndarray]:
    """Tessellate a scene shape into world-coordinate vertices and triangles."""
    tri = pgl.tesselate(shape.geometry)
    verts = np.array([[pt.x, pt.y, pt.z] for pt in tri.pointList])
    idx = np.array(tri.indexList, dtype=int).reshape(-1, 3)
    return verts, idx


def _sample_surface(
    rng: np.random.Generator, verts: np.ndarray, idx: np.ndarray, density: float
) -> np.ndarray:
    """Sample points uniformly per unit area on a tessellated surface.

    Expected point count equals area x density exactly (stochastic
    rounding: floor plus a Bernoulli draw on the fractional part). There is
    no per-shape minimum, so tiny shapes (e.g. leaf-blade slices) are not
    over-sampled relative to their area.
    """
    a, b, c = verts[idx[:, 0]], verts[idx[:, 1]], verts[idx[:, 2]]
    areas = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    total = float(areas.sum())
    if total <= 0:
        return np.empty((0, 3))
    expected = total * density
    count = int(np.floor(expected))
    if rng.random() < expected - count:
        count += 1
    if count == 0:
        return np.empty((0, 3))
    choice = rng.choice(len(areas), size=count, p=areas / total)
    u = rng.uniform(size=count)
    v = rng.uniform(size=count)
    flip = u + v > 1
    u[flip] = 1 - u[flip]
    v[flip] = 1 - v[flip]
    return (
        a[choice]
        + u[:, None] * (b[choice] - a[choice])
        + v[:, None] * (c[choice] - a[choice])
    )


def _walk(
    modules: list[tuple[str, str, int]],
    scene: Any,
    rng: np.random.Generator,
    density: float,
    trunk_factor: float = 1.0,
    branch_factor: float = 1.0,
    foliage_factor: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, SwcSkeleton]:
    """Walk parsed modules and scene shapes in parallel; build points + skeleton.

    Data-driven correspondence: shapes are classified by base geometry type
    (Sphere = marker, Cylinder = wood, Extrusion = leaf blade). Walk rules:
    Internode = [Cylinder, Sphere] (marker = end node), Leaf = [Sphere,
    Extrusion...], Apex/Done = [Sphere]. Raises on any deviation.
    The *_factor arguments scale the sampling density per surface class
    (default 1.0 = uniform per unit area).
    """
    n_internodes = sum(1 for m in modules if m[0] == "Internode")
    kinds = [_base_geometry_type(sh) for sh in scene]

    node_xyz = np.zeros((n_internodes + 1, 3))
    node_r = np.zeros(n_internodes + 1)
    node_order = np.zeros(n_internodes + 1, dtype=int)
    node_parent = np.zeros(n_internodes + 1, dtype=int)
    first_internode_radius = None

    all_pts: list[np.ndarray] = []
    all_labels: list[np.ndarray] = []
    cursor = 0
    seg_ord = 0
    for name, args, parent in modules:
        if name == "Internode":
            if not (kinds[cursor] == "Cylinder" and kinds[cursor + 1] == "Sphere"):
                raise ValueError(
                    f"internode {seg_ord}: expected [Cylinder, Sphere], "
                    f"got {kinds[cursor:cursor + 2]}"
                )
            _l, r, order = (float(x) for x in args.split(","))
            if first_internode_radius is None:
                first_internode_radius = r
            cyl_verts, cyl_idx = _tessellate(scene[cursor])
            mark_verts, _ = _tessellate(scene[cursor + 1])
            node_xyz[seg_ord + 1] = mark_verts.mean(axis=0)
            node_r[seg_ord + 1] = r
            node_order[seg_ord + 1] = int(order)
            # Segment seg_ord ends at node seg_ord + 2 (1-based ids); its
            # parent segment p ends at node p + 2. Axiom parent is the root.
            node_parent[seg_ord + 1] = (parent + 2) if parent >= 0 else 1
            factor = trunk_factor if int(order) == 0 else branch_factor
            pts = _sample_surface(rng, cyl_verts, cyl_idx, density * factor)
            all_pts.append(pts)
            label = SURFACE_TRUNK if int(order) == 0 else SURFACE_BRANCH
            all_labels.append(np.array([label] * len(pts)))
            cursor += 2
            seg_ord += 1
        elif name == "Leaf":
            if kinds[cursor] != "Sphere":
                raise ValueError(f"leaf: expected marker, got {kinds[cursor]}")
            cursor += 1
            n_extr = 0
            while cursor < len(scene) and kinds[cursor] == "Extrusion":
                leaf_verts, leaf_idx = _tessellate(scene[cursor])
                pts = _sample_surface(rng, leaf_verts, leaf_idx, density * foliage_factor)
                all_pts.append(pts)
                all_labels.append(np.array([SURFACE_FOLIAGE] * len(pts)))
                cursor += 1
                n_extr += 1
            if n_extr == 0:
                raise ValueError("leaf emitted no extrusion shapes")
        else:  # Apex, Done
            if kinds[cursor] != "Sphere":
                raise ValueError(f"{name}: expected marker, got {kinds[cursor]}")
            cursor += 1
    if cursor != len(scene):
        raise ValueError(f"walk ended at {cursor}, scene has {len(scene)} shapes")
    if first_internode_radius is None:
        raise ValueError("derived L-string contains no Internode modules")

    node_r[0] = first_internode_radius
    node_parent[0] = ROOT_PARENT
    xyz = np.vstack(all_pts)
    surfaces = np.concatenate(all_labels)
    skeleton = SwcSkeleton(
        node_id=np.arange(1, n_internodes + 2),
        branch_order=node_order,
        x=node_xyz[:, 0],
        y=node_xyz[:, 1],
        z=node_xyz[:, 2],
        radius=node_r,
        parent=node_parent,
    )
    return xyz, surfaces, skeleton


@register_generator()
class LpyGenerator(TreeGenerator):
    """Adapter driving external LPy L-system presets; see module docstring."""

    name = "lpy"

    def default_params(self, tree_code: str) -> dict[str, Any]:
        """Built-in defaults layered with the dictionary entry for
        `tree_code` (exact match, else GENERAL). Module params passed to
        generate() layer on top of this."""
        entry = resolve_entry(self.dictionary, tree_code) if self.dictionary else {}
        preset = str(entry.get("preset", "generic"))
        base = PRESET_DEFAULTS.get(preset, PRESET_DEFAULTS["generic"])
        params = {**COMMON_DEFAULTS, **base}
        params.update(
            {k: v for k, v in entry.items() if k not in ("preset", DESCRIPTION_KEY)}
        )
        params["preset"] = preset
        return params

    def generate(self, tree: TreeRecord, params: dict[str, Any]) -> GeneratorResult:
        p = {**self.default_params(tree.tree_code), **params}
        try:
            if "preset" in params:
                return GeneratorResult(
                    tree_uid=tree.tree_uid,
                    generator=self.name,
                    status=STATUS_ERROR,
                    call_params=p,
                    message=(
                        "'preset' must come from the tree-code dictionary, not "
                        "module params; add a dictionary entry for the tree code"
                    ),
                )
            if (
                not np.isfinite(tree.dbh)
                or not np.isfinite(tree.ht)
                or tree.dbh <= 0
                or tree.ht <= 0
            ):
                return GeneratorResult(
                    tree_uid=tree.tree_uid,
                    generator=self.name,
                    status=STATUS_ERROR,
                    call_params=p,
                    message=(
                        "dbh and ht must be finite and positive, got "
                        f"dbh={tree.dbh}, ht={tree.ht}"
                    ),
                )
            preset = str(p["preset"])
            if preset not in TEMPLATES:
                return GeneratorResult(
                    tree_uid=tree.tree_uid,
                    generator=self.name,
                    status=STATUS_ERROR,
                    call_params=p,
                    message=f"unknown preset {preset!r}; known: {sorted(TEMPLATES)}",
                )
            required_iter = (
                int(p["n_seg"]) + int(p["lat_seg"]) + int(p["lat2_seg"]) + 1
            )
            n_iter = int(p["n_iter"]) if p.get("n_iter") is not None else required_iter
            if n_iter < required_iter:
                return GeneratorResult(
                    tree_uid=tree.tree_uid,
                    generator=self.name,
                    status=STATUS_ERROR,
                    call_params=p,
                    message=(
                        f"n_iter={n_iter} is shorter than the deepest branch "
                        f"chain ({required_iter}); the derivation would truncate "
                        "the tree before it reaches full height"
                    ),
                )
            p["n_iter"] = n_iter

            if preset == "fir":
                source = _render_fir(tree.ht, tree.dbh, p)
            else:
                source = _render_generic(tree.ht, tree.dbh, p)
            with tempfile.NamedTemporaryFile(
                "w", suffix=".lpy", delete=False, encoding="utf-8"
            ) as handle:
                handle.write(source)
                lpy_path = Path(handle.name)
            try:
                lsys = Lsystem(str(lpy_path))
                axial_tree = lsys.derive()
                lstring = str(axial_tree)
                scene = generateScene(lsys.interpret(axial_tree))
            finally:
                lpy_path.unlink()

            modules = _parse_lstring(lstring)
            rng = np.random.default_rng(int(p["seed"]))
            xyz, surfaces, skeleton = _walk(
                modules, scene, rng, float(p["points_per_m2"]),
                float(p["trunk_density_factor"]),
                float(p["branch_density_factor"]),
                float(p["foliage_density_factor"]),
            )
            if skeleton.z.max() > tree.ht + HEIGHT_EPS_M or xyz[:, 2].max() > tree.ht + HEIGHT_EPS_M:
                raise ValueError(
                    f"crown exceeds tree height: skeleton z_max="
                    f"{skeleton.z.max():.4f}, points z_max={xyz[:, 2].max():.4f} > HT={tree.ht}"
                )
            return GeneratorResult(
                tree_uid=tree.tree_uid,
                generator=self.name,
                status=STATUS_SUCCESS,
                points=PointCloud(xyz=xyz, attributes={"surface": surfaces}),
                skeleton=skeleton,
                call_params=p,
            )
        except Exception as exc:  # contract: never raise on bad input
            return GeneratorResult(
                tree_uid=tree.tree_uid,
                generator=self.name,
                status=STATUS_ERROR,
                call_params=p,
                message=f"{type(exc).__name__}: {exc}",
            )
