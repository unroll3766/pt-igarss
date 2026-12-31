# Check log

Running log of each unique verification check in this project: date, what was
verified, command or method, actual result. Repeated identical checks are not
re-logged. Entries are short; this log is the pool we mine for future test
suites.

## 2026-12-26

- example_list.csv schema analysis — `python -c` (pandas
  describe/corr/groupby on the CSV, read-only). Result: DIA is cm with a
  12.7 cm (5 in) inclusion floor (rows exactly at the floor are valid
  data); HT metres; tree_x/tree_y projected CRS. Owner confirmed
  units/floor and loader decisions same day.
- Distribution z-score check on example_list.csv —
  `<pt-igarss-env>/bin/python -c` (pandas/numpy). Result: no rows exceed
  |z| > 3, with or without excluding floor-clamped DBH values. A clean
  example load emits no validation warnings.
- Env pt-igarss created — `conda create -n pt-igarss --override-channels -c
  conda-forge --solver=libmamba python=3.11 numpy pandas pyarrow laspy
  lazrs-python pytest`. Result: python 3.11.18, numpy 2.4.6, pandas 3.1.2,
  pyarrow 26.0.1, laspy 2.7.0, lazrs-python 0.9.0, pytest 9.2.0. Notes: plain
  `lazrs` is not on conda-forge (use `lazrs-python`); the default channel mix
  (defaults + conda-forge) hung the solver past 300 s twice, conda-forge-only
  with libmamba solved in seconds.
- Env verification — `<pt-igarss-env>/bin/python -c`
  import check of numpy/pandas/pyarrow/laspy/lazrs/pytest plus a LAZ
  write/read round-trip (laspy, 2 points, tempfile). Result: all imports OK;
  round-trip OK (2 points, z preserved).
- Registry + contract tests —
  `<pt-igarss-env>/bin/python -m pytest tests/test_registry.py -q`
  from repo root. Result: 8 passed. First run had 1 failure (module-global
  registry leaked registrations between tests); fixed with an autouse
  monkeypatch fixture giving each test an isolated registry copy — first
  occurrence logged here per log rules.
- Tree-list loader tests —
  `<pt-igarss-env>/bin/python -m pytest tests/test_tree_list.py -q`
  from repo root. Result: 20 passed. First run had 1 failure that exposed a
  real loader bug: the outside-plot warning loop zipped the unmasked TREE_UID
  array with masked coordinate arrays, attributing warnings to the wrong
  tree; fixed by masking uids with the same boolean mask (root cause, not a
  test patch).
- Stub generator + SWC writer tests —
  `<pt-igarss-env>/bin/python -m pytest tests/test_stub_generator.py -q`
  from repo root. Result: 15 passed on first run (generation success, point
  reach/z bounds, skeleton structure, SWC 7-column format, determinism by
  seed, ERROR status on non-positive dbh/ht, sub-breast-height trees,
  registry integration, SwcSkeleton validation rejections).
- End-to-end smoke (loader -> registry -> stub -> SWC files) —
  `<pt-igarss-env>/bin/python -c` script from repo root:
  load the example tree list via examples/tree_list_config.example.json,
  generate stub trees for the first two rows, write SWC to a temp dir.
  Result: all rows loaded, zero validation warnings; both trees SUCCESS;
  SWC files written with correct header and parent chains.
- Full suite, all modules together —
  `<pt-igarss-env>/bin/python -m pytest -q` from repo
  root. Result: 43 passed (8 registry + 20 tree-list + 15 stub/SWC) in
  ~1.2 s; also passed with `-p no:randomly`. Confirms no cross-file
  interference (registry isolation fixture, built-in generator
  registration).

## 2026-12-26 (vertical slice session)

- laspy extra-dimension API probe —
  `<pt-igarss-env>/bin/python -c`: add_extra_dim(
  ExtraBytesParams(name="surface", type=uint8)) + write/read round-trip.
  Result: extra dim persists in LAZ, values and xyz round-trip exactly;
  header offsets stay [0,0,0] unless set (write_laz sets them to the cloud
  minimum for precision).
- LAZ I/O tests — `... -m pytest tests/test_pointcloud_io.py -q`. Result:
  6 passed first run (xyz + surface-code round-trip incl. large absolute
  coords, unknown label/code rejection, empty-cloud rejection).
