Plausibilitree is a series of modules and submodules to create visually and ecologically plausible forest stands in 3D. Modules and submodules are laid out in the order in which they occur (nested by header). Optional modules are flagged as such in the header.

# Pipeline

We follow PDAL style pipeline approach. The user specifies the modules they want to use, with global parameters shared between modules and submodules. If the user doesn’t specify a parameter in the pipeline, default values are used. If the user specifies a global parameter (like seed), it is used in all applicable modules and submodules. If the user specifies a module parameter different from a global parameter, the module specified one is used.

## Global variables

seed (int) \- Set a global default for all random seeds  
plot\_shape (“circle” or “rectangle”) \- Controls whether trees are from a circular or rectangular plot  
plot\_size (float or \[float,float\]) \- Sets the radius (if circular) or length, width (if rectangular) in meters. Defaults to 7.3152 for circle (FIA radius subplot radius) or \[30,30\] for rectangle (LANDSAT pixel)  
overwrite (bool) \- If set to true, any prior outputs will be overwritten. Otherwise, the program will fail if a file already exists. Defaults to false. 

## Example

{  
	“output\_dir”: “/path/to/outputs/plot”,  
	“seed”: 42,  
	“plot\_shape”: “circle”,  
	“plot\_size”: 14,  
	“pipeline”: \[  
		{  
“type”: “tree\_list”,  
	“filepath”: “/path/to/input.csv”  
},  
		{  
“type”: “tree\_generator”,  
	“generator”: “lpy”,  
“dictionary”: “/path/to/dictionary.json”,  
“points\_per\_m2”: 500  
},  
{  
“type”: “terrain”,  
	“dtm”: “plane”,  
“density”: 0.05  
},  
{  
“type”: “placement”,  
	“max\_tries”: 10  
},  
{  
“type”: “trimming”  
}  
\]  
}

# Tree generator module

## Inputs

1. Tree list  
   1. A table that represents a given plot to be generated  
   2. Required rows: local position (x,y coordinate pair in meters), diameter at breast height (trunk diameter at 1.37 m above ground), and tree height (highest point measured on the tree in meters), tree code (e.g. species, functional group)  
   3. Optional rows: tree\_UID, lat/lon (in EPSG:4326), elevation (EPSG:5773)  
   4. Notes: See Helper Tool: FIA inventory for an example to transform a FIA table into the desired input.  
2. Tree code dictionary  
   1. This is a software-specific table that parameterizes a tree generator module given a DBH, HT, and TREE\_CODE.  
   2. Required columns: DBH, HT, TREE\_CODE,   
   3. Notes: A “GENERAL” TREE\_CODE is required. The user is responsible for generating other TREE\_CODE entries (see Helper Tool: Tree Parameters for an example).  
3. Target point density as function of DBH/HT (optional)  
   1. Notes: Where applicable, this is used to generate a consistent point density between trees of differing sizes

## Outputs

Everything is stored in OUTPUT\_DIR, with the following:

1. OUTPUT\_DIR/PLOT\_DIR/PLOT\_RAW.laz  
   1. A point cloud that contains the original trees at their designated location  
2. OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW  
   1. A directory that contains the .LAZ file for every individually generated tree labelled (TREE\_UID\_GENERATOR.laz)  
3. OUTPUT\_DIR/INDIVIDUAL\_TREES\_RAW.parquet  
   1. A database file that contains one row for every individually generated tree  
   2. Required columns: TREE\_UID, DBH, HT, X, Y, Z, TREE\_CODE  
   3. Optional columns: LAT, LON, ELEV  
4. OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/RAW  
   1. a directory of individual tree skeletons (optional)  
   2. See notes on tree skeleton format  
   3. TBD If the provided tree generator module cannot export tree skeletons, user can create their own using a tree skeleton submodule.  
5. OUTPUT\_DIR/GENERATOR\_LOG.json  
   1. Keeps a record for each tree, with the following key:values  
   2. “TREE\_UID”: tree’s UID  
   3. “TREE\_GENERATOR”: Generator used (e.g. “SPEEDTREE” or “SIMPLESYNTHTREE”)  
   4. “GENERATOR\_CALL”: Call sent to generator  
   5. “STATUS”: Result of the tree (“ERROR” or “SUCCESS”)

Notes: User provides their own tree generator (e.g. SimpleSynthTree, SpeedTree, etc.)

## Pseudocode

