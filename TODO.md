# TODO — pt-igarss

Checklist of pending work, consolidated 2026-12-27. Cross-references:
`tests/CHECKLOG.md` holds the open-findings register (items numbered below)
and the verification log; `pt_refactor.md` is the design doc.

## Design-doc modules not yet built

- [ ] **DTM terrain** (named in the v0.1 scope: "plane, DTM provided") —
  user-provided DTM / random DTM sampling; placement intersecting each
  tree's base circle with the DTM for per-tree ground elevation; below-ground
  point trimming; truncated-cylinder skeleton base on uneven terrain.
- [ ] **Plot database generator** — `PLOT.parquet` (shape/size/center, tree
  count, basal area, volumes: skeleton sum-of-parts, voxelized infill
  fallback).
- [ ] **FIA inventory → tree list helper** — TPA modifier, MIN_DIST,
  NUM_TRIES, EDGE_EFFECTS placement algorithm.
- [ ] **Target point density as a function of DBH/HT** (doc input #3) —
  `points_per_m2` is currently flat.
- [ ] **Branch-order point attributes** — doc: skeletons should populate
  point attributes such as branch order; points currently carry surface
  labels only.
- [ ] **Skeleton submodule** for generators that cannot export skeletons
  (doc TBD).
- [ ] Further generator adapters (SimpleSynthTree, SpeedTree, ...).

## Deferred owner decisions

- [ ] Dictionary ranges / applicability bounds / DBH-HT expressions
  (deferred 2026-12-26; loader currently rejects non-scalars).
- [ ] Dictionary editor tool (old repo's `param_editor.py` is the model:
  derive-from-tree-list, cell edit, 3D preview, save JSON).
- [x] Fir preset structure tuning (branch spacing variability, foliage
  density, more droop) — done 2026-12-27: generic + fir presets tuned
  against the old-repo SST demo; texture retune of the demo dictionary
  2026-12-30 (per-class density factors, leaves_per_node); see
  `examples/sst_demo_dictionary.json` and `tests/CHECKLOG.md`. Known
  structural limits recorded there.
- [ ] Semantic surface codes (`ground=0…foliage=3`) still provisional.

## Open review findings (register in tests/CHECKLOG.md)

Needs owner decision first:

- [ ] #7 vertical_jitter vs placement's single plane_z (floating trees) —
  placement semantics for jittered ground.
- [ ] #8 MAX_PAIR_ITERATIONS=1000 aborts the whole trimming run — per-pair
  failure policy.
- [ ] #9 dictionary allows string values for any key; LPy interpolates
  strings raw into executable source — validation policy.
- [ ] #10 no upper bound on LPy n_iter (runaway derivation) — bound value.
- [ ] #11 stub/LPy param floors (points_per_m2<=0 still emits points;
  n_trunk_segments=0 mismatch) — validation strictness.
- [ ] #12 trunk-trunk tie-break compares UIDs lexicographically —
  numeric-aware compare vs padded-UID convention.

Small, no decision needed:

- [ ] #13 generators/__init__ ImportError guard misses OSError from broken
  native libs (whole package import fails).
- [ ] #14 UIDs unsanitized in filenames/glob patterns; read_laz on foreign
  LAZ raises raw KeyError.

## Engineering debt / cleanup

- [ ] Trimming spatial indexing — pair-checking is O(pairs × segments²);
  generic LPy trees carry ~90–140 segments.
- [ ] Skip-existing resume for re-run stages (docstrings now state it is
  not implemented; the doc's artifact model implies it).
- [ ] `run_vertical_slice()` function in pipeline.py kept only for tests —
  migrate tests to the JSON runner and remove, or keep as convenience API
  (owner call).
- [ ] Realistic plot geometry for examples (the example config and
  synthetic example CSV currently use placeholder geometry).
- [ ] pointcloud_io per-point Python loops for surface codes (slow at
  plot scale).
