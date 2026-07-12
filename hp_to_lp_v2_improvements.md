# HP→LP Bake v2 — What Changed and Why

Source material for the follow-up video on the AI-mesh optimization pipeline
(`hp_to_lp_bake.py` → `hp_to_lp_bake_v2.py`). Covers the community feedback that
drove each change, what was actually implemented, the measured results, and the
honest caveats.

---

## Quick recap: what v1 did

The original script took an AI-generated high-poly mesh (Tripo, ~2 million
triangles of overlapping shells and interior junk) and produced one game-ready
low-poly object:

1. **Voxel remesh** the source to fuse all the thin, interpenetrating shells
   into a single clean surface (plain decimation shreds AI meshes).
2. **Drop debris** — loose shells under 500 faces.
3. **Decimate** to the triangle budget (39k).
4. **Smooth shade + Smart UV Project** (seam-based unwrap fails on remeshed
   organic surfaces).
5. **Bake** 8K base color + 8K tangent normal from the original mesh,
   selected-to-active, with a tight-ray pass plus a long-ray fallback pass
   composited into any missed texels.

Output: a `<name>_LP` object with one material and two packed 8K PNGs. It
worked, but each exported building was **~100–127 MB** on disk, there was no
LOD support, and the topology straight out of decimation was rough.

---

## The feedback

The first video got a lot of kind words, and a few pointed, useful critiques:

- *"Please use remesher after you 'finish' the assets so that
  polycount and geometry doesn't want to kill everything! Incredible tool
  tho!"* — i.e., the raw polycount and topology quality still needed work
  after the AI cleanup pass.
- *"…I feel like all the time back and forward with
  Claude could've just been spent retopologising the high poly meshes and just
  baking the materials with Cycles."* — a fair challenge: if the pipeline
  doesn't produce proper retopo-quality output, why not just do it by hand?
- From my own replies in the comments, the acknowledged gaps were **LODs** and
  **texture fixes/size** — the honest answer to "is this cheaper than the
  asset store?" included "it does take extra work to clean them up in Blender,
  add LODs, fix issues with textures."
- The broader themes raised around videos like this — **trim sheets / texture
  atlasing**, **texture compression**, **deeper mesh cleanup** — rounded out
  the list.

That distilled into six concrete improvements, all now in
`hp_to_lp_bake_v2.py` and all automatic (or one config flag away).

---

## The six improvements

### 1. Automatic LOD chain (Unity-ready)

**What it does:** Instead of one `_LP` object, the script now produces a full
LOD chain — `<name>_LOD0` through `_LOD3` at 39k / 15k / 5k / 1.5k triangles
(configurable via `LOD_TARGETS`) — parented under a `<name>` root empty.

**How it works:** Each LOD is a collapse-decimated copy of LOD0. Collapse
decimation *preserves UVs*, which is the key trick: every LOD level samples the
**same baked texture set**. No re-bake, no extra materials, no extra memory
cost for the lower LODs beyond their vertex data.

**Why the hierarchy matters:** Unity's model importer recognizes the
`_LOD0.._LODn` name suffixes under a common root and **automatically builds a
LODGroup component** on import. Drop the GLB into the project and the prefab
is already distance-switching — zero manual setup per building.

**Ramifications:**
- A village full of buildings no longer renders 39k triangles per house at
  every distance. Far buildings drop to 1.5k tris — a ~96% triangle reduction
  where it doesn't visually matter.
- LOD3 at 1,500 tris is still clearly readable as the building because it
  wears the full-resolution texture.
- Unity's default LODGroup shows 3 levels, but it happily accepts more — one
  slot per suffix found. (You can also add levels manually: right-click the
  LOD bar → Insert Before.)

### 2. Hidden-surface removal

**What it does:** Before spending the triangle budget, the script deletes
geometry that no ray from outside the object can ever see — sealed interior
surfaces, undersides, internal walls.

**How it works:** At a 120k-triangle prepass density, every face fires 32
"escape rays" (Fibonacci-sphere directions, filtered to the hemisphere around
the face normal) against a BVH of the mesh. If not a single ray escapes, the
face is invisible from outside. The visible set is then dilated two rings
outward as a safety margin, and the whole cull aborts if it wants to remove
more than 60% of the mesh (a sign something went wrong).

**Ramifications:**
- Triangle budget goes to surfaces the player can actually see.
- **Honest finding:** on Tripo meshes specifically, this removes almost
  nothing (~0% on the test house). Tripo models are *solid* inside, so the
  voxel remesh already emits almost pure exterior surface. It's kept on as a
  safety net — on AI meshes with hollow interiors or nested shells (other
  generators, kitbashed inputs) it can be a substantial win.

### 3. Post-decimation cleanup pass

**What it does:** Directly addresses the "geometry wants to kill everything"
critique. After decimation, the mesh gets a weld (merge-by-distance), a
degenerate-face dissolve, a 1° limited dissolve to collapse coplanar slivers,
and a re-triangulation of any n-gons that produced.

**Ramifications:**
- Removes the long, needle-thin triangles decimation loves to leave behind —
  the ones that cause shading artifacts, z-fighting sparkle at distance, and
  poor vertex-cache performance.
- Costs essentially nothing (runs in seconds) and slightly *under*-spends the
  triangle budget rather than over-spending it.

### 4. Baked ambient occlusion

**What it does:** Bakes an AO map and multiplies it into the base color at 50%
strength (`AO_STRENGTH`), so the model ships with contact shadows "for free."