1. For each tree in tree list:  
   1. If TREE\_UID not available: generate one  
   2. Find matching tree code in tree dictionary  
   3. Calculate generator parameters using tree list and tree code dictionary  
   4. Call tree generator module with parameters  
   5. Save generated tree cloud to OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW/TREE\_UID.laz  
   6. Save its metadata to OUTPUT\_DIR/INDIVIDUAL\_TREES\_RAW.parquet  
   7. Save tree skeleton (optional) to OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/TREE\_UID.swc  
   8. Append tree generator call (tree UID, output path, parameters used) to OUTPUT\_DIR/GENERATOR\_LOG.json  
2. Create an empty scene with a bounding box that contains the chosen plot shape and size  
3. For each tree in OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW/  
   1. Insert the tree’s point cloud into the scene so that the bottom of the tree is at Z, centered at X, Y  
4. Save the scene as OUTPUT\_DIR/PLOT\_DIR/PLOT\_RAW.laz

## SimpleSynthTree submodule

### Inputs

First column is required attributes, second column is example value.

| TREE\_UID | 001 |
| :---- | :---- |
| FUNC\_GROUP | SW |
| HT\_LO | 30 |
| HT\_HI | 50 |
| BASE\_DIA\_LO | 0.5 |
| BASE\_DIA\_HI | 1 |
| SPLIT\_HT\_LO | 0.15 |
| SPLIT\_HT\_HI | 0.5 |
| SPLIT\_PROB | 0.15 |
| NUM\_BRANCH\_LO | 60 |
| NUM\_BRANCH\_HI | 100 |
| MIN\_CAN\_HT\_LO | 0.2 |
| MIN\_CAN\_HT\_HI | 0.5 |
| MAX\_CAN\_W | 7 |
| MAX\_CAN\_W\_HT\_LO | 0.2 |
| MAX\_CAN\_W\_HT\_HI | 0.8 |
| TOP\_DIST | 2.5 |
| MID\_DIST | 0.5 |
| FP\_RAND\_HT | 0.5 |
| SPR\_LO | 0.1 |
| SPR\_HI | 0.3 |

### Outputs

The modified version of SimpleSynthTree exports:

1. a .las file of the individual tree  
2. a tree skeleton of the individual tree

# Terrain module

## DTM submodule (3 options)

If the user does not call this submodule, then it is run with the flat plane with default settings.

### Inputs

User provides their own DTM (requires a filepath to a DTM matching plot size/shape).  
User requests a randomly generated DTM (requires parameters for terrain generation)  
User declines a DTM (all objects placed on a flat plane)

### Outputs

A point cloud containing ground points for later tree placement

### Pseudocode

1. Create an empty scene with a bounding box that contains the chosen plot shape and size  
2. Load the DTM  
   1. If the user provided a DTM and the plot has geospatial coordinates, crop the DTM to the plot.  
   2. If the user provided a DTM and the plot has local coordinates, center the plot on the DTM and crop the DTM to the plot.  
   3. If the user requests randomly generated DTM, generate it with the provided parameters.  
   4. If the user declined a DTM, generate a DTM that contains the plot’s bounding box. Populate all cells with the plot’s elevation, if available, otherwise use 0\.  
3. Sample the DTM with GROUND\_DENSITY to create ground points.  
4. Adjust ground points with HORIZONTAL\_JITTER  
5. Adjust ground points with VERTICAL\_JITTER   
6. Save the scene as OUTPUT\_DIR/PLOT\_DIR/PLOT\_GROUND.laz

# Plot generator module

## Tree placement submodule

### Inputs

| Variable name | Type | Description | Example |
| :---- | :---- | :---- | :---- |
| IN\_TREE\_DIR | string (filepath) | Required. Input directory with individual tree point clouds. Directory must contain files ending in .las and/or .laz | OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW |
| IN\_TREE\_DATA | string (filepath) | Required. An input tree database stored as a .parquet. | OUTPUT\_DIR/INDIVIDUAL\_TREES\_RAW.parquet |
| DTM\_PATH | string (filepath) | Required. A point cloud with sampled ground points (a ground plane if user does not specify). The point cloud should only contain ground points and end in .las or .laz | OUTPUT\_DIR/PLOT\_DIR/PLOT\_GROUND.laz |
| IN\_TREE\_SKELETON\_DIR | string (filepath) | Optional. Input directory with individual tree skeletons. Directory must contain files ending in .swc | OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/RAW |

### Outputs