- SWC read/transform tests — `... -m pytest tests/test_skeleton.py -q`.
  Result: 6 passed first run (read round-trip, comment/blank skipping,
  malformed/empty rejection, rotate-then-translate correctness, original
  untouched).
- Terrain tests — `... -m pytest tests/test_terrain.py -q`. Result: 5
  passed first run (count = round(density*area), bounds, disc membership
  for circular plots, seed determinism, jitter bounds, invalid params).
- Pipeline tests — `... -m pytest tests/test_pipeline.py -q`. Result: 10
  passed. First run had 2 failures from a wrong test expectation: the stub's
  lowest *sampled* point sits ~0.4 mm above z=0, so placement's z_shift is
  plane_z minus that gap (cloud bottom exactly at ground, per doc), not
  plane_z itself; skeleton root nodes (model z=0) land sub-mm below the
  cloud base. Behavior confirmed correct against the doc; expectations
  fixed to assert cloud-bottom-at-ground and skeleton/cloud base agreement
  within 1 mm. Logged as first occurrence.
- Vertical slice end-to-end run —
  `.../bin/python examples/run_vertical_slice.py --output-dir
  outputs/vertical_slice --max-trees 4 --ground-density 0.02` from repo
  root, then independent read-back verification script. Result: exit 0, no
  stderr; 4/4 trees generated+placed; 21 artifacts written; plot_placed.laz
  = 40,000 ground + 6,776 tree points (labels ground/trunk/branch); every
  placed tree centroid at its target (X, Y) with zmin = 0.0000; rotations
  in [0,360); 0 points removed; placed parquet Z = 0.0 (plane level).
  Doc's v0.1 "done" criterion met (>= 2 trees with cloud + skeleton, placed
  on a plane, output created).
- Full suite after vertical slice — `... -m pytest -q` from repo root.
  Result: 70 passed in ~3 s (6 io + 6 skeleton + 5 terrain + 10 pipeline +
  previous 43).

## 2026-12-26 (trimming session)

- Dense fixture generated — `examples/make_trimming_plot.py` (seed 20261226):
  25 trees, 25x25 m, nearest-neighbour spacing 2.76-5.87 m (median 3.56),
  360 pairs within 6 m; loader round-trip clean (identity transform,
  origin (0,0), no warnings).
- Zero-intersection debug / clearance analysis — smoke run with --trim gave
  0 intersections; read-back analysis script computed min segment-pair
  clearance (dist - r_a - r_b) over all tree pairs: closest pair 0021-0022
  at 0.067 m, next 0.136 m. Conclusion: detection code correct; pure capsule
  intersection never triggers because stub branch wood radii are 1-3 cm.
  Owner decision: capsule test + configurable clearance tolerance
  (default 0.25 m).
- Tolerance sensitivity on dense fixture (seed 1) — example script runs:
  0.25 m -> 2 intersections, 0.5 m -> 2, 1.0 m -> 8, 2.0 m -> 22.
- Trimming smoke inspection at tolerance 1.0 — read-back of logs: 8
  intersections (5 branch_trunk, 3 branch_branch), 7 trees with points
  removed (801 points total, whole branches of 2-4 segments cut), all 25
  trees retained in trimmed DB.
- Trimming tests — `... -m pytest tests/test_trimming.py -q`. Result: 8
  passed first run (branch-branch shorter-loses, branch-trunk branch-loses,
  trunk-trunk shorter-loses-above-collision with surviving lower trunk,
  trunk-trunk tie -> higher UID + EMPTY drop, tolerance on/off detection
  control, no-intersection no-op, raw-stage rejection, dense fixture
  end-to-end with point conservation and seed determinism).
- Full suite after trimming — `... -m pytest -q` from repo root. Result:
  78 passed in ~8.7 s.

## 2026-12-26 (collision-scaling experiment, owner-confirmed hypothesis)

