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

User provides their own DTM (requires a filepath to a DTM matching plot size/shape).  
User requests a randomly generated DTM (requires parameters for terrain generation)  
User declines a DTM (all objects placed on a flat plane)

### Outputs

A point cloud containing ground points for later tree placement

### Psuedocode

1. Create an empty scene with a bounding box that contains the chosen plot shape and size  
2. Load the DTM  
   1. If the user provided a DTM and the plot has geospatial coordinates, crop the DTM to the plot.  
   2. If the user provided a DTM and the plot has local coordinates, center the plot on the DTM and crop the DTM to the plot.  
   3. If the user requests randomly generated DTM, generate it with the provided parameters.  
   4. If the user declined a DTM, generate a DTM that contains the plot’s bounding box. Populate all cells with the plot’s elevation, if available, otherwise use 0\.  
3. Sample the DTM with GROUND\_DENSITY to create ground points.  
4. Adjust ground points with HORIZONTAL\_JITTER  
5. Adjust ground points with VERTICAL\_JITTER   
6. Save the scene as OUTPUT\_DIR/PLOT/PLOT\_GROUND.laz

# Plot generator module

## Tree placement submodule

### Inputs

| Variable name | Type | Description | Example |
| :---- | :---- | :---- | :---- |
| IN\_TREE\_DIR | string (filepath) | Required. Input directory with individual tree point clouds. Directory must contain files ending in .las and/or .laz | OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/RAW |
| IN\_TREE\_DATA | string (filepath) | Required. An input tree database stored as a .parquet. | OUTPUT\_DIR/INDIVIDUAL\_TREES\_RAW.parquet |
| DTM\_PATH | string (filepath) | Required. A point cloud with sampled ground points (a ground plane if user does not specify). The point cloud should only contain ground points and end in .las or .laz | OUTPUT\_DIR/PLOT/PLOT\_GROUND.laz |
| IN\_TREE\_SKELETON\_DIR | string (filepath) | Optional. Input directory with individual tree skeletons. Directory must contain files ending in .swc | OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/RAW |

### Outputs

| Variable name | Type | Description | Example |
| :---- | :---- | :---- | :---- |
| OUT\_TREE\_DIR | string (filepath) | Required. Output directory where placed trees will be stored. Trees are labelled TREE\_UID\_PLACED.laz | OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED |
| OUT\_TREE\_DATA | string (filepath) | Required. Output tree database stored as a .parquet. | OUTPUT\_DIR/INDIVIDUAL\_TREES\_PLACED.parquet |
| OUT\_TREE\_SKELETON\_DIR | string (filepath) | Optional. Output directory where placed tree skeletons will be stored. Tree skeletons are labelled TREE\_UID\_PLACED.swc | OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PLACED |
| OUTPUT\_DIR/PLACEMENT\_LOG.json | string (filepath) | Optional. A JSON log file describing the placement applied to each tree. | OUTPUT\_DIR/PLACEMENT\_LOG.json |

2. OUTPUT\_DIR/INDIVIDUAL\_TREES\_DIR/PLACED  
   1. A directory that contains the .LAZ file for every shifted generated tree labelled (TREE\_UID\_PLACED.laz)  
3. OUTPUT\_DIR/INDIVIDUAL\_TREES\_PLACED.parquet  
   1. A database file that contains one row for every shifted generated tree  
   2. Required columns:  
   3. Optional columns:  
4. OUTPUT\_DIR/INDIVIDUAL\_TREE\_SKELETONS\_DIR/PLACED  
   1. a directory of individual tree skeletons (optional)  
   2. See notes on tree skeleton format  
   3. TBD If the provided tree generator module cannot export tree skeletons, user can create their own using a tree skeleton submodule.  
5. OUTPUT\_DIR/PLACEMENT\_LOG.json  
6. OUTPUT\_DIR/PLOT/PLOT\_PLACED.laz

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
   3. If the provided tree generator module cannot export tree skeletons, user can create their own using a tree skeleton submodule.  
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

## Woody debris submodule (optional)

This should actually be a module. The module controls how DWD is placed (fractional cover with random placement vs fuel loads with random placement, etc,). The generator itself is a submodule (simple logs? complex logs? stumps? etc.)  
Inputs:  
Outputs:  
Pseudocode:  
Generate stumps  
Generate logs

# Shrub vegetation module (optional)

