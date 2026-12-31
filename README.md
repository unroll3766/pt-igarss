# pt-igarss

A minimal, modular, PDAL-inspired framework for generating synthetic forest
stands in 3D. Design doc: [`pt_refactor.md`](pt_refactor.md). License: MIT.

**Status: v0.1 vertical slice + tree trimming + terrain/vegetation modules
working, driven by a JSON pipeline.** Module registry, generator contract,
tree-list loader, SWC skeleton I/O, LAZ point-cloud I/O, flat-plane and
random-DTM terrain, the generation -> placement pipeline, the tree trimming
submodule, and the shrub (cover/generate/place) and grass modules are
implemented and tested; `examples/run_pipeline.py` runs a user-supplied JSON
pipeline spec (PDAL-style stage array) that generates trees from a tree
list, places them on terrain, optionally trims intersecting crowns, adds
shrubs and grass, and writes the full output set (see below). Tree
generators are external, user-provided modules behind an agnostic contract,
parameterized per tree code by a user-supplied tree-code dictionary; the
bundled stub exists to exercise the framework, and an LPy adapter with
stochastic generic + fir presets (foliage included) drives an external
openalea.lpy install (dedicated env, see below); both presets were tuned
2026-12-27 against the old-repo SST demo (see
`examples/pipeline_sst_demo.json` and `examples/sst_demo_dictionary.json`);
the demo dictionary was texture-retuned 2026-12-30 (per-class sampling
density factors + leaf-count template parameter) to match SST point texture.
A full old-repo-style plot demo (4-tree list, random DTM, trimming, shrubs,
grass — `examples/pipeline_plot_demo.json`, validated against the old repo's
`examples/plot_demo`) was run 2026-12-30; outputs land in `outputs/plot_demo/`
(gitignored). Not yet built: plot database, woody debris, further generator
adapters; trimming spatial indexing is open.

## Environment

Dedicated conda env `pt-igarss` (conda-forge only):

```bash
conda create -n pt-igarss --override-channels -c conda-forge --solver=libmamba \
    python=3.11 numpy pandas pyarrow laspy lazrs-python pytest
```

Run everything with the env's explicit interpreter rather than a system
python. In the commands below, `<pt-igarss-env>` / `<pt-igarss-lpy-env>`
denote the respective env's `bin` directory:

```bash
<pt-igarss-env>/bin/python -m pytest   # from repo root
```

Note: on conda-forge the LAZ backend package is named `lazrs-python`.

The LPy adapter needs a second, dedicated env (openalea3 channel; do not
mix channels with defaults — the solver hangs):

```bash
conda create -n pt-igarss-lpy --override-channels -c openalea3 -c conda-forge \
    --solver=libmamba python=3.11 openalea.lpy numpy pandas pyarrow \
    laspy lazrs-python pytest
```

Run the suite with `<pt-igarss-lpy-env>/bin/python -m
pytest` from the repo root; LPy tests skip automatically in the main env.

## Layout

```
pt_igarss/
  registry.py            module registry (generators register by name)
  tree_list.py           tree-list loader (CSV -> contract DataFrame)
  skeleton.py            SWC skeleton read/write/transform
  pointcloud_io.py       LAZ I/O with per-point surface codes
  terrain.py             flat-plane ground sampling
  dictionary.py          tree-code dictionary load/validate/resolve
  pipeline.py            stage functions (generation, terrain, placement)
                         + run_vertical_slice convenience wrapper
  pipeline_runner.py     JSON pipeline runner (PDAL-style stage array)
  trimming.py            tree trimming (skeleton intersections + trim rules)
  generators/
    base.py              generator contract (TreeGenerator ABC, result types;
                         constructor takes the optional tree-code dictionary)
    stub.py              trivial original stub generator (tests/shakedown;
                         params: points_per_m2, n_trunk_segments, n_branches,
                         n_second_order, seed)
    lpy_adapter.py       adapter for external openalea.lpy (env pt-igarss-lpy;
                         presets generic + fir selected via the tree-code
                         dictionary; registered only when openalea.lpy is
                         importable)
tests/                   pytest suite + CHECKLOG.md (verification log)
  fixtures/trimming_plot/  dense 25x25 m / 25-tree trimming test plot
examples/                run_pipeline.py + example pipeline/dictionary JSONs
                         + loader config + synthetic example CSV
                         + make_trimming_plot.py
example_list.csv         local data file (gitignored, not distributed;
                         not used by tests or examples)
pt_refactor.md            design doc (v0.1 scope, module specs)
```