- Collision-scaling experiment — scratch script /tmp/exp_collisions.py (not
  committed; outputs in /tmp/exp/) driving run_vertical_slice with
  generator_params {"n_branches": nb} and variant fixtures generated in
  /tmp (denser 15x15 m; larger trees HT 18-28 m on the 25x25 m layout).
  Owner hypothesis: bare-bones generator -> few collisions; denser plots
  with larger canopies -> more. Result (intersections, seed 1):
  baseline 25x25 m HT 10-16: nb=3 tol 0.25 -> 2, tol 1.0 -> 8; nb=16
  tol 0.25 -> 17, tol 1.0 -> 77. Denser 15x15 m: nb=3 -> 5 / 33; nb=16
  tol 1.0 -> 238. Larger trees HT 18-28 on 25x25 m: nb=3 -> 7 / 25; nb=16
  tol 1.0 -> 180. Rule mix at nb=16 tol 1.0: branch_branch dominates
  (50/77 baseline, 99/238 dense, 97/180 big); trunk_trunk still 0 in all
  runs. Runtime scaled ~3 s (nb=3) -> 15-20 s (nb=16): pair checking is
  O(pairs x segments^2); real generators will need spatial indexing.
  Hypothesis CONFIRMED; note detection is skeleton-center-line based, so
  segment count x reach x spacing drive collisions, not foliage volume.
- Stub second-order enrichment + trimming subtree fix —
  `... -m pytest tests/test_stub_generator.py tests/test_trimming.py -q`:
  27 passed. New regression test test_branch_trim_removes_second_order_
  subtree verified by stash-revert of pt_igarss/trimming.py: with the old
  same-order segment marking the test crashes with "ValueError: node 6 has
  unknown parent 4" (orphaned order-2 node); with the subtree-based marking
  it passes. First version of the scene was weaker (order-2 branch started
  on the collision line, so old code failed only on duplicate log entries);
  scene moved the sub-branch to the first-order start node outside the
  other tree's reach to isolate the orphan scenario. Logged as first
  occurrence.
- Full suite after stub enrichment — `... -m pytest -q` from repo root.
  Result: 82 passed in ~26 s (4 new tests; the order-2 fixture end-to-end
  test dominates runtime, ~20 s, due to O(pairs x segments^2) pair checking
  with 41 segments/tree).
- LPy env + API probes (2026-12-26) — created dedicated env `pt-igarss-lpy`
  (conda create -n pt-igarss-lpy --override-channels -c openalea3 -c
  conda-forge --solver=libmamba python=3.11 openalea.lpy numpy pandas
  pyarrow laspy lazrs-python pytest; openalea.lpy 3.15.4 + plantgl 3.23.2).
  Probed with the env interpreter: Lsystem(path).derive()/str()/interpret()/
  generateScene() chain works; each Internode module emits exactly
  [cylinder, marker sphere] in string order (hand-verified on 24 shapes);
  pgl.tesselate(shape.geometry) gives world-coordinate TriangleSet;
  openalea.mtg NOT installed (SWC built directly from string parse +
  scene markers instead). First occurrence.
- LPy adapter template height fix (2026-12-26) — first template let the
  top lateral attach at the main tip so z_max=13.49 > HT=12. Fixed by
  emitting the lateral bracket BEFORE the produced internode plus an
  age-taper on lateral length. Verified with the env interpreter on
  /tmp/adapter_proto.py: z_max == HT exactly at HT=12/20/6 m, radial
  spread scales with HT (1.47/2.42/0.69 m). First occurrence.
- LPy adapter module + tests (2026-12-26) —
  `.../pt-igarss-lpy/bin/python -m pytest tests/test_lpy_adapter.py -q`:
  11 passed in 15.8 s (incl. 25-tree dense-fixture end-to-end with trim;
  ~0.15 s/tree generation). Full suite in BOTH envs from repo root:
  main env `.../pt-igarss/bin/python -m pytest -q` -> 82 passed, 1 skipped
  (lpy tests skip via importorskip); lpy env -> 93 passed in 41 s.
  First occurrence.
- LPy example-script run (2026-12-26) —
  `.../pt-igarss-lpy/bin/python examples/run_vertical_slice.py --tree-list
  tests/fixtures/trimming_plot/trees.csv --config .../config.json
  --output-dir /tmp/lpy_slice --generator lpy --trim --clearance-tolerance
  1.0 --seed 1`: 25/25 trees generated, placed, trimmed; 5 intersections
  (stub morphology gave 8 at the same tolerance — different branch
  geometry, plausible). First occurrence.