| Variable name | Type | Description | Example |
| :---- | :---- | :---- | :---- |
| OUT\_TREE\_DIR | string (filepath) | Required. Output directory where placed trees will be stored. Trees are labelled TREE\_UID\_PLACED.laz | OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED |
| OUT\_TREE\_DATA | string (filepath) | Required. Output tree database stored as a .parquet (required/optional columns TBD). | OUTPUT\_DIR/INDIVIDUAL\_TREES\_PLACED.parquet |
| OUT\_TREE\_SKELETON\_DIR | string (filepath) | Optional. Output directory where placed tree skeletons will be stored. Tree skeletons are labelled TREE\_UID\_PLACED.swc | OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PLACED |
| OUT\_PLOT\_CLOUD | string (filepath) | Required. The plot scene cloud: ground points plus the placed trees. | OUTPUT\_DIR/PLOT\_DIR/PLOT\_PLACED.laz |
| OUTPUT\_DIR/PLACEMENT\_LOG.json | string (filepath) | Optional. A JSON log file describing the placement applied to each tree. | OUTPUT\_DIR/PLACEMENT\_LOG.json |

### Pseudocode

1. For each tree in tree database:  
   1. Intersect the base of the tree (circle best fitting the base of the tree centered on the tree’s x,y) with the DTM and find the lowest elevation value  
   2. Vertically offset all points belonging to the tree by the lowest elevation value (e.g. if tree’s natural z range is \[0,10\] and the lowest elevation value is 500, the tree is offset to \[500, 510\])  
   3. Insert the tree’s individual point cloud into the scene. Randomly rotate it from \[0,360)  
   4. Any tree points lying below the ground (the DTM surface, tested against the continuous DTM as in shrub placement) are trimmed.  
   5. Save the shifted and trimmed version of the tree point cloud to OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED  
   6. Save its metadata to OUTPUT\_DIR/INDIVIDUAL\_TREES\_PLACED.parquet  
   7. If applicable, save the placed version of the tree skeleton to OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PLACED  
      1. If the base of the tree is uneven after the terrain trimming, represent as a truncated cylinder.  
   8. Append tree placement call (rotation applied, z shift, points removed) to OUTPUT\_DIR/PLACEMENT\_LOG.json  
2. Create a copy of OUTPUT\_DIR/PLOT\_DIR/PLOT\_GROUND.laz  
3. For each tree in OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED/  
   1. Insert the tree’s point cloud into the scene so that the bottom of the tree is at Z, centered at X, Y  
4. Save the scene as OUTPUT\_DIR/PLOT\_DIR/PLOT\_PLACED.laz

## Tree trimming submodule (optional)

Tree skeletons are necessary for a tree to be trimmed; a tree without a skeleton passes through untrimmed. We use branch length, HT, and DBH to proxy tree age. Shorter branches are considered younger than longer branches. Shorter trees are considered younger than taller trees. Thinner trees are considered younger than thicker trees. In the event of an intersection, younger growth is trimmed before older growth.

### Inputs

1. A directory of individual tree model point clouds (OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW or OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED from Tree Generator Module)  
2. Tree database (OUTPUT\_DIR/INDIVIDUAL\_TREES\_RAW.parquet or OUTPUT\_DIR/INDIVIDUAL\_TREES\_PLACED.parquet )  
3. Collision parameters (used in pseudocode step 1): contact tolerance (additive clearance in meters, default 0.0) and branch radius fraction (default 0.10, used only as a fallback when the skeleton carries no radii)  
4. A directory of individual tree skeletons (OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/RAW or OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PLACED). Required for a tree to be trimmed; trees without a skeleton pass through untrimmed

### Outputs

1. OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/TRIMMED  
   1. A directory that contains the .LAZ file for every trimmed generated tree labelled (TREE\_UID\_TRIMMED.laz)  
2. OUTPUT\_DIR/INDIVIDUAL\_TREES\_TRIMMED.parquet  
   1. A database file that contains one row for every shifted generated tree  
   2. Required columns:  
   3. Optional columns:  
3. OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/TRIMMED  
   1. a directory of individual tree skeletons (optional)  
   2. See notes on tree skeleton format  
   3. If the provided tree generator module cannot export tree skeletons, user can create their own using a tree skeleton submodule.  
4. OUTPUT\_DIR/INTERSECTIONS\_LOG.json  
5. OUTPUT\_DIR/TRIMMED\_LOG.json  
6. OUTPUT\_DIR/PLOT\_DIR/PLOT\_TRIMMED.laz

### Pseudocode

