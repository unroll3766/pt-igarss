# Tuning a procedural tree generator to match a reference point cloud

Lessons from matching the pt-igarss LPy adapter's output to the old-repo
SimpleSynthTree (SST) demo, December 2026. Written for a future project that
needs to tune one stochastic 3D generator against another's point clouds.
All numbers below were measured in this repo; parameter values live in
`examples/sst_demo_dictionary.json` and the full check history in
`tests/CHECKLOG.md`.

## Context

The goal was to make LPy-generated trees (generic broadleaf + fir presets)
look like the old repo's SST demo trees (2 hardwoods, 2 conifers) without
porting SST's third-party code. Two tuning rounds were needed:

- **Round 1** matched aggregate metrics (point counts, per-class point
  fractions, crown width/height, crown base height) within a few percent —
  and the trees still looked wrong. The owner's verdict: "these do not look
  like the SST outputs."
- **Round 2** targeted texture and succeeded: same gestalt (bare trunk
  fraction, crown base, crown width, broad vs conical crown), with residual
  differences that are structural, not parametric (see "Know your structural
  limits").

The gap between the rounds is the main lesson: **aggregate metrics are
necessary but not sufficient; texture metrics and visual comparison are the
acceptance test.**

## Lesson 1: Match texture, not just totals

Round 1 optimized totals and fractions. SST clouds differ from LPy clouds in
*how points are distributed in space*, which totals cannot see. The metrics
that actually discriminated were:

| Metric | What it captures |
| :---- | :---- |
| Per-class point fractions (trunk/branch/foliage) | Sampling balance between wood and leaf |
| Crown width / HT, crown base fraction, widest-point height | Macro shape |
| Foliage z-occupancy (fraction of height bins containing foliage) | Whether foliage fills the crown vertically or bands |
| Occupied 0.5 m voxels (foliage only) | Crown volume actually filled by points |
| Points per occupied voxel | Local clumping vs even spread |

SST's signature: foliage z-occupancy 1.000 on all four demo trees (foliage
present in every height bin of the crown), ~1100 occupied 0.5 m voxels on the
hardwoods, and 1.9-3.4 points per occupied voxel. Round-1 LPy matched the
fractions but banded and clumped; round 2 closed most of the voxel and
occupancy gaps (hardwood voxels 899/1017 vs SST 1093/1111; conifers
639/429 vs 620/431).

**Practice:** build the metric set from the *failure mode you saw*, not from
what is easy to compute. If the complaint is "looks wrong", add spatial
distribution metrics and render side-by-side comparisons (front + top views,
colored by surface class) before tuning further.

## Lesson 2: Point fractions are not area fractions — hunt the sampler bias

The round-1 root cause was in the surface sampler, not the tree shape. The
sampler drew `max(1, round(area * density))` points per tessellated shape.
That floor of 1 point per shape means point counts track *shape count*, not
area, whenever shapes are small:

- One leaf blade tessellates into ~9 Extrusion slices, so each blade was
  guaranteed ~9 points regardless of its area.
- Measured on a fir probe tree: trunk/branch cylinders were 84% of the
  surface area but received 10% of the points.
- Measured on a hardwood probe: cylinders 13.3 m² vs leaf extrusions
  749 m² — a ~56:1 leaf-to-wood area ratio that the point fractions did not
  reflect at all.

The fix was **stochastic rounding**: draw `floor(x)` points plus one more
with probability `frac(x)`, so expected counts are exactly proportional to
area. Expected fractions then track area fractions by construction.

**Generalizable principle:** when sampling a surface that is tessellated
into many small primitives, any per-primitive minimum-point floor biases
sampling toward primitive count. Audit the sampler with a tessellated-area
probe (area per geometry class) *before* tuning shape parameters — otherwise
you tune the shape to compensate for a sampler bug.

## Lesson 3: Decouple geometry from per-class sampling density

Even with an area-faithful sampler, SST's point fractions do not equal its
area fractions: SST samples stem points densely per m² and foliage sparsely
over very large leaf-ribbon areas. Matching SST's *point clouds* therefore
required emulating its *sampling policy*, not just its geometry. Two
mechanisms did this in the LPy adapter (both opt-in, defaults preserve
legacy behavior exactly):

- **Per-class density factors** (`trunk/branch/foliage_density_factor`):
  multipliers on sampling density per surface class. Tuned values were
  trunk 5.0-6.4, foliage 0.23-0.5 — i.e. wood sampled ~10-25x more densely
  per m² than foliage, exactly SST's policy.
- **Leaf count per site** (`leaves_per_node`): renders N leaf brackets per
  branch node at even roll spacing instead of a fixed literal count. This
  makes leaf area a first-class tuning knob: more brackets = larger ribbon
  area = more foliage points at fixed density, without touching the
  skeleton (branch axes), so structure and sampling can be tuned
  independently.

**Generalizable principle:** separate "how much surface exists" from "how
densely each class of surface is sampled". A single global points-per-m²
couples them and forces bad compromises; per-class factors plus an
area-scaling geometry knob (leaf count, blade size) let you match both the
reference's geometry and its point distribution.