- LPy adapter port: scratch protos -> repo (2026-12-26) — rewrote
  pt_igarss/generators/lpy_adapter.py with generic (default) + fir presets
  (tree code FIR selects fir; GENERAL/unknown -> generic), stochastic
  seeded structure (generic: precomputed jittered LENGTHS summing to
  exactly HT + rule-driven 0-3 branches/node; fir: whorls + droop +
  conical crown), foliage points, data-driven scene walk (shape
  classification by base geometry type), runtime crown-within-HT check.
  Added foliage=3 to pointcloud_io SURFACE_CODES (owner-approved).
  Rewrote tests/test_lpy_adapter.py (17 tests: presets, determinism,
  seed-variety, crown-within-HT across seeds, varied internode lengths
  summing to HT, fir whorl/droop/crown-base structure, density param,
  error paths, e2e with trim) + all-labels roundtrip test in
  test_pointcloud_io.py. Full suite from repo root: main env 83 passed +
  1 skipped (26.9 s); lpy env 100 passed (85 s). First occurrence.
- Port bug caught by the new runtime check (2026-12-26) — embedding the
  generic LENGTHS list rounded to 6 decimals made their sum exceed HT by
  up to ~4e-6, tripping the crown-within-HT ERROR on some seeds (the
  scratch protos had no runtime check, only external verification with
  looser tolerance). Fixed by rounding to 9 decimals (sum error ~1e-9).
  Lesson: runtime invariants catch what external spot-checks miss; also
  verify invariants across a seed x size grid, not single combos.
  First occurrence.
- LPy port e2e runs (2026-12-26) — examples/run_vertical_slice.py with
  the pt-igarss-lpy interpreter on 3-tree fixture subsets, --generator
  lpy --trim --clearance-tolerance 1.0 --seed 1: generic preset 3/3
  generated/placed/trimmed, 8 intersections (output /tmp/port_e2e_generic);
  fir preset (scratch CSV with TREE_CODE=FIR, /tmp/fir_trees.csv) 3/3,
  9 intersections (/tmp/port_e2e_fir). First occurrence.

## 2026-12-27 (pipeline runner + tree-code dictionary session)

- Tree-code dictionary mechanism (2026-12-27) — new pt_igarss/dictionary.py
  (load_dictionary validation: non-empty object, GENERAL required, entries
  are objects, scalar values only — lists/dicts/null/bools rejected with a
  "ranges, bounds, and expressions are deferred" message; strings allowed
  for enum keys; resolve_entry: exact str match -> GENERAL fallback, numeric
  codes stringified) + dictionary moved onto the TreeGenerator base-class
  constructor (doc: dictionary is a tree-generator-module input; stub
  ignores it, LPy adapter reads it). tests/test_dictionary.py: 11 tests.
  Owner decisions 2026-12-26/27: floats/scalars only (no ranges, bounds, or
  DBH/HT expressions — deferred); preset is a validated string enum
  allowed in dictionary entries; preset in module params must ERROR.
- LPy adapter dictionary-layering (2026-12-27) — default_params resolves
  the dictionary entry per tree code (preset key selects generic|fir
  template; other entry keys override built-in defaults; DESCRIPTION
  ignored); generate() ERRORs if "preset" arrives via module params;
  n_iter auto-computed (required_iter) when absent, validated >= required.
  Precedence: built-in defaults < dictionary entry < module params
  (owner-confirmable). tests/test_lpy_adapter.py rewritten for
  dictionary-driven behavior incl. new preset-in-module-params ERROR test.
- JSON pipeline runner (2026-12-27) — new pt_igarss/pipeline_runner.py:
  run_pipeline(spec, base_dir) / run_pipeline_file(path); stage types
  tree_list, generate, terrain, placement, trimming register in STAGES;
  input paths resolve relative to the pipeline file's directory, output_dir
  against CWD; unknown stage type / missing output_dir / empty pipeline /
  stage-order mistakes raise ValueError naming the stage. run_generation
  gained generator_kwargs (constructor args, e.g. dictionary) and now
  passes module params unmerged (generators merge their own defaults).
  examples/run_vertical_slice.py (argparse script) deleted on owner
  request; replaced by examples/run_pipeline.py (single positional arg =
  pipeline JSON) + examples/pipeline.example.json,
  pipeline_lpy.example.json, lpy_dictionary.example.json. The
  run_vertical_slice *function* in pipeline.py was kept (tests use it).
  tests/test_pipeline_runner.py: 14 tests (full pipeline + artifacts,
  stage omission, max_trees, error paths, relative-path resolution,
  output_dir-vs-CWD, dictionary pass-through and rejection).
- Full suites after the above (2026-12-27) — from repo root: main env
  `<pt-igarss-env>/bin/python -m pytest tests/ -q`:
  110 passed + 1 skipped (27.1 s); lpy env
  `<pt-igarss-lpy-env>/bin/python -m pytest tests/ -q`:
  129 passed (85.6 s). First occurrence.