1. Model every skeleton element as a capsule — the segment between its start and end nodes, plus a radius — and identify intersections between elements of different trees. Element radii are taken from the skeleton when available (SWC carries a per-node radius in meters); the derived values below are fallbacks for skeletons without radii:  
   1. Trunk fallback radius follows a linear taper from the tree's base radius toward zero at tree height: r(z) = max(base\_radius x (1 - z/HT), 0.001).  
   2. Branch fallback radius is derived from branch length: max(branch\_radius\_fraction x branch length, 0.02), with default fraction 0.10. This fraction is the single most influential parameter on how much canopy gets trimmed — lower it for a sparser interpretation of "intersecting".  
   3. An element's radius is the larger of its two endpoint radii.  
   4. Two elements intersect when the segment-to-segment distance between them is less than r\_a + r\_b + contact tolerance. Contact tolerance is an additive clearance parameter (default 0.0).  
   5. Broad phase: before the exact tests, skip tree pairs whose bounding boxes (padded by each tree's maximum element radius) do not overlap.
2. Sort the trees in ascending order of height and DBH  
   1. df \= df.sample(frac=1).sort\_values(\["HT", "DBH"\], ascending=True, kind="stable")  
3. Assign every skeleton element TRIMMED=FALSE. Trim decisions are made on skeleton elements only — points are never flagged directly; they are removed transitively in step 5.  
4. For each tree in the sorted order (a tree without a skeleton is skipped — it passes through untrimmed and all its points are kept)  
   1. Test its live elements against the live elements of every other tree, using the capsule test from step 1. Elements with TRIMMED=TRUE are excluded from all further tests.  
   2. When elements from two different trees intersect, resolve that pair's contacts deepest interpenetration first — depth = (r\_a + r\_b + contact tolerance) - distance, descending — so the most significant overlap is decisive, and skip any contact involving an element already trimmed by an earlier resolution. For each contact, select the losing element by these rules:  
      1. If two branches intersect, the one with the shortest branch length (measured as maximum length of connected segments from an intersecting point back to trunk) loses. In the case of a tie, randomly select a branch to cut.  
      2. If a branch intersects with a trunk, the branch loses.  
      3. If two trunks intersect, the trunk with the shortest skeletal length loses. In the case of a tie, select the trunk associated with the higher Tree ID to cut.  
      4. Trim the losing element and everything distal to it (its entire subtree).  
      5. Log the intersection results (TREE\_UID\_1, TREE\_UID\_2, BRANCH\_UID\_1, BRANCH\_UID\_2, TRIMMED\_TREE)  to INTERSECTIONS\_LOG.json  
5. A new loop after all trees are checked for trimming. For each tree (a tree without a skeleton keeps all its points and writes no trimmed skeleton):  
   1. Assign every point to its nearest skeleton element, respecting the surface class: trunk/stem points are matched against trunk elements only, and branch and foliage points against branch elements only. This reflects how the points were sampled — trimming a stem must not delete canopy or branch points, and trimming a branch must not delete stem points. Points of any other class are left unassigned. Note that a point's fate follows its nearest element, not true containment.  
   2. Remove every point whose assigned element is trimmed (unassigned points are kept) and save the trimmed points to OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/TRIMMED  
   3. Remove the trimmed elements from the tree skeleton and save the trimmed skeleton to OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/TRIMMED  
   4. Save its metadata to OUTPUT\_DIR/INDIVIDUAL\_TREES\_TRIMMED.parquet  
   5. Log the trimming results (TREE\_UID, \# of points removed, BRANCH\_UIDs removed) to OUTPUT\_DIR/TRIMMED\_LOG.json  
6. Create a copy of OUTPUT\_DIR/PLOT\_DIR/PLOT\_GROUND.laz  
7. For each tree in OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/TRIMMED/  
   1. Insert the tree’s point cloud into the scene so that the bottom of the tree is at Z, centered at X, Y  
8. Save the scene as OUTPUT\_DIR/PLOT\_DIR/PLOT\_TRIMMED.laz

## Plot database generator submodule

Status: tabled for future work (owner decision 2026-12-27) — this needs a longer conversation. Treat the inputs, outputs, and pseudocode below as draft.

Inputs:  
The plot database generator takes the most recent results from the prior submodule as input. At minimum, it requires the tree generator submodule to have been run.

1. OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PRIOR (required)  
2. OUTPUT\_DIR/INDIVIDUAL\_TREES\_PRIOR.parquet (required)  
3. OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PRIOR (optional)

Outputs:

1. OUTPUT\_DIR/PLOT\_DIR/PLOT.parquet  
   1. Required rows: plot shape, plot size, plot center  
   2. Optional rows:

Pseudocode:

1. For each tree placed  
   1. Calculate volume by part (requires tree skeletons, optional)  
   2. Calculate total tree volume (if tree skeletons are present, its sum of parts. Otherwise, it’s a voxelized infill).  
   3. Save individual volumes in tree database  
2. Calculate number of trees and save to plot database  
3. Calculate basal area and save to plot database  
4. Sum all individual tree volumes and save to plot database

## Woody debris submodule (optional)

This should actually be a module. The module controls how DWD is placed (fractional cover with random placement vs fuel loads with random placement, etc,). The generator itself is a submodule (simple logs? complex logs? stumps? etc.)  
Inputs:  
Outputs:  
Pseudocode:  
Generate stumps  
Generate logs

# Shrub vegetation module (optional)

The module controls how shrubs are placed (fractional cover with random placement vs known xy) and the generator type. The generator itself is a submodule. Pipeline position: after tree placement (and trimming, if used) and after the terrain module — the cover submodule needs tree positions and the DTM, and the placement submodule merges shrubs into the current plot scene. The grass module runs after this module.

Points generated by this module carry the surface label `shrub` and a SHRUB_ID dimension in the plot cloud. The numeric semantic code for shrubs is TBD (the current provisional set is ground=0, trunk=1, branch=2, foliage=3).

## Shrub cover submodule

This submodule adds shrubs randomly within a plot to achieve a target shrub cover. Shrub cover is measured as the fraction of eligible cells that receive a shrub (at most one shrub per cell). Note that when cells are much larger than the shrubs themselves, cell-fraction cover overestimates true ground cover; the log should therefore also report the actual footprint cover achieved (sum of shrub base areas / plot area). Shrubs are placed at random points within their cell. A user-provided shrub inventory (known xy) bypasses this submodule and feeds the generator directly.

### Inputs

* Target shrub cover - Required, portion of eligible cells containing shrubs. Float, range [0.0, 1.0]
* Shrub cell resolution - Required, the side length of a single cover cell, in meters. Float, range (0, MIN(PLOT_WIDTH, PLOT_LENGTH)/2]
* Tree list - Optional, a table with the position (x, y) and base diameter (DBH) of all trees in the plot. Used to build the tree exclusion mask. If absent, no tree exclusion is applied.
* Tree distance - Required, minimum allowed distance in the xy plane from a shrub's base centroid to the nearest tree trunk circumference (the trunk surface, not the center). Equivalently, the shrub centroid must lie at least tree distance + DBH/2 from each trunk center, using that tree's own DBH. To guarantee shrubs never intersect trunks, set this to at least the maximum shrub radius. Float, range [0, inf)
* Max tries - Required, maximum number of alternative cells tried when a selected cell is fully masked. On exhaustion the shrub is skipped and logged as a failure. Int, range [1, inf)
* Shrub pattern - Optional, choice of [random, uniform, clustered]. Controls how cells are sampled for shrub placement. The semantics of each pattern are TBD.
* Seed - Optional, integer seed for all random draws in this submodule (falls back to the global seed).

### Outputs

* A shrub list (parquet, consistent with the tree databases) with one row per placed shrub: SHRUB_UID (string, zero-padded sequential, same convention as TREE_UID), X, Y, Z (local plot meters; Z is the DTM elevation at the shrub centroid), and optionally MAX_WIDTH (horizontal size constraint passed to the generator, see pseudocode).
* A shrub cover log (JSON): parameters used, total/eligible/selected cell counts, per-shrub cell chosen and number of attempts, skipped shrubs, and the actual footprint cover achieved.

### Pseudocode

1. Divide the plot into cells of the chosen resolution. Discard cells outside the plot footprint (for circular plots, keep only cells whose center lies inside the disc). Rationale: cells in the bounding-square corners of a circular plot would produce shrubs that are entirely clipped at placement while their records persist.
2. If a tree list is provided, build the exclusion mask: around each tree, mask the disc of radius DBH/2 + tree distance centered on the trunk center (tree distance measured from the trunk circumference, using that tree's own DBH).
3. Select cells according to the shrub pattern (semantics TBD) such that the expected number of selected cells equals round(target cover x eligible cell count).
4. For each selected cell: sample a random point uniformly from the cell's unmasked portion. If the cell is fully masked, select a different cell and increment the attempt count; if max tries is exhausted, skip the shrub and log the failure.
5. Optional: compute the distance from the chosen point to the nearest masked region or plot boundary and record it as MAX_WIDTH, so the generator can constrain the shrub's horizontal size to the available space.
6. Set Z to the DTM elevation at (X, Y). The terrain module must have run before this submodule.
7. Assign the next zero-padded SHRUB_UID, append the row to the shrub list, and record the placement (cell chosen, attempts) in the shrub cover log.

## Shrub generator submodule

This is a naive shrub generator that models shrubs as irregular ellipsoids. The surface is sampled directly as a point cloud (no mesh library required): points are drawn on a unit sphere, modulated by radial noise, and scaled anisotropically. A mesh-based generator (e.g. a warped icosphere) is preferred when accurate volumes are needed: the mesh yields solid volume directly and avoids estimating volume from surface point samples.

### Inputs

* A shrub list (the shrub cover output or a user-provided shrub inventory) with SHRUB_UID and position for each shrub, plus any per-shrub size constraints (e.g. MAX_WIDTH from the cover submodule)
* Shrub parameters: min/max length, min/max width, min/max height (meters), surface complexity (radial noise amplitude, see pseudocode), sampling density (points per m2 of surface, consistent with the tree generators' points_per_m2), seed

### Outputs

* Shrub points, held for the placement submodule and appended to the plot scene cloud there. Optionally, a shrub directory containing one .LAZ per generated shrub labelled SHRUB_UID_GENERATOR.laz (mirrors the tree RAW naming; optional, to avoid small-file explosion at high shrub counts).
* A shrub database (parquet) with one row per generated shrub: SHRUB_UID, X, Y, Z, LENGTH, WIDTH, HEIGHT, ROTATION_DEG, VOLUME_PRIMITIVE, VOLUME_NOISED.
* A shrub generator log (JSON) mirroring GENERATOR_LOG.json: per-shrub call parameters and STATUS (SUCCESS/ERROR).

### Pseudocode

1. For each shrub in the list:
   1. Draw length, width, and height uniformly from their ranges, clamped to any per-shrub constraints (e.g. MAX_WIDTH).
   2. Compute the primitive ellipsoid volume V_primitive = (4/3) x pi x (L/2) x (W/2) x (H/2).
   3. Sample surface points: draw uniform directions on the unit sphere, scale each radius by (1 + N(0, sigma)) where sigma derives from surface complexity, clipped to [0.3, 2.0] so noise cannot create degenerate spikes or pinch the surface to zero; scale anisotropically by (L/2, W/2, H/2), then shift so the minimum local z is exactly 0 (equivalently, clip local z at 0 after lifting). This guarantees z_local >= 0 for every point — radial noise on bottom vertices can otherwise push them below the base plane.
   4. Estimate the noised volume V_noised from the noised surface by voxelized infill: voxelize the noised surface at a fixed voxel size, fill the interior (flood-fill from outside), and take volume = interior voxel count x voxel volume. Volume means solid volume, not surface area or a measure sampled from the surface. For mesh-based generators, use the mesh volume directly. Record both volumes in the shrub database.
   5. Resample the points to match the sampling density over the ellipsoid surface area (re-draw samples rather than duplicating existing points).
   6. Apply a random rotation in [0, 360) about the local z axis through the shrub's base centroid. Meaningful only when length differs from width; record ROTATION_DEG.
   7. Save the points (optional per-shrub .LAZ and/or held for placement), update the shrub database, and append the call to the shrub generator log.

## Shrub placement submodule

This submodule merges generated shrubs into the plot scene. Unlike tree placement, shrubs are wide relative to their height, so terrain draping and overlap handling differ from the tree logic. Precedence rule: already-placed objects take precedence over new additions — trees are placed before shrubs, so shrub points yield to any tree point.

### Inputs

* The current plot scene cloud (e.g. OUTPUT_DIR/PLOT_DIR/PLOT_PLACED.laz or PLOT_TRIMMED.laz)
* The generated shrub points and the shrub database (generator outputs; per-shrub .LAZ files if written)
* The DTM (or ground cloud) used by the terrain module
* The tree database (positions and DBH), if tree exclusion was not already applied at the cover stage

### Outputs

* The updated plot scene cloud: input scene plus surviving shrub points, each carrying the surface label `shrub` and its SHRUB_ID.
* The updated shrub database (placed positions, post-placement volumes, points removed).
* A shrub placement log (JSON): per-shrub draping, points removed and why, final volumes.
* Optionally, per-shrub placed .LAZ files labelled SHRUB_UID_PLACED.laz.

### Pseudocode

1. Sort the shrub list by V_noised descending, so larger shrubs claim contested space first (deterministic given the seed).
2. For each shrub:
   1. Clip points to the plot footprint: remove points outside the plot boundary (outside the disc for circular plots). Shrub extents can cross the boundary even when the cover submodule constrained cell centers, and points beyond the DTM's extent cannot be draped.
   2. Drape every remaining point onto the DTM individually: z = z_local + DTM(x, y). Do NOT apply a single vertical offset from the base elevation as in tree placement: a single offset buries the flanks of wide shrubs on sloped terrain.
   3. Remove points below the ground surface, tested against the continuous DTM rather than the sampled, jittered ground point cloud: remove points with z < DTM(x, y) - tolerance, using a small tolerance for interpolation and quantization error. Under the generator contract (z_local >= 0) this step should never fire; it is a safety net for user-provided generators that violate the contract.
   4. Remove points that intersect any tree point: trees were placed first and take precedence, so any shrub point intersecting any point of a placed tree (trunk, branch, or foliage) is removed. For point samples, 'intersect' means within a small proximity tolerance of a tree point (requires a spatial index at plot scale). The cover-stage tree distance mask remains the placement strategy; this step is the hard removal rule.
   5. Shrub-shrub overlap: remove points of the current shrub that fall inside the base ellipse of an already-placed shrub (the current shrub is smaller or equal by the sort order, so it yields).
   6. Recompute the shrub volume post-placement by voxelized infill at the shrub voxel size (interior-filled, from the surviving points); record points removed.
   7. Zero-point guard: if a shrub retains no points, drop it from the shrub database with a warning to stderr. No shrub ever has a record without points.
   8. Append the surviving points to the scene cloud with surface label `shrub` and the shrub's SHRUB_ID; update the shrub database and the placement log.

# Grass module (optional)

Currently just a grass generator submodule, but the module level is left open in case users want to change how they implement grass. Pipeline position: last — it needs the placed trees, the placed shrubs (if any), and the DTM. Grass carries no per-plant identity: points carry the surface label `grass` only (numeric semantic code TBD, as with shrubs). Precedence rule: grass is placed last, so grass points yield to any already-placed point (tree or shrub).

## Grass generator submodule

This generator populates grass throughout the plot by thinning a candidate point set with a spatially varying acceptance probability driven by a vigor field.

### Inputs

* Grass density - Required, target cover fraction scaling the acceptance probability. Float, range [0.0, 1.0]
* Grass height range - Required, [min, max] blade height in meters
* Vigor patch scale - Required, correlation length of the vigor field in meters (larger values give coarser patches)
* Canopy attenuation - Required, multiplicative penalty applied per overlapping tree/shrub footprint. Float, range (0, 1]
* Candidate density - Required, candidate points scattered per m2 before thinning. Float, range (0, inf)
* Grass voxel size - Required, voxel edge length in meters used to estimate grass volume
* Scene point cloud - Required, the current plot cloud; tree canopy footprints are derived from it (canopy radius per tree from its points) and shrub footprints from the shrub database
* Tree database - Required, tree positions and DBH (used with the scene cloud for footprints)
* DTM - Required, ground elevation for draping (the terrain module must have run)
* Seed - Optional, integer seed (falls back to the global seed)

### Outputs

* New plot cloud: input scene plus accepted grass points carrying the surface label `grass`
* Grass log (JSON): parameters used, candidate count, accepted count, attenuation statistics, command used
* Updated plot database with grass info: grass volume estimated as occupied voxels x voxel volume at the grass voxel size (deferred — the plot database module is tabled).

### Pseudocode

1. Build the vigor field D(x, y) in [0, 1] over the plot bounding box using diamond-square noise with correlation length = vigor patch scale; normalize to [0, 1]. This requires a noise generator — the same one used for the random-DTM option of the terrain module. If the terrain module only supports planes, this submodule supplies its own diamond-square implementation.
2. Scatter N = round(candidate density x plot area) candidate (x, y) points uniformly over the plot bounding box (clip to the plot footprint for circular plots).
3. Sample D at each candidate.
4. Count overlapping footprints n for each candidate: the number of tree canopy footprints plus shrub footprints containing the point.
5. Acceptance probability p = clip(density x D x attenuation^n, 0, 1); keep each candidate independently with probability p. (This is Bernoulli thinning with a spatially varying rate — "Poisson thinning" in the loose sense; a true Poisson process would additionally enforce minimum spacing between points.)
6. For each accepted point: height h = min + (max - min) x D; z = DTM(x, y) + h x u^2 with u ~ Uniform(0, 1). The u^2 term biases points toward the blade base.
7. Remove accepted points that intersect any already-placed point (tree or shrub): grass is placed last, so already-placed objects take precedence over new additions. For point samples, 'intersect' means within a small proximity tolerance (requires a spatial index at plot scale).
8. Append the surviving points to the plot cloud with surface label `grass`; write the grass log; compute grass volume as occupied voxels x voxel volume and update the plot database (tabled with the plot database module).

# A note on generator agnosticism

## Inputs

The reliable inputs from a forest inventory are DBH (float), tree height (float), and some kind of tree code (string) (e.g. functional group, species, etc.).  
A tree generator requires some arbitrary amount of parameters to generate a tree.   
We bridge this gap with the tree dictionary, which must be created and verified by the user. A tool will be made available at a later date to allow users to generate trees and manually adjust the values for the dictionary.  
The dictionary is generator specific and contains one entry for each tree code, as well as a default value.  
Let’s say we have a generator that uses A, B, and C to parameterize a tree. We have two trees, one of type X with a DBH of 0.25 m and a HT of 7 m, and one of type Y with a DBH of 0.3 m and a HT of 5 m. An example dictionary for X and Y would look something like this:

| Code | X | Y |
| :---- | :---- | :---- |
| A | DBH^1.05 | DBH^1.01 |
| B | DBH\*HT\*0.7 | DBH\*HT\*0.9 |
| C | HT/3 | HT/3 |

## Outputs

All generators must export, at minimum, a surface that can be sampled for points. If available, points will also have attribution reflecting the surface (e.g. foliage if sampling a leaf/needle, branch, trunk, etc.). If a skeleton is available, it will be consulted to populate additional point attributes such as branch order.

# Notes on tree skeleton format

We are preliminarily using SWC to describe the tree skeleton: [http\://www\.neuronland.org/NLMorphologyConverter/MorphologyFormats/SWC/Spec.html](http://www.neuronland.org/NLMorphologyConverter/MorphologyFormats/SWC/Spec.html)  
Diversions from spec: coordinates and radius are listed in meters, not micrometers.  
Structure types list the branch order (trunk, first order branch, second order branch, etc.)

# Notes on tree database

The tree database is used throughout the pipeline to link tabular and structural data.   
Maybe it’s worth nesting these values? e.g.  
Tree position

* Inventory  
  * {x,y,z}  
  * CRS  
* Generator  
  * {x,y,z}  
  * CRS  
* Placement   
  * {x,y,z}  
  * CRS  
* 

| Attribute | Module(s) generated | Module(s) required | Data type | Description | Lower range | Upper range |
| :---- | :---- | :---- | :---- | :---- | :---- | :---- |
| TREE\_UID | Tree generator module | All others | string | A unique identifier for each tree in the plot | N/A | N/A |
| INVENTORY\_DBH | Tree generator module | None | float | The diameter of the tree at breast height (1.37 m above ground), in meters, as recorded by the inventory | Must be greater than 0 (hard limit). User can specify a minimum size limit | Must be less than plot width and/or plot length. User can specify a maximum size limit. |
| INVENTORY\_HT | Tree generator module | None | float | The height of the tree, in meters, as recorded by the inventory | Must be greater than 0\. User can specify a minimum height limit. | Must be less than 120 m. User can specify a maximum size limit. |
| TREE\_X | Tree generator module | Tree placement, Tree trimming | float | The local x coordinate of centroid of tree, in meters, measured from lower left of plot |  |  |
| TREE\_Y | Tree generator module | Tree placement, Tree trimming | float | The local y coordinate of centroid of tree, in meters, measured from lower left of plot |  |  |
| TREE\_Z | Tree generator module | Tree placement, Tree trimming | float | The local z coordinate of the base of tree, in meters | MIN(DTM) | MAX(DTM) |
| TREE\_LON | Tree generator module | Tree placement, Tree trimming | Float | Optional. The projected longitude of the tree in EPSG:4326  | \-180 | 180 |
| TREE\_LAT | Tree generator module | Tree placement, Tree trimming | Float | Optional. The projected latitude of the tree in EPSG:4326  | \-90 | 90 |
| TREE\_ELEV | Tree generator module | Tree placement, Tree trimming | Float | Optional. The projected elevation of the tree in EPSG:5773. Range estimated with AI | \-500 | 5,000 |
| GEN |  |  |  |  |  |  |