## Lesson 4: A tuning loop that worked

1. **Extract reference metrics from the target clouds first** (realized
   DBH/HT, point counts, class fractions, crown dimensions, texture metrics
   above). Normalize coordinates: the SST demo clouds carry a terrain
   z-offset — subtract z-min before comparing. Map semantic codes explicitly;
   the two generators label classes differently (old repo code 1 = stem;
   new repo provisional set is ground=0, trunk=1, branch=2, foliage=3).
2. **Probe tessellated area per geometry class** before changing any shape
   parameter (Lesson 2).
3. **Tune with a multi-seed harness** (3 seeds per configuration, report
   means) so single-seed luck does not drive decisions.
4. **Put per-code parameters in the dictionary, not module params.** Module
   params override dictionary entries, so a module-level `points_per_m2`
   silently flattens per-code densities. Per-code densities belong in the
   dictionary entries.
5. **Render side-by-side comparisons** (reference vs tuned, front + top,
   colored by class) at every iteration. Pixel-reading renders is
   unreliable for exact widths — confirm suspicions numerically — but
   renders catch gestalt mismatches that metrics miss.
6. **Validate from the output files of the real pipeline**, not from
   in-memory generation: run the full stage chain (generate -> terrain ->
   placement -> trimming) and measure the written LAZ files. This catches
   integration drift (parameter precedence, file naming, stage interactions)
   that unit-level tuning cannot see.

## Lesson 5: Know your structural limits

Some differences could not be tuned away because they are structural, not
parametric. Recognizing them early saves rounds of futile tuning:

| Residual difference | Cause |
| :---- | :---- |
| LPy hardwood crowns more uniform than SST's irregular lobes | SST grows cascading stem splits; the LPy generic preset is single-axis |
| Branch order max 2 vs SST's 3-4 | Template structure |
| Conifer whorl tiers less separated | Whorl spacing quantized to internode boundaries |
| `crown_base` snaps to internode boundaries | Discrete trunk segmentation |
| Conifer stem fraction low / taper mismatch | Constant-radius internodes vs SST's flared-base taper |
| Conifers carry 1-3% branch-class points where SST has none | SST labels all lateral points foliage; LPy labels lateral wood as branch |
| One hardwood's stem fraction high (0.156 vs 0.111) | Shared preset is a compromise between two different trees |

**Practice:** after each round, classify every remaining mismatch as
"parametric" (keep tuning) or "structural" (document and stop). Chasing
structural differences with parameters produces overfit, fragile
configurations.

## Lesson 6: Engineering notes

- **Runtime scales brutally with segment counts.** HW config (n_seg 20,
  lat_seg 5, 6 leaves/node) took ~90-150 s per tree; n_seg 24 with more
  whorls exceeded 290 s per tree. Budget tuning iterations accordingly and
  keep a fast reduced-parameter config for test suites.
- **Dictionary/loaders may reject null, bool, or list values** (scalars
  only in this repo). Use numeric sentinels (e.g. `profile_a: 0.0` for a
  linear profile instead of null).
- **Realized size pinning matters for comparison.** SST draws realized
  DBH/HT within ±1% of inventory values; the LPy adapter keeps realized DBH
  exact with `flare = 1.0` when breast height falls inside the first
  internode. Match this before comparing any diameter-dependent metric.
- **Back-compat pattern that worked:** add new behavior behind
  legacy-preserving defaults (None / 1.0), verify old configurations
  reproduce bit-identical output, and pin that with a test (here: explicit
  1.0 density factors produce a bit-equal cloud to defaults).
- **Licensing check before using a reference implementation.** The old
  repo's SST code (treesim.py, Mitch Bryson, Simple Synth Tree;
  Bryson/Wang/Allworth, Remote Sensing 2023, 15(9):2380) carries no
  license notice beyond author attribution, and the old repo's NOTICE.md
  states redistribution rights are unconfirmed. Because this repo is
  public, the decision was to tune LPy against SST's *outputs* rather than
  port SST's code. If a future project wants to port a reference
  generator, confirm redistribution rights first.

## Result

Round 2 (commit `5820893`), measured on the written output files vs the SST
reference:

| Tree | n points (LPy / SST) | Foliage frac (LPy / SST) | Crown/HT (LPy / SST) | Foliage 0.5 m voxels (LPy / SST) |
| :---- | :---- | :---- | :---- | :---- |
| 001 HW | 2791 / 2757 | 0.759 / 0.754 | 0.382 / 0.372 | 899 / 1093 |
| 002 HW | 3260 / 3328 | 0.724 / 0.791 | 0.363 / 0.385 | 1017 / 1111 |
| 003 DF | 2342 / 2560 | 0.713 / 0.715 | 0.325 / 0.305 | 639 / 620 |
| 004 PP | 1773 / 1843 | 0.791 / 0.787 | 0.359 / 0.331 | 429 / 431 |

Crown base fractions within 0.02, realized heights within 0.1 m. The owner
judged the round-2 output a definite improvement over round 1. Remaining
differences are the structural ones listed above.