The module controls how shrubs are placed (fractional cover with random placement vs known xy) and the generator type. The generator itself is a submodule.

## Shrub cover submodule

This submodule is used to add shrubs randomly within a plot to achieve a certain level of shrub cover. Shrub cover is measured as a fraction of cells containing shrubs. Shrubs are placed randomly within a cell.

### Inputs

* Target shrub cover \- Required, portion of cells containing shrubs. Float, range \[0.0,1.0\]  
* Shrub cell resolution \- Required, the resolution of a single cell for shrub cover. Float, range (0, MIN(PLOT\_WIDTH,PLOT\_LENGTH)/2\].  
* Tree list \- Optional, a list containing the position and base diameter of all trees in the plots. A shrub will not be placed if it is within  
* Tree distance \- Required, the centroid of the base of the shrub must be at least this far away from the nearest tree (distance to tree base).  
* Max tries \- Required, number of attempts to place a given shrub. Int, ranges from \[1, inf)  
* Shrub pattern \- Optional, choice of \[random, uniform, or clustered\]. Controls how cells are sampled for shrub placement

### Outputs

* A shrub list containing a shrub\_UID, x, y, and z of the shrub within the plot.  
* A shrub log containing the results of each shrub placement (cell chosen, number of attempts, etc.)

### Pseudocode

* Divide the plot into cells of chosen resolution  
* Randomly select a cell according to shrub pattern  
* If a tree list is provided, create a mask around each tree base with an additional mask of tree distance.  
* Select a random point from the non-masked portion.  
* Optional: calculate the min/max horizontal size of the shrub to constrain generation  
* Record the UID and x, y, and z of the shrub.   
* A shrub log 

## Shrub generator submodule

This is a naive shrub generator that models shrubs as irregular ellipsoids.

### Inputs

* A shrub list (i.e. a shrub cover output or a user provided shrub inventory) with the UID and position for each shrub  
* Shrub parameters: min/max length, min/max width, min/max height, surface complexity, sampling density

### Outputs

* A shrub directory containing a .LAZ of each generated shrub  
* A shrub database containing the UID, 

### Pseudocode

* For each shrub in the list:  
  * Randomly sample the length, width, and height of the shrub   
  * Generate an ellipsoid with the dimensions  
  * Calculate the volume of the ellipsoid  
  * Apply noise to the ellipsoid corresponding to surface complexity  
  * Calculate the volume of the noised ellipsoid   
  * Sample the ellipsoid corresponding to sampling density  
  * Apply a random rotation between \[0, 360\) to the shrub  
  * Save the ellipsoid points to shub directory  
  * Update the shrub database with shrub UID, x, y, z, length, width, height, rotation angle, and calculated volumes

### Shrub placement submodule

This is similar to the tree placement logic, it accounts for the fact that shrubs are placed into a scene with an unknown complexity

### Inputs

* Scene to be populated (e.g. plot level tree point cloud)  
* Shrub directory   
* Shrub database

### Outputs

* New scene with shrubs populated  
* Shrub database  
* Shrub placement log

### Pseudocode

* Sort shrub list by volume (noised volume)  
* For each shrub  
  * Place the shrub in the scene  
  * Intersect the base of the shrub (circle best fitting the base of the shrub centered on the tree’s x,y) with the DTM and find the lowest elevation value  
  * Vertically offset all points belonging to the shrub by the lowest elevation value (e.g. if shrub’s natural z range is \[0,10\] and the lowest elevation value is 500, the tree is offset to \[500, 510\]  
  * Check the shrub for intersections with trees, ground, or other placed shrubs.  
  * Remove any shrub points that intersect with the above  
  * Recalculate the volume of the shrub (voxel filling estimate)  
  * Write the updated shrub database (location, new volume)  
  * Update the shrub log

# Grass module (optional)

Currently just a grass generator submodule, but the module level is left open in case users want to change how they implement grass.

## Grass generator submodule

This is a grass generator. Grass is populated throughout a plot by Poisson thinning of a vigor field.

### Inputs

* Grass density  
* Grass height range  
* Grass relationship to canopy (vigor field)  
* A scene point cloud  
* Grass voxel size (for estimating volume)  
* Tree database

### Outputs

* New point cloud with grass  
* Grass log (command used)  
* Updated plot database with grass info (volume)

### Pseudocode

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