- Pipeline runner e2e (2026-12-27) — examples/run_pipeline.py:
  (a) stub example (main env): 10/10 trees generated+placed, 100000 ground
  points (outputs/pipeline_example); (b) lpy example (lpy env, dictionary
  with SPCD "52" -> generic entry matching the example CSV codes): 2/2
  generated/placed/trimmed, 0 intersections (outputs/pipeline_lpy_example);
  (c) fir via scratch spec (/tmp/pt_fir_pipeline, /tmp/fir_trees.csv with
  TREE_CODE=FIR, dictionary FIR -> {preset: fir, droop: 12.0, n_whorl: 5}
  plus module param n_whorl: 3): 2/2 generated/placed/trimmed; generator_log
  confirms precedence live — preset=fir and droop=12.0 from the dictionary,
  n_whorl=3 from module params (module wins). First occurrence.

## 2026-12-27 (adversarial review + fixes)

- Adversarial review pass (2026-12-27) — read all 12 modules; 4 probes in
  /tmp/pt_review. Verified by execution: duplicate TREE_UIDs silently
  corrupt outputs (2 parquet rows, 1 cloud file, same cloud placed twice ->
  duplicate trees in plot_placed); trimming broad-phase prefilter ignores
  clearance_tolerance (synthetic scenes, gap 0.5 m, tol 1.0 -> 0 logged
  though narrow phase collides); placement anchors on cloud min-z not trunk
  base (sub-zero point -> trunk base floats 0.5 m, 10 m tree tops at
  12.5 m); NaN dbh bypasses generator guards (confusing
  "cannot convert float NaN to integer" ERROR); CSV UID "0001" mangled to
  "1" by pandas int parsing; circular-plot outside-check uses bbox not
  radius (tree 13.44 m from center of R=10 plot, no warning);
  max_trees=-1 silently drops last row. Owner ruled placement min-z is
  always the trunk base (generator contract assumption) — no code change
  for that finding.
- Fix 1: duplicate-UID rejection (2026-12-27) — load_tree_list raises
  ValueError listing duplicate UIDs (artifact files are named by UID).
  Tests: test_duplicate_uids_raise, test_uids_colliding_after_parse_raise
  ("1" vs "0001" collide after int parse). Main env suite after: see
  below. First occurrence.
- Fix 2: prefilter includes clearance_tolerance (2026-12-27) —
  _process_pair broad phase now skips only when center_dist > r_a + r_b +
  tolerance. Regression test test_prefilter_includes_clearance_tolerance
  (2 m trunks at x=0/2.5, disjoint bound spheres, tol 2.5 -> 1
  trunk_trunk intersection, higher UID loses tie): verified FAILING on the
  old code via git stash (assert 0 == 1) and passing on the fixed code.
  First occurrence.
- Full suites after both fixes (2026-12-27) — main env: 113 passed +
  1 skipped (32.8 s); lpy env: 132 passed (101.8 s). First occurrence.

## 2026-12-27 (open findings register)

- Open findings register (2026-12-27) — lower-severity items from the
  adversarial review, tracked here until fixed. Status at registration:
  OPEN = not yet fixed; NEEDS-OWNER = fix requires an owner decision.
  1. CSV UID/TREE_CODE mangled by pandas int parsing ("0001"->"1") — OPEN
  2. Circular-plot outside-check uses bounding box, not radius — OPEN
  3. NaN/inf bypass generator positivity guards (confusing late ERROR) — OPEN
  4. No cycle detection in SWC parent chains (hang in build_segments) — OPEN
  5. Runner mislabels unknown generator as "missing input (check stage
     order)"; max_trees=-1 silently drops last row — OPEN
  6. pipeline.py docstring overclaims disk resume; base.py docstring stale
     (dictionary "lives inside the generator module"); min-z=trunk-base
     contract invariant undocumented — OPEN (docs)
  7. vertical_jitter exposed in terrain but placement uses single plane_z
     (floating trees) — NEEDS-OWNER (placement semantics for jittered ground)
  8. MAX_PAIR_ITERATIONS=1000 RuntimeError aborts whole trimming run —
     NEEDS-OWNER (per-pair failure policy)
  9. Dictionary allows string values for any key; LPy interpolates strings
     raw into executable source — NEEDS-OWNER (validation policy)
  10. No upper bound on LPy n_iter (runaway derivation, no timeout) —
     NEEDS-OWNER (bound value)
  11. Stub/LPy param floors: points_per_m2<=0 still emits points;
     n_trunk_segments=0 cloud/skeleton mismatch — NEEDS-OWNER (validation
     strictness)
  12. Trunk-trunk tie-break compares UIDs lexicographically ("10"<"9") —
     NEEDS-OWNER (numeric-aware compare vs padded-UID convention)
  13. generators/__init__ ImportError guard misses OSError from broken
     native libs (whole package import fails) — OPEN (small)
  14. UIDs unsanitized in filenames/glob patterns; read_laz on foreign LAZ
     raises raw KeyError — OPEN (low, local single-user tool)