## Tree-list contract

`pt_igarss.tree_list.load_tree_list(csv_path, config)` returns a DataFrame
with columns `TREE_UID, X, Y, Z, DBH, HT, TREE_CODE` (plus optional
`LAT, LON, ELEV` when mapped). Conventions (resolved with the owner,
2026-12-26):

- **Column mapping** is user config (JSON, see
  `examples/tree_list_config.example.json`): contract column -> source column.
- **DBH** may be centimetres (`dia_unit: "cm"`, converted to metres).
  `dia_floor` (e.g. `12.7` = 5 in) marks an inclusion floor: rows at the
  floor are valid data, never filtered or flagged.
- **HT** is metres.
- **Coordinates**: source X/Y may be absolute projected-CRS values. When
  `plot` geometry (shape, size, center in the same CRS) is supplied, they are
  transformed to local plot coordinates in metres with the **origin at the
  lower-left corner of the plot bounding box** (rectangular L x W centered on
  (cx, cy): origin (cx - L/2, cy - W/2); circular radius R: origin
  (cx - R, cy - R), local range [0, 2R] on both axes). Trees outside the plot
  (bounding box for rectangular, disc for circular) produce a warning, not
  an error. Without `plot`, X/Y pass through
  unchanged (assumed already local).
- **TREE_UID**: taken from a mapped column when present, otherwise generated
  deterministically as zero-padded sequential ids in file row order
  (`0001`, `0002`, ...). Mapped UIDs are read as strings so leading zeros
  are preserved. Values must be unique — duplicates raise
  `ValueError` at load, because artifact files are named by UID and a
  duplicate would silently overwrite another tree's cloud (2026-12-27).
- **TREE_CODE** is a string passthrough (e.g. FIA-style `SPCD`), read as a
  string so leading zeros in codes are preserved; the
  generator's parameter dictionary maps codes to parameters.
- **Validation** (optional, `validate_distributions: true` with
  `distribution_columns`): each row's DBH/HT is z-checked against per-row
  mu/sd source columns; |z| > 3 emits a warning to stderr and to
  `DataFrame.attrs["validation_warnings"]`. Rows are never dropped. DBH
  values at the inclusion floor are treated as expected-censored and not
  flagged.

The example config and `examples/example_list.synthetic.csv` are synthetic
placeholders; replace them with your own plot definition and tree list.

## Generator contract

External generator modules subclass `pt_igarss.generators.base.TreeGenerator`
and register via `@pt_igarss.registry.register_generator()`:

