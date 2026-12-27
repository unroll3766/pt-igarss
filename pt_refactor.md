Plausibilitree is a series of modules and submodules to create visually and ecologically plausible forest stands in 3D. Modules and submodules are laid out in the order in which they occur (nested by header). Optional modules are flagged as such in the header.

# Version 0.1 scope

1. Tree generator module, Terrain module (plane, DTM provided), plot generator, tree trimming,  
2. What done looks like: A new repo that does a vertical slice: generate \>= 2 trees (point cloud and skeleton), place them on a plane, and create an output.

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
   3. “TREE\_GENERATOR”: Generator used (e.g. “SPEEDTREE” or “SIMPLESYNTHTREE”  
   4. “GENERATOR\_CALL: Call sent to generator  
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
   7. Save tree skeleton (optional) to OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/TREE\_UID.json  
   8. Append tree generator call (tree UID, output path, parameters used) to OUTPUT\_DIR/GENERATOR\_LOG.json  
2. Create an empty scene with a bounding box that contains the chosen plot shape and size  
3. For each tree in OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW/  
   1. Insert the tree’s point cloud into the ground scene so that the bottom of the tree is at Z, centered at X, Y  
4. Save the scene as OUTPUT\_DIR/PLOT/PLOT\_RAW.laz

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
| MAX\_CAN\_W\_HT\_HT | 0.8 |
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

User provides their own DTM (requires a filepath to a DTM matching plot size/shape)  
User requests a randomly generated DTM (requires parameters for terrain generation)  
User declines a DTM (all objects placed on a flat plane)

### Outputs

A point cloud containing ground points for later tree placement

### Psuedocode

1. Create an empty scene with a bounding box that contains the chosen plot shape and size  
2. Sample the DTM (or plane) with GROUND\_DENSITY to create ground points.  
3. Adjust ground points with HORIZONTAL\_JITTER  
4. Adjust ground points with VERTICAL\_JITTER   
5. Save the scene as OUTPUT\_DIR/PLOT/PLOT\_GROUND.laz

# Plot generator module

## Tree placement submodule

### Inputs

1. A directory of individual tree model point clouds (OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW from Tree Generator Module)  
2. Any applicable DTM (see DTM submodule)  
3. Tree database (OUTPUT\_DIR/INDIVIDUAL\_TREES\_RAW.parquet)

### Outputs

1. OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED  
   1. A directory that contains the .LAZ file for every shifted generated tree labelled (TREE\_UID\_PLACED.laz)  
2. OUTPUT\_DIR/INDIVIDUAL\_TREES\_PLACED.parquet  
   1. A database file that contains one row for every shifted generated tree  
   2. Required columns:  
   3. Optional columns:  
3. OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PLACED  
   1. a directory of individual tree skeletons (optional)  
   2. See notes on tree skeleton format  
   3. TBD If the provided tree generator module cannot export tree skeletons, user can create their own using a tree skeleton submodule.  
4. OUTPUT\_DIR/PLACEMENT\_LOG.json  
5. OUTPUT\_DIR/PLOT/PLOT\_PLACED.laz

### Pseudocode

1. For each tree in tree database:  
   1. Intersect the base of the tree (circle best fitting the base of the tree centered on the tree’s x,y) with the DTM and find the lowest elevation value  
   2. Vertically offset all points belonging to the tree by the lowest elevation value (e.g. if tree’s natural z range is \[0,10\] and the lowest elevation value is 500, the tree is offset to \[500, 510\]  
   3. Insert the tree’s individual point cloud into the scene. Randomly rotate it from \[0,360)  
   4. Any tree points lying below the ground are trimmed.  
   5. Save the shifted and trimmed version of the tree point cloud to OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED  
   6. Save its metadata to OUTPUT\_DIR/INDIVIDUAL\_TREES\_PLACED.parquet  
   7. If applicable, save the placed version of the tree skeleton to OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PLACED  
      1. If the base of the tree is uneven after the terrain trimming, represent as an truncated cylinder.  
   8. Append tree placement call (rotation applied, z shift, points removed) to OUTPUT\_DIR/PLACEMENT\_LOG.json  
2. Create a copy of OUTPUT\_DIR/PLOT/PLOT\_GROUND.laz  
3. For each tree in OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED/  
   1. Insert the tree’s point cloud into the ground scene so that the bottom of the tree is at Z, centered at X, Y  
4. Save the scene as OUTPUT\_DIR/PLOT/PLOT\_PLACED.laz

## Tree trimming submodule (optional)

Tree skeletons are necessary in order to run this step. We use branch length, HT, and DBH to proxy tree age. Shorter branches are considered younger than longer branches. Shorter trees are considered younger than taller trees. Thinner trees are considered younger than thicker trees. In the event of an intersection, younger growth is trimmed before older growth.

### Inputs

1. A directory of individual tree model point clouds (OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW or OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED from Tree Generator Module)  
2. Tree database (OUTPUT\_DIR/INDIVIDUAL\_TREES\_RAW.parquet or OUTPUT\_DIR/INDIVIDUAL\_TREES\_PLACED.parquet )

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
   3. TBD If the provided tree generator module cannot export tree skeletons, user can create their own using a tree skeleton submodule.  
4. OUTPUT\_DIR/INTERSECTIONS\_LOG.json  
5. OUTPUT\_DIR/TRIMMED\_LOG.json  
6. OUTPUT\_DIR/PLOT/PLOT\_TRIMMED.laz

### Pseudocode

1. Use the tree skeletons to identify intersections with other trees.   
2. Sort the trees in ascending order of height and DBH  
   1. df \= df.sample(frac=1).sort\_values(\["HT", "DBH"\], ascending=True, kind="stable")  
3. Assign every point and skeleton part TRIMMED=FALSE  
4. For each tree  
   1. Check if any part of the tree intersects with other trees. Parts with TRIMMED=TRUE are excluded from intersection.  
   2. When parts from two different trees intersect, points from one of the trees are flagged TRIMMED=TRUE. Rules for trim selection  
      1. When points are flagged for trimming, find the nearest joint before the collision. Any points connected to that joint are trimmed.  
      2. If two branches intersect, the one with the shortest branch length (measured as maximum length of connected segments from an intersecting point back to trunk) is trimmed. In the case of a tie, randomly select a branch to cut.  
      3. If a branch intersects with a trunk, the branch is trimmed.  
      4. If two trunks intersect, the trunk with the shortest skeletal length is trimmed. In the case of a tie, select the trunk associated with the higher Tree ID to cut.  
      5. Log the intersection results (TREE\_UID\_1, TREE\_UID\_2, BRANCH\_UID\_1, BRANCH\_UID\_2, TRIMMED\_TREE)  to INTERSECTIONS\_LOG.json  
5. A new loop after all trees are checked for trimming. For each tree:  
   1. Remove parts of tree skeleton associated with trimmed points and save the trimmed skeleton to OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/TRIMMED  
   2. Remove trimmed points from the point cloud and save the trimmed points to OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/TRIMMED  
   3. Save its metadata to OUTPUT\_DIR/INDIVIDUAL\_TREES\_TRIMMED.parquet  
   4. Log the trimming results (TREE\_UID, \# of points removed, BRANCH\_UIDs removed) to OUTPUT\_DIR/TRIMMED\_LOG.json  
6. Create a copy of OUTPUT\_DIR/PLOT/PLOT\_GROUND.laz  
7. For each tree in OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/TRIMMED/  
   1. Insert the tree’s point cloud into the ground scene so that the bottom of the tree is at Z, centered at X, Y  
8. Save the scene as OUTPUT\_DIR/PLOT/PLOT\_TRIMMED.laz

## Plot database generator submodule

Inputs:  
The plot database generator takes the most recent results from the prior submodule as input. At minimum, it requires the tree generator submodule to have been run.

1. OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PRIOR (required)  
2. OUTPUT\_DIR/INDIVIDUAL\_TREES\_PRIOR.parquet (required)  
3. OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PRIOR (optional)

Outputs:

1. OUTPUT\_DIR/PLOT/PLOT.parquet  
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

## FIA inventory \-\> tree list table

The FIA helper leverages widely available data (FIA) to rapidly create plausible tree lists. Trees do not come with individual coordinates assigned, and variable plot size means trees are not recorded exhaustively over the plot. This helper works at the scale of one unit of analysis (i.e. a plot, or a plot+subplot combination)

various FIA tables for a state

### Inputs

#### User parameters

Plot shape (STRING): rectangular or circular  
Plot dimensions (FLOAT): \[length, width\] if rectangular, radius if circular  
MIN\_SIZE (FLOAT): minimum size (DBH) for a tree to be included.  
TPA\_MODIFIER (FLOAT): modifier is multiplied by FIA recorded TPA). 0 means that only documented trees are generated, values between 0 and 1 (exclusive) are a global reduction to FIA TPA, greater than 1 means more trees will be generated than the given TPA.  
MIN\_DIST (FLOAT): user selects minimum distance between trees (negative numbers means trees can overlap, 0 means trees can’t touch, and positive numbers mean trees must have some buffer from each other)   
NUM\_TRIES (INT): FIA helper will attempt to place a tree up to maximum number of tries  
EDGE\_EFFECTS (FLOAT): which ranges from 0.0 to 1.0. The proportion of a tree trunk’s area contained outside the plot must be less than or equal to edge effects. For instance, at edge effect 1.0, up to 100% of the tree trunk may fall outside the plot, while at edge effect 0.0, no part of the tree trunk may fall outside the plot. Note: while FIA helper will never place a tree 100% outside the plot, giving users the full 0 to 1 range allows them to ignore the geometry of edge effects.

### Outputs:

a .csv of all successfully placed trees with the following format:  
	

| Attribute | Data type | Data description | Range | Notes |
| :---- | :---- | :---- | :---- | :---- |
| TREE\_UID | string | A unique ID for each tree in the list |  | ex: 0001, 0002 |
| X | float | local x coordinate of centroid of tree, in meters, measured from lower left of plot | \[0, PLOT\_LENGTH\] (Rectangular plot) or \[0, 2\*PLOT\_RADIUS\] (circular plot) |  |
| Y | float | local y coordinate of centroid of tree, in meters, measured from lower left of plot | \[0, PLOT\_WIDTH\] (Rectangular plot) or \[0, 2\*PLOT\_RADIUS\] (circular plot) |  |
| Z | float | local z coordinate of centroid of tree, in meters, measured from base of tree | \[0, inf) | typically will be 0 for all trees |
| DBH | float | diameter of the tree trunk at breast height (DBH\_HT), in meters | (MIN\_SIZE, PLOT\_WIDTH\] (Rectangular plot) or (0, 2\*PLOT\_RADIUS\] (circular plot) |  |
| HT | float | height of the tree above ground, measured in meters | (0, 120\) | Tallest tree in the world is \~116 m tall |
| TREE\_CODE | string | a valid code that describes the tree’s vegetation type (species code, functional group code, etc.) |  | See FIA codes for examples |

Optional attributes

| Attribute | Data type | Data description | Range | Notes |
| :---- | :---- | :---- | :---- | :---- |
| LON | float | longitude of the tree’s centroid, measured in decimal degrees, in EPSG:4326 | \[-180.0,180.0\] |  |
| LAT | float | latitude of the tree’s centroid, measured in decimal degrees, in EPSG:4326 | \[-90.0,90.0\] |  |
| ELEV | float | elevation of the base of the tree’s centroid, measured in meters, in EPSG:5773  | \[-500, 5000\] | Range estimated with AI |

a JSON that contains the parameters used in FIA helper, the number of trees successfully placed, the number of trees that could not be placed, and the proportion.

### Pseudocode

* User can select to generate lists using plots or subplots  
* FIA helper extracts the geographic coordinate from plot center  
* Remove any trees with DECAYCD \>= 1 (snags out of scope)  
* Remove any trees with missing data in the following columns  
  * DIA, HT, TPA\_UNADJ, CCLCD, selected functional group column (SPCD, SPGRPCD, etc.)  
* Convert the DIA column to meters  
* Convert the HT column to meters  
* Convert the TPA\_UNADJT column to square meters, multiply it by the user provided modifier, and round it up to the nearest integer.  
* FIA helper uses the expansion factor (and the user provided modifier) to populate the number of trees expected for the user supplied plot dimensions.  
* For each tree, check TPA\_UNADJT  
  * If N \> 1, duplicate that row N times  
  * If N \= 1, do nothing  
  * If N \= 0, remove the tree from the dataframe  
* FIA helper randomly places the trees within the user supplied plot dimensions.  
  * Sort the trees to be placed in descending order of height, with DBH as a tie breaker. If two trees have the same height and DBH, randomly select one to be first.  
  * Randomly select an x,y position contained within the user supplied plot dimensions. That will be the coordinates (centroid) of the first tree.  
  * Calculate the trunk area of the placed tree by creating a circle with diameter (DBH+minimum distance between trees) placed on the centroid  
  * Check if the trunk area overlaps with any previously placed trees. If so, do not place the tree and increment the current number of tries. If the current number of tries is less than max number of tries, select a new random position and try again. Otherwise, do not place the tree.  
  * Check if the proportion of the trunk area outside the plot is less than or equal to edge effects. If so, do not place the tree and increment the current number of tries. If the current number of tries is less than max number of tries, select a new random position and try again. Otherwise, do not place the tree.  
  * If the tree is successfully placed, remove it from the list, generate a unique ascending order tree UID and append its position and FIA information to the output tree list.  
  * Repeat until the tree placement list is empty.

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