## 2026-12-27 (small-fixes batch 1)

- Batch 1 fixes (2026-12-27) — register items 1-6 fixed; items 7-12 remain
  NEEDS-OWNER, 13-14 OPEN. Fixes and verification:
  1. String preservation: load_tree_list reads TREE_UID/TREE_CODE with
     pandas dtype=str (unknown dtype keys are ignored by pandas, verified
     by probe, so missing-column errors still fire from source_column).
     Test test_zero_padded_uids_and_codes_preserved ("0001"/"0010",
     codes "052"/"52"). Replaces test_uids_colliding_after_parse_raise
     (premise obsolete: "1" and "0001" no longer collide).
  2. Circular disc check: outside-test now hypot(local - (R,R)) > R with a
     circular-specific warning message. Test
     test_circular_plot_outside_disc_warns (bbox-corner tree 13.4 m from
     disc center warns; nothing dropped).
  3. Non-finite guards: stub + lpy_adapter reject NaN/inf dbh/ht up front
     with "must be finite and positive" (previously NaN bypassed `<= 0`
     and failed later with "cannot convert float NaN to integer").
     Both nonpositive-input tests extended with nan/inf cases asserting
     "finite" in the message.
  4. SWC cycle detection: SwcSkeleton.__post_init__ walks every parent
     chain; cyclic graph with one root elsewhere now raises ValueError
     (previously hung trimming's branch-root walk). Test
     test_skeleton_rejects_parent_cycle.
  5. Runner: KeyError wrap no longer mislabels unknown generators as
     stage-order problems; max_trees < 0 raises ValueError (previously
     df.head(-1) silently dropped the last row). Tests
     test_unknown_generator_error_is_accurate,
     test_negative_max_trees_rejected.
  6. Docs: pipeline.py resume overclaim corrected (in-memory context, no
     skip-existing); base.py dictionary docstring updated to
     constructor-supplied; min-z = trunk-base invariant written into the
     generate() contract (owner decision 2026-12-27).
- Suites after batch 1 (2026-12-27) — main env: 117 passed + 1 skipped
  (30.1 s); lpy env: 136 passed (91.0 s). E2E re-run after the dtype
  change: stub example 10/10 placed; lpy example 2/2 trimmed, 0
  intersections, no warnings (dictionary key "52" still matches the
  string SPCD column). First occurrence.

## 2026-12-27 (example data)

- Synthetic example tree list — `examples/example_list.synthetic.csv`
  added (16 rows, same schema as the loader source columns, SPCD 52
  throughout, three rows at the 12.7 cm floor, per-row mu/sd designed so
  max |z| = 1.63 (DBH) / 1.47 (HT) — no validation warnings by
  construction; coordinates synthetic). Example configs use placeholder
  plot geometry; example pipeline JSONs and the example loader tests
  repointed to the synthetic file.
- Verification: main env 117 passed + 1 skipped (29.2 s); lpy env 136
  passed (88.4 s). E2E both example pipelines on the synthetic CSV:
  stub 10/10 generated+placed; lpy 2/2 generated+placed+trimmed, 0
  intersections, no warnings (dictionary key "52" matches). First
  occurrence.

## 2026-12-27 (final checks)

- Grep sweep of tracked files — patterns for absolute home paths,
  precise projected coordinates, and per-tree values from the local
  data file. Result: no matches. Example CSV confirmed synthetic: zero
  row or value overlap with the local file except the shared 12.7 cm
  inclusion-floor constant (a design parameter in both files).
- Full suites on the final tree — from repo root: main env
  `<pt-igarss-env>/bin/python -m pytest tests/ -q`: 117 passed + 1
  skipped (30.2 s); lpy env
  `<pt-igarss-lpy-env>/bin/python -m pytest tests/ -q`: 136 passed
  (92.3 s). First occurrence on this tree.

## 2026-12-27 (LPy preset tuning vs old-repo SST demo)

- Template parameterization back-compat: added generic `crown_base` +
  `profile_a/profile_b` (both presets) with legacy-preserving defaults;
  verified baseline metrics identical pre/post refactor (n_points
  115945/134851/19848/14363, crown_over_ht 0.655/0.656/0.317/0.317
  unchanged) and 19/19 adapter tests passed. First occurrence.
- Sampler root cause found via tessellated-area probe: per-shape
  `max(1, round(area*density))` floor made leaf points track blade count
  (~9 Extrusion slices per blade), not area (fir cylinders 84% of area
  received 10% of points). Fixed with stochastic rounding (owner-approved
  behavior change); post-fix fractions track area. Full suites green.
- Preset tuning: 8 rounds against old-repo `examples/plot_demo` reference
  (realized DBH/HT, cloud fractions, crown geometry from committed
  outputs), 3-seed means; final params in built-in defaults +
  `examples/sst_demo_dictionary.json`. E2E `examples/pipeline_sst_demo.json`
  (lpy env): 4/4 generated+placed+trimmed, 1 intersection; output-file
  metrics vs SST ref — foliage frac 0.775/0.742/0.714/0.793 vs
  0.754/0.791/0.715/0.787; crown/HT within 0.03; crown base within 0.03;
  realized DBH exact. Known limits: no cascading splits (single-axis
  generic), max order 2 vs SST 3-4, conifer stem frac low (constant-radius
  internodes vs SST taper), residual conifer branch wood (SST labels all
  lateral points foliage), crown_base snaps to internode boundaries.
- Test update: `test_fir_whorls_droop_and_crown_base` now passes explicit
  droop=8.0/droop2=10.0 (was implicitly depending on old default droop=8;
  tuned default 2.0 with branch_angle=88 lets first lateral internodes
  rise ~2 degrees). Full suites on final tree: lpy env 136 passed
  (114 s); main env 117 passed + 1 skipped (29 s). First occurrence.

## 2026-12-30 (LPy texture retune round 2 vs old-repo SST demo)

- Root cause of round-1 visual mismatch: SST samples stem points densely per
  m2 and foliage sparsely over large branch-ribbon leaf areas, so point
  fractions != area fractions. Round 2 emulates this with two new opt-in
  adapter features (defaults preserve legacy behavior exactly):
  `leaves_per_node` (int N renders N leaf brackets per site at even roll
  spacing; None = legacy 4/3/2/2 literals) and per-class
  `trunk/branch/foliage_density_factor` sampling-density multipliers
  (default 1.0). First occurrence.
- Back-compat verified exact: pre-change params reproduce identical metrics
  post-change; new tests pin explicit-1.0-factors == default cloud (bit-equal
  points) and leaves_per_node foliage scaling with unchanged skeleton.
  Adapter tests 21 passed; full suites: lpy env 138 passed (128 s), main env
  117 passed + 1 skipped (29 s). First occurrence.
- Tuning rounds T1-T7 (multi-seed harness): final per-code params promoted to
  `examples/sst_demo_dictionary.json` (HW/DF/PP incl. per-code points_per_m2
  8/9/7); module-level points_per_m2 removed from
  `examples/pipeline_sst_demo.json` because module params override dictionary
  entries. Repo loaders verified to resolve each code to the tuned params.
- E2E verified as two 2-tree batches (HW 001/002, conifer 003/004; same
  dictionary values, repo run_pipeline.py, all 5 stages): 4/4 generated +
  placed + trimmed, 0 intersections. Output-file metrics vs SST ref:
  n_points 2791/3260/2342/1773 vs 2757/3328/2560/1843; foliage frac
  0.759/0.724/0.713/0.791 vs 0.754/0.791/0.715/0.787; crown/HT within 0.03;
  crown base within 0.02; foliage 0.5 m voxel counts 899/1017/639/429 vs
  1093/1111/620/431. Renders (compare_00{1-4}.png) show matching gestalt;
  residual differences: LPy crowns more uniform than SST's irregular lobes,
  conifer whorl tiers less separated, 002 stem frac 0.156 vs 0.111, conifers
  carry 1-3% branch-class points where SST has none. Single-process 4-tree
  example run not yet executed (exceeds 300 s command limit; background
  launch blocked by approval layer) — pending owner go-ahead. First
  occurrence.

## 2026-12-30 (plot demo mirror: DTM terrain + shrub/grass modules + full run)

- New modules unit-tested: test_terrain.py (+7: diamond-square determinism,
  GridField bilinear elevation, random-DTM relief bounds), test_spatial.py
  (GridIndex radius queries vs brute force; voxel_infill_volume sphere +6%
  at voxel 0.05, ellipsoid probe 0.275 vs primitive 0.251), test_shrubs.py
  (9: cover cell eligibility, tree exclusion mask DBH/2+tree_distance,
  min_max_width sliver rejection, ellipsoid z_local>=0 contract, lump-noise
  determinism, place-stage drape/zero-point guard), test_grass.py (5:
  Bernoulli thinning rate, u^2 height bias, attenuation^n, proximity
  removal). Suites green: main env 146 passed + 1 skipped; lpy env
  167 passed. First occurrence.
- DTM-aware placement verified (test_pipeline.py +1): per-tree base_z =
  min DTM under base disc (center + 16 rim points); below-ground trim
  tested against the continuous DTM surface, not the sampled ground cloud.
- voxel_infill_volume rewritten after white-noise shrub surfaces made the
  plain flood fill leak: dilated (26-neighborhood) flood barrier + outer-ring
  trim; close_gaps default True. Known limitation (documented in code):
  open surfaces can report ~1 spurious voxel layer; sparse-survivor
  recompute (VOLUME_PLACED) is a rough lower bound, not a true volume.
- Shrub radial noise changed from white noise to a smooth lump field
  (plane waves in direction space, drawn once per shrub, shared by volume
  probe and cloud) — white noise made voxel infill leak and gave spiky
  surfaces. First occurrence.
- Full 9-stage demo executed via checkpointed staged driver
  (/tmp/pt_lpy_tune/run_demo_staged.py, pickle ctx; per-tree LPy generate
  calls identical to in-process run since LPy reseeds per generate()).
  Spec: examples/pipeline_plot_demo.json (seed 42, circular R15 plot,
  4-tree list mirroring old repo plot_demo.csv, random DTM relief 8 m,
  shrubs target cover 0.5, grass density 1.0). Outputs in
  outputs/plot_demo/ (gitignored, 1.1 MB, 47 files). First occurrence.
- Validation vs old repo examples/plot_demo (script
  /tmp/pt_lpy_tune/validate_demo.py, laspy in ssf env): total points
  26360 vs 26970; class counts ground 4241 vs 4241 (exact), trunk 1809 vs
  1846, branch 790 vs 654, foliage 7336 vs 7988, shrub 549 vs 600, grass
  11635 vs 11641; class fractions within ~2 pp on every class. Per-tree vs
  SST reference: n 2663/3149/2366/1777 vs 2757/3328/2560/1843; foliage
  frac 0.747/0.708/0.720/0.794 vs 0.754/0.791/0.715/0.787; realized HT
  22.26/23.71/19.11/16.40 vs inventory 22.72/24.06/19.20/16.48 (~2% under,
  seed-42 jitter; SST pins +/-1%). Shrubs 0.95x0.89x0.67 and 0.94x0.94x0.54
  vs old 0.89-0.91 w / 0.55-0.60 h; V_PRIMITIVE 0.298/0.248 vs old
  0.248/0.239. Grass volume 11.06 m3 vs old 10.54. Trimming intersections
  0. Render /tmp/pt_lpy_tune/plot_demo_compare.png (old vs new, front+top
  by class) inspected: trees/shrubs/grass/DTM all present and comparable.
- KNOWN DIFFERENCES vs old demo (verified, not defects in new code): (1)
  old demo cloud populates only ~18x15 m of its declared R15 plot (its DTM
  asc covers x[-10.1,10.1] y[-8.6,8.6]) while the new demo covers the full
  30 m disc — declared plot geometry matches (R15, area 706.86 m2, same
  tree positions) but per-area densities differ (~2.5x denser in old);
  (2) surface codes shrub=4/grass=5 (provisional) vs old demo's 8/9;
  (3) SHRUB_ID/tree_id extra LAZ dimensions deferred (point-cloud schema
  parked); (4) shrub pattern random-only (uniform/clustered semantics TBD
  in design doc); (5) realized HT ~2% under inventory (LPy jitter vs SST
  pinning). First occurrence.