- The constructor takes an optional `dictionary` — the user-supplied
  tree-code dictionary (see [Tree-code dictionary](#tree-code-dictionary)),
  an input to the tree generator module per the design doc. Generators that
  parameterize from it read it in `default_params`; generators that ignore
  it (e.g. the stub) simply don't.
- `default_params(tree_code)` -> generator-specific parameter dict for a tree
  code, falling back to the required `GENERAL` dictionary entry.
- `generate(tree, params)` -> `GeneratorResult` with status `SUCCESS`/`ERROR`,
  a `PointCloud` (Nx3 metres + per-point attribute arrays, e.g. surface
  labels), an optional `SwcSkeleton`, the call params, and a message.
  Generators must not raise on bad input; they report `ERROR` instead.
  `params` are the pipeline stage's module params, passed unmerged;
  generators layer them over their own defaults.

## LPy adapter

`pt_igarss/generators/lpy_adapter.py` registers the generator name `"lpy"`
when `openalea.lpy` is importable (env `pt-igarss-lpy` above; in the main
env it is simply absent from the registry). LPy stays an external,
user-supplied generator invoked through the adapter — nothing is
redistributed, so the repo remains MIT (LPy itself is CeCILL,
GPL-compatible).

Per tree the adapter renders the preset's `.lpy` template from DBH/HT and
params, derives and interprets it via LPy/PlantGL, then walks the derived
L-string and the scene in parallel. The walk is data-driven: scene shapes
are classified by base geometry type (Sphere = marker, Cylinder = wood,
Extrusion = leaf blade) rather than assumed counts, so leaf slice counts
can vary. Correspondence breaks and crown-over-HT raise inside
`generate()`, which reports ERROR (never raises). Select it with
`"generator": "lpy"` in a pipeline spec (run with the `pt-igarss-lpy`
interpreter).

**Presets (selected via the tree-code dictionary).** The dictionary entry
for a tree code carries a `preset` key (`"generic"` or `"fir"`) that selects
the template, plus any numeric parameter overrides. `preset` cannot be set
via module params — doing so returns ERROR pointing at the dictionary. Any
other parameter can be overridden per run via the stage's `params`.
Precedence: built-in factory defaults < dictionary entry < module params
(run-scoped args beat code-scoped entries).

- **generic** (default): stochastic spreading tree. Main-axis internode
  lengths are precomputed per tree (jittered, normalized to sum to exactly
  HT) and embedded in the generated `.lpy` source; each trunk node draws
  0–3 branches with scattered rolls and per-branch angle/length jitter;
  order-2 sub-branches; leaf sprays at every lateral node.
- **fir**: whorled conifer — fixed whorls of near-horizontal drooping
  branches, conical crown (lateral length shrinks from the crown base to
  the top), bare trunk below the crown base, narrow needle leaves.
  Structure is still being tuned with the owner.

Both presets are stochastic but seeded: the same `seed` reproduces the
same tree exactly. Default point density is 500 points/m². Per-point
surface labels are `trunk`, `branch`, `foliage` (LAZ codes 1/2/3).
Generation costs roughly 7–15 s per tree at default density
(tessellation-bound); generic trees carry ~90–140 skeleton segments, so
trimming pair-checking (O(pairs × segments²)) needs spatial indexing
before dense plots.

**Turtle semantics** (verified by probes; do not "fix"): roll must come
before pitch for azimuthal radiation (`/(roll) +(angle)`); droop past
horizontal is `+(d)`, not `-(d)`; `produce` runs at most once per rule
application (whorl brackets are rendered literally); Sweep leaves need
NURBS curves with ≥ 4 control points defined at module level, and leaf
extent along the heading equals the Sweep `length` argument.

Known approximations (flagged for the owner): HT is exact on the main axis
(enforced at runtime); DBH is approximate (flare + taper means
breast-height radius is not exactly DBH/2); allometry is one parameter set
per preset, not measured species data. `n_iter` must cover the deepest
branch chain (`n_seg + lat_seg + lat2_seg + 1`) or generation returns ERROR.

## Skeleton format

SWC (neuronland.org spec) with two declared diversions: coordinates and
radius in **metres** (not micrometres), and the `type` column holds the
**branch order** (`0` = trunk, `1` = first-order branch, `2` = second-order,
...). Root node has `parent = -1`.

## Pipeline

Runs are described by a JSON file: an `output_dir` plus a `pipeline` array
of stage elements, each informed by the prior one through the output
directory's artifacts (the doc's artifact model). Optional modules are
simply omitted from the array. Run it with:

```bash
<pt-igarss-env>/bin/python examples/run_pipeline.py \
    examples/pipeline.example.json

# LPy generator needs its own env:
<pt-igarss-lpy-env>/bin/python examples/run_pipeline.py \
    examples/pipeline_lpy.example.json
```

The single positional argument is the pipeline JSON file. The run summary
is printed as JSON to stdout; diagnostics go to stderr.

Stage types (implemented in `pt_igarss/pipeline_runner.py`):

| type | required params | optional params | provides to later stages |
| :---- | :---- | :---- | :---- |
| `tree_list` | `csv`, `config` | `max_trees` | tree list, plot geometry |
| `generate` | `generator` | `dictionary`, `params` | raw tree DB |
| `terrain` | — (needs plot geometry from `tree_list`) | `density`, `plane_z`, `horizontal_jitter`, `vertical_jitter`, `dtm` (`"plane"` or `"random"` + `relief_m`, `patch_scale`, `cell_size`, `base_z`), `seed` | ground level / DTM |
| `placement` | — (needs `generate` + `terrain`) | `seed` | placed tree DB |
| `trimming` | — (needs `placement`) | `source_stage`, `clearance_tolerance`, `seed` | trimmed tree DB |
| `shrub_cover` | `target_cover`, `cell_resolution`, `tree_distance`, `max_tries` | `min_max_width`, `pattern` (random only), `seed` | shrub list |
| `shrub_generate` | — (needs `shrub_cover`) | `length_range`, `width_range`, `height_range`, `surface_complexity`, `points_per_m2`, `voxel_size`, `seed` | shrub DB + points |
| `shrub_place` | — (needs `shrub_generate` + scene) | `proximity_tolerance`, `seed` | plot scene + shrubs |
| `grass` | `density`, `height_range`, `vigor_patch_scale`, `canopy_attenuation`, `candidate_density`, `voxel_size` | `proximity_tolerance`, `seed` | plot scene + grass |

Path resolution: input paths (`csv`, `config`, `dictionary`) resolve
relative to the pipeline file's directory; `output_dir` resolves against
the current working directory. Stage-order mistakes (e.g. `placement`
before `generate`) raise a `ValueError` naming the stage.

See `examples/pipeline.example.json` (stub generator) and
`examples/pipeline_lpy.example.json` (LPy + dictionary + trimming) for
complete specs. `examples/pipeline_plot_demo.json` is a full nine-stage
demo (LPy trees on a random DTM, trimming, shrubs, grass) mirroring the old
repo's `examples/plot_demo`; run it from the repo root with the LPy env
(takes ~10-20 min):

```bash
/home/theo/miniconda3/envs/pt-igarss-lpy/bin/python \
    examples/run_pipeline.py examples/pipeline_plot_demo.json
```

## Tree-code dictionary

The tree-code dictionary (design doc: "A note on generator agnosticism") is
the bridge between inventory data (DBH, HT, TREE_CODE) and generator
parameters. It is a user-supplied JSON file, generator-specific, keyed by
tree code, with a required `GENERAL` fallback entry:

```json
{
  "GENERAL": {"DESCRIPTION": "fallback", "preset": "generic"},
  "FIR":     {"preset": "fir", "droop": 12.0},
  "SW":      {"preset": "fir", "droop": 12.0, "n_whorl": 5}
}
```

Rules (v1, owner-decided 2026-12-26):

- Values are **scalars only**: int/float, or strings for enum-like keys
  such as `preset`. Ranges, applicability bounds, and DBH/HT expressions
  are explicitly deferred; non-scalar values (lists, objects, null, bools)
  are rejected at load time with a clear message.
- `DESCRIPTION` is allowed as documentation metadata and ignored by
  generators.
- Lookup is an exact string match on TREE_CODE (numeric codes are
  stringified, so CSV code `52` matches key `"52"`), falling back to
  `GENERAL`.
- Precedence when the LPy adapter builds a tree's parameters: built-in
  factory defaults < dictionary entry < module params (the stage's
  `params`). Module params are run-scoped; dictionary entries are
  code-scoped.
- `preset` (LPy adapter) must come from the dictionary, not module params;
  setting it in `params` returns ERROR.

`pt_igarss/dictionary.py` implements `load_dictionary(path)` (validation)
and `resolve_entry(dictionary, tree_code)` (exact match -> GENERAL
fallback). The pipeline's `generate` stage loads the file named by its
`dictionary` param and passes it to the generator constructor.

Stages communicate through the output directory, so each can be re-run
independently. Output layout under `output_dir`:

```
individual_trees/raw/{TREE_UID}_{GENERATOR}.laz   generated tree clouds
individual_tree_skeletons/raw/{TREE_UID}.swc      generated skeletons
individual_trees_raw.parquet                      tree DB (SUCCESS trees only)
generator_log.json                                per-tree call log (incl. ERRORs)
plot/plot_raw.laz                                 trees at designated (X, Y, Z)
plot/plot_ground.laz                              flat-plane ground points
individual_trees/placed/{TREE_UID}_PLACED.laz     rotated/shifted/trimmed clouds
individual_tree_skeletons/placed/{TREE_UID}.swc   placed skeletons
individual_trees_placed.parquet                   placed tree DB (Z = ground level)
placement_log.json                                rotation, z shift, points removed
plot/plot_placed.laz                              ground + placed trees
```

Decisions where the doc is blank or inconsistent (flagged for the owner):

- RAW clouds are named `{TREE_UID}_{GENERATOR}.laz` (doc outputs section)
  rather than `{TREE_UID}.laz` (doc pseudocode); skeletons are `.swc`, not
  `.json`.
- ERROR trees are excluded from the parquet DBs but recorded in
  `generator_log.json` with `STATUS: ERROR`.
- The placed parquet keeps the contract columns; `Z` is the ground elevation
  of the tree base. Rotation/shift/removal details live in
  `placement_log.json`.
- Placement uses the plane elevation as ground level (a plane has one
  level); a DTM stage would replace this with per-tree base intersection.
- Per-point surface codes in LAZ are provisional: `ground=0, trunk=1,
  branch=2, foliage=3` (extra uint8 dimension `surface`; see
  `pointcloud_io.py`).
- Placement shifts each cloud so its lowest sampled point sits exactly at
  ground level; skeleton root nodes (model z=0) can sit sub-millimetres
  below the cloud base — a sampling artifact, not a bug.

## Tree trimming

Add a `trimming` stage to the pipeline (optionally with
`clearance_tolerance`, default 0.25 m). A dense test plot for trimming
lives at `tests/fixtures/trimming_plot/` (25x25 m, 25 trees, jittered 5x5
grid — regenerate with `examples/make_trimming_plot.py`):

```json
{
  "output_dir": "outputs/trimming",
  "pipeline": [
    {"type": "tree_list", "csv": "tests/fixtures/trimming_plot/trees.csv",
     "config": "tests/fixtures/trimming_plot/config.json"},
    {"type": "generate", "generator": "stub", "params": {"seed": 1}},
    {"type": "terrain", "density": 0.05, "seed": 1},
    {"type": "placement", "seed": 1},
    {"type": "trimming", "clearance_tolerance": 1.0, "seed": 1}
  ]
}
```

Trimming reads the PLACED artifacts, detects intersections between skeleton
segments (3D center-line distance vs. interpolated SWC radii sum **plus the
clearance tolerance** — owner decision 2026-12-26; pure capsule tests never
trigger on centimetre-radius branches; the bounding-sphere prefilter
includes the tolerance as well, 2026-12-27), applies the doc's trim rules
(branch-branch: shorter length-back-to-trunk loses; branch-trunk: branch
loses; trunk-trunk: shorter trunk loses above the collision, tie -> higher
Tree ID), and writes `individual_trees/trimmed/`, `individual_tree_skeletons/
trimmed/`, `individual_trees_trimmed.parquet`, `intersections_log.json`,
`trimmed_log.json`, and `plot/plot_trimmed.laz`.

Interpretation decisions (flagged for the owner, also in `trimming.py`'s
docstring): the trim unit for a branch collision is the whole branch
**subtree** at the branch joint, including higher-order sub-branches;
trunk-trunk cuts remove the subtree above the colliding segment; points are
attributed to their nearest skeleton segment; each tree pair is checked once
in the doc's HT/DBH processing order with a per-pair fixpoint; trees without
skeletons pass through untrimmed; a tree left with zero points is dropped
and logged EMPTY; only PLACED inputs are supported (RAW clouds are in
tree-local frames). Tolerance sensitivity on the dense fixture: 0.25 m -> 2
intersections, 1.0 m -> 8, 2.0 m -> 22.

## Verification log

Unique checks run in this project are recorded in
[`tests/CHECKLOG.md`](tests/CHECKLOG.md).