**How it works:** AO is low-frequency information, so it's baked at only 2K /
16 samples (with the same tight + far fallback compositing as the other
bakes, missed texels filled white), upscaled to match the color map, and
multiplied in via numpy. **No extra texture ships in the GLB** — it's folded
into the albedo.

**Ramifications:**
- Crevices, eaves, under-thatch areas, and stonework joints get grounded,
  ambient-light-independent shading. It reads especially well in flat-lit or
  overcast scenes where screen-space AO underperforms.
- Because it's multiplied into albedo, it's technically "wrong" under strongly
  directional light (shadows baked into color). At 0.5 strength this stays
  subtle; turn it down or off (`BAKE_AO = False`) for PBR purists.

### 5. GLB export with texture downscaling and JPEG compression

**What it does:** The script can now export finished, engine-ready `.glb`
files directly (`EXPORT_DIR`). At export time, textures are downscaled from
the 8K bake to 4K, and the base color is embedded as **JPEG (quality 92)**
while the normal map stays **PNG** (JPEG artifacts on normal maps cause
visible shading noise).

**How it works:** Export-time copies of the images are scaled and saved; the
material's image nodes are temporarily swapped to the copies, the GLB is
exported with the whole hierarchy selected, and the originals are restored.
**The full-resolution 8K bake stays packed in the .blend** — the downscale is
non-destructive, and you can re-export at any size later.

**Ramifications:**
- **File size: ~100–127 MB → ~17–21 MB per building.** The full nine-building
  village set went from roughly 935 MB to about 196 MB — an ~80% reduction —
  with no visible quality loss at gameplay camera distances.
- Smaller textures also mean less GPU memory and faster Unity imports. In
  Unity you'd still apply platform texture compression (BC7/ASTC) on top; the
  4K source is a much saner input for that than 8K.
- Gotcha worth mentioning on camera: the glTF exporter's "Selected Objects"
  option does **not** automatically include children of a selected root, and
  hidden objects silently drop out — both produce a mysterious ~180-byte GLB.
  The script selects the entire hierarchy (and unhides it) itself.

### 6. Atlas mode — the trim-sheet cousin

**What it does:** With `ATLAS_MODE = True`, *all* selected objects are packed
into **one shared UV layout, one material, and one texture set**, and exported
as a single GLB.

**How it works:** All low-poly meshes are UV-packed together in one
multi-object `pack_islands` call, then baked one-by-one into the same images
with `use_clear = False` so the bakes accumulate. The bake margin is kept
deliberately smaller than the UV pack margin — otherwise one object's margin
dilation bleeds over its neighbor's islands.

**Ramifications:**
- One material for an entire prop set = **one draw call's worth of state
  instead of N** — this is the practical benefit people are after when they
  suggest trim sheets, without the manual trim-sheet authoring.
- `TARGET_TRIS` applies per object, so lower it for atlases of small props.
- It is *not* a true trim sheet (no reusable tiling strips, no texel-density
  authoring) — it's an automated bake atlas. True trim sheets remain a manual
  art task and a possible future topic.

### Bonus: Quad-remesh mode

`QUAD_MODE = True` swaps the final triangle decimation for a **Quadriflow
retopology** — a direct nod to the "just retopologize it" comment. Output is
clean, even, all-quad topology at the budget, which is what you want if the
asset needs further editing, sculpting, or deformation. The tradeoff:
Quadriflow's uniform flow **loses sharp architectural features** (crisp roof
edges soften), so for static hard-surface buildings the default
decimate-plus-cleanup actually looks better at the same budget. Off by
default; there for organic or editable assets.

---

## Results on the real content

All nine village buildings were reprocessed through v2 and exported with names
matching the originals for drop-in replacement in the Unity scene:

| Building | GLB size |
|---|---|
| Watchtower | 17.7 MB |
| House_TimberFrame | 21.4 MB |
| Cottage_StoneChimney | 19.9 MB |
| House_MarketAwning | 21.0 MB |
| Shop_Crooked | 19.6 MB |
| Cottage_BlueRoof | 19.8 MB |
| Cottage_Thatched_Chimney | 17.7 MB |
| Cottage_Thatched_TimberFrame | 18.4 MB |
| StoneBuilding (church) | 20.5 MB |

- Each GLB: root empty → `_LOD0..3` (≈39k / 15k / 5k / 1.5k tris), one
  material, 4K JPEG color + 4K PNG normal, AO baked in.
- **~196 MB total vs ~935 MB for the v1 exports** (~80% smaller).
- Per-model processing time: **~3–3.5 minutes** end-to-end on an RTX 5070
  (OptiX GPU baking), fully unattended.
- In Unity: import the GLB, and the LODGroup is already configured.

## Honest takeaways for the video

- The biggest *practical* wins were the two least glamorous changes: **LODs**
  and **texture downscale/JPEG** — runtime scaling and an 80% disk/memory cut.
- Hidden-surface removal sounds like a huge win but measured **~0% on Tripo
  meshes** because they're solid inside. Keep expectations honest; it matters
  for other generators.
- Quad-remesh answers the retopo critique but is genuinely *worse* for static
  hard-surface buildings — sharp features matter more than clean edge flow
  when the mesh never deforms. Good tools have modes, not dogma.
- Atlas mode delivers the draw-call benefit of trim sheets without the
  authoring, but it isn't a trim sheet. Worth being precise about on camera.
- None of this replaces hand retopo for hero assets. It turns a 2M-triangle
  AI blob into a solid *background/mid-ground* asset in ~3 minutes, which is
  the actual value proposition.
