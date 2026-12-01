# hp_to_lp_pbr_bake.py - High-poly -> game-ready low-poly with a full baked
# PBR texture set and a Unity URP-ready FBX.
#
# Developed on a ~5M-tri Tripo "mine entrance" (8K base color, constant
# roughness/metallic) -> 46k tris with 4K Normal / BaseColor / Roughness /
# Metallic / AO / URP MetallicSmoothness maps.
#
# Unlike hp_to_lp_bake(_v2).py this script does NOT voxel-remesh: it is meant
# for sources that are already a clean, mostly-manifold surface, where plain
# quadric decimation keeps sharp carved features and the silhouette better.
#
# Pipeline:
#   1. Copy the (evaluated) source, strip UVs/materials/custom normals so the
#      decimator is not pinned by old seams, weld, decimate to TARGET_TRIS,
#      clean degenerates, triangulate, smooth-shade.
#   2. UVs - validated chart unwrap (Smart UV Project fragmented this kind of
#      mesh into ~7.5k islands / 6.7% coverage):
#        a. Smooth face normals over the surface, bucket them into 18
#           directions, merge charts smaller than CHART_MIN_AREA into their
#           biggest neighbour, cut seams on chart borders.
#        b. ABF-unwrap every chart, then check each one for flipped faces,
#           self-overlap and heavy compression; bad charts are split in two
#           along their principal axis and re-unwrapped until all pass.
#        c. Average island scale + concave pack, then rasterise the final
#           layout at texture resolution; any chart still overlapping
#           anything is split/re-unwrapped/re-packed until there are 0.
#   3. Measure how far the high-poly surface deviates from the low-poly
#      (inside and outside), derive the cage sizes and ray distance from it.
#   4. Bake selected-to-active on GPU from a throw-away proxy of the source
#      (linked mesh + COPIED materials, so the original is never touched):
#        - Normal (tangent, OpenGL +Y) and AO via their Cycles passes,
#        - BaseColor / Roughness / Metallic via an emission re-route of each
#          Principled input (the Diffuse colour pass darkens metals),
#        - constant channels are filled instead of baked.
#      Multi-cage composite: a single big cage folds into crevices, so rays
#      start inside the high-poly and hit back faces (inverted normals). The
#      maps are baked at several cage sizes, smallest first, and every texel
#      keeps the smallest cage that produced a front-facing hit. Texels that
#      are never valid keep their most decisive hit: a clear back-face hit
#      (flipped source faces, rays passing through thin strands) is negated,
#      a grazing front hit is kept, misses are filled. Finally a 16 px margin
#      is dilated in numpy.
#   5. Save PNGs externally, build a Principled material from them, assign
#      it to the low-poly, export an FBX for Unity, hide the source.
#   6. Verify: triangle count, UV overlap/flip/coverage, per-map artifact
#      counts, and side-by-side Cycles renders of original vs optimized with
#      a PSNR figure. Everything is written to report.txt.
#
# Usage: open in Blender's Text Editor (tested on 5.1), select the high-poly
# mesh(es), Run Script. Watch the system console for progress. Output goes
# to OUTPUT_DIR (default: "<blend dir>/<name>_GameReady", or
# "~/Documents/Blender/<name>_GameReady" for an unsaved file).
#
# Unity URP import: model Normals=Import, Tangents=Import (the FBX carries
# MikkTSpace tangents, matching the bake); Normal map texture type "Normal
# map"; MetallicSmoothness and AO with sRGB off; URP/Lit Smoothness Source =
# "Metallic Alpha"; AO goes in the Occlusion slot.

import bpy
import bmesh
import math
import os
import re
import time
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# ---------------------------------------------------------------- config ---
TARGET_TRIS = 46000          # low-poly triangle budget
MAX_TRIS = 50000             # hard ceiling, re-decimates if exceeded
TEX_SIZE = 4096              # every baked map is TEX_SIZE x TEX_SIZE
OUTPUT_DIR = ""              # "" = automatic (see header)
ASSET_NAME = ""              # "" = derived from the source object name

# UV charting
CHART_SMOOTH_ITERS = 25      # normal smoothing passes before bucketing
CHART_MIN_AREA = 0.002       # min chart area as a fraction of total area
CHART_MIN_STRETCH = 0.2      # 5th-percentile UV/3D area ratio below = bad
UV_FIX_ITERS = 15            # max split/re-unwrap rounds per stage
PACK_MARGIN = 0.0025         # island margin (fraction of UV space)

# Baking
BAKE_MARGIN = 16             # px of edge padding dilated around islands
CAGE_FACTORS = (0.8, 1.05, 1.6, 2.1)  # x 99.9th pct outside deviation
RAY_IN_FACTOR = 1.3          # ray reach past the low-poly, x max inside dev.
AO_DISTANCE_REL = 0.12       # AO ray length as a fraction of max dimension
SAMPLES_NORMAL = 16
SAMPLES_COLOR = 16
SAMPLES_DATA = 8
SAMPLES_AO = 256
VALID_NORMAL_B = 0.3         # tangent normal Z below this = back-face hit

# Output / verification
AO_IN_PREVIEW = True         # multiply AO into base color in the Blender
                             # material only (Unity gets AO separately)
EXPORT_FBX = True
RENDER_COMPARISON = True
COMPARE_RES = 1000
SAVE_BLEND = False           # save the .blend when done (Save As if unsaved)
KEEP_CAGE = True             # keep the (hidden) cage object for re-bakes

# ------------------------------------------------------------- helpers ---
_T0 = time.time()


def log(*msg):
    print(f"[hp2lp {time.time() - _T0:7.1f}s]", *msg, flush=True)


def tri_count(me):
    return sum(len(p.vertices) - 2 for p in me.polygons)


def object_mode():
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')


def solo_select(objs, active):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.hide_set(False)
        o.select_set(True)
    bpy.context.view_layer.objects.active = active


def enable_gpu(scene):
    scene.render.engine = 'CYCLES'
    try:
        cp = bpy.context.preferences.addons['cycles'].preferences
    except KeyError:
        return 'CPU'
    for backend in ('OPTIX', 'CUDA', 'HIP', 'METAL', 'ONEAPI'):
        try:
            cp.compute_device_type = backend
        except TypeError:
            continue
        if hasattr(cp, 'refresh_devices'):
            cp.refresh_devices()
        else:
            cp.get_devices()
        devs = [d for d in cp.devices if d.type == backend]
        if devs:
            for d in cp.devices:
                d.use = d.type == backend
            scene.cycles.device = 'GPU'
            return backend + ': ' + ', '.join(sorted({d.name for d in devs}))
    scene.cycles.device = 'CPU'
    return 'CPU'


def get_uvs(me):
    """(F,3,2) float64 UVs; requires an all-triangle mesh."""
    a = np.empty(len(me.loops) * 2, np.float32)
    me.uv_layers.active.data.foreach_get('uv', a)
    return a.reshape(len(me.polygons), 3, 2).astype(np.float64)


def signed_areas(U):
    a = U[:, 1] - U[:, 0]
    b = U[:, 2] - U[:, 0]
    return 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])


class isolate_render:
    """Temporarily exclude every renderable object except `keep` from
    rendering/baking (other geometry in the same spot shadows AO rays and
    photobombs the comparison renders). Lights/cameras are left alone."""

    def __init__(self, keep):
        self.keep = set(keep)

    def __enter__(self):
        self.prev = {}
        for o in bpy.context.scene.objects:
            if o not in self.keep and o.type not in ('LIGHT', 'CAMERA') and not o.hide_render:
                self.prev[o.name] = True
                o.hide_render = True
        return self

    def __exit__(self, *exc):
        for name in self.prev:
            o = bpy.data.objects.get(name)
            if o:
                o.hide_render = False


def raster_uv(U, R, want_mask=False, pairs=None):
    """Rasterise UV triangles at R x R (pixel centres).

    Returns (faces involved in overlaps, overlapping pixel count, coverage,
    inclusive coverage mask or None). Strict inside tests mean triangles
    that merely share an edge never count as overlapping. If `pairs` is a
    list, overlapping (face, face) pairs are appended to it."""
    P = U * R
    owner = np.full((R, R), -1, np.int32)
    mask = np.zeros((R, R), bool) if want_mask else None
    bad = set()
    conflicts = 0
    for t in range(len(P)):
        p = P[t]
        x0 = max(int(math.floor(p[:, 0].min())), 0)
        x1 = min(int(math.ceil(p[:, 0].max())), R)
        y0 = max(int(math.floor(p[:, 1].min())), 0)
        y1 = min(int(math.ceil(p[:, 1].max())), R)
        if x1 <= x0 or y1 <= y0:
            continue
        xs = np.arange(x0, x1) + 0.5
        ys = (np.arange(y0, y1) + 0.5)[:, None]
        a, b, c = p
        w0 = (c[0] - b[0]) * (ys - b[1]) - (c[1] - b[1]) * (xs - b[0])
        w1 = (a[0] - c[0]) * (ys - c[1]) - (a[1] - c[1]) * (xs - c[0])
        w2 = (b[0] - a[0]) * (ys - a[1]) - (b[1] - a[1]) * (xs - a[0])
        strict = ((w0 > 0) & (w1 > 0) & (w2 > 0)) | ((w0 < 0) & (w1 < 0) & (w2 < 0))
        reg = owner[y0:y1, x0:x1]
        hit = strict & (reg >= 0)
        if hit.any():
            conflicts += int(hit.sum())
            others = np.unique(reg[hit]).tolist()
            bad.add(t)
            bad.update(others)
            if pairs is not None:
                pairs.extend((t, o) for o in others)
        reg[strict] = t
        if want_mask:
            incl = ((w0 >= 0) & (w1 >= 0) & (w2 >= 0)) | ((w0 <= 0) & (w1 <= 0) & (w2 <= 0))
            mask[y0:y1, x0:x1] |= incl
    return bad, conflicts, float((owner >= 0).mean()), mask


# ------------------------------------------------------ 1. decimation ---
def build_lowpoly(src, base):
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(src.evaluated_get(dg))
    me.name = f"{base}_LowPoly_Mesh"
    lo = bpy.data.objects.new(f"{base}_LowPoly", me)
    lo.matrix_world = src.matrix_world.copy()
    (src.users_collection[0] if src.users_collection else bpy.context.scene.collection).objects.link(lo)

    while me.uv_layers:
        me.uv_layers.remove(me.uv_layers[0])
    me.materials.clear()
    solo_select([lo], lo)
    if me.has_custom_normals:
        try:
            bpy.ops.mesh.customdata_custom_splitnormals_clear()
        except RuntimeError:
            pass
        if me.has_custom_normals and 'custom_normal' in me.attributes:
            me.attributes.remove(me.attributes['custom_normal'])

    size = max(Vector(c).length for c in src.bound_box) or 1.0
    bm = bmesh.new()
    bm.from_mesh(me)
    n0 = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=size * 1e-6)
    welded = n0 - len(bm.verts)
    bm.to_mesh(me)
    bm.free()

    src_tris = tri_count(me)
    for _ in range(3):
        cur = tri_count(me)
        if cur <= TARGET_TRIS:
            break
        mod = lo.modifiers.new('Decimate', 'DECIMATE')
        mod.decimate_type = 'COLLAPSE'
        mod.use_collapse_triangulate = True
        mod.ratio = TARGET_TRIS / cur * (1.0 if cur == src_tris else 0.98)
        bpy.ops.object.modifier_apply(modifier=mod.name)

    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.dissolve_degenerate(bm, dist=size * 1e-7, edges=bm.edges)
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context='VERTS')
    ngons = [f for f in bm.faces if len(f.verts) > 3]
    if ngons:
        bmesh.ops.triangulate(bm, faces=ngons)
    nonmanifold = sum(1 for e in bm.edges if not e.is_manifold)
    bm.to_mesh(me)
    bm.free()
    me.polygons.foreach_set('use_smooth', np.ones(len(me.polygons), bool))
    me.update()
    if tri_count(me) > MAX_TRIS:
        raise RuntimeError(f"Low-poly has {tri_count(me)} tris (> MAX_TRIS)")
    return lo, dict(source_tris=src_tris, lowpoly_tris=tri_count(me),
                    welded_verts=welded, removed_loose=len(loose),
                    nonmanifold_edges=nonmanifold)


# -------------------------------------------------------------- 2. UVs ---
class Topo:
    def __init__(self, me):
        F = len(me.polygons)
        self.F = F
        self.normals = np.empty(F * 3, np.float32)
        me.polygons.foreach_get('normal', self.normals)
        self.normals = self.normals.reshape(F, 3).astype(np.float64)
        self.area = np.empty(F, np.float32)
        me.polygons.foreach_get('area', self.area)
        self.area = self.area.astype(np.float64)
        self.cent = np.empty(F * 3, np.float32)
        me.polygons.foreach_get('center', self.cent)
        self.cent = self.cent.reshape(F, 3).astype(np.float64)
        bm = bmesh.new()
        bm.from_mesh(me)
        self.edge_pair = np.full((len(bm.edges), 2), -1, np.int64)
        for e in bm.edges:
            lf = e.link_faces
            if len(lf) == 2:
                self.edge_pair[e.index] = (lf[0].index, lf[1].index)
        bm.free()
        ok = self.edge_pair[:, 0] >= 0
        self.pairs = self.edge_pair[ok]
        self.nb = [[] for _ in range(F)]
        for a, b in self.pairs.tolist():
            self.nb[a].append(b)
            self.nb[b].append(a)

    def components(self, lab):
        comp = np.full(self.F, -1, np.int64)
        c = 0
        for s in range(self.F):
            if comp[s] >= 0:
                continue
            comp[s] = c
            st = [s]
            while st:
                i = st.pop()
                for j in self.nb[i]:
                    if comp[j] < 0 and lab[j] == lab[i]:
                        comp[j] = c
                        st.append(j)
            c += 1
        return comp, c


def cluster_charts(topo):
    n = topo.normals * topo.area[:, None]
    for _ in range(CHART_SMOOTH_ITERS):
        acc = n.copy()
        np.add.at(acc, topo.pairs[:, 0], n[topo.pairs[:, 1]])
        np.add.at(acc, topo.pairs[:, 1], n[topo.pairs[:, 0]])
        n = acc / np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-12)
    dirs = np.array([(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1)
                     if (x, y, z) != (0, 0, 0) and abs(x) + abs(y) + abs(z) <= 2], float)
    dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
    lab = np.argmax(n @ dirs.T, axis=1)

    min_area = topo.area.sum() * CHART_MIN_AREA
    for _ in range(40):
        comp, C = topo.components(lab)
        carea = np.bincount(comp, weights=topo.area, minlength=C)
        small = set(np.nonzero(carea < min_area)[0].tolist())
        if not small:
            break
        border = {}
        for a, b in topo.pairs.tolist():
            ca, cb = comp[a], comp[b]
            if ca != cb:
                if ca in small:
                    border.setdefault(ca, set()).add(cb)
                if cb in small:
                    border.setdefault(cb, set()).add(ca)
        rep = {}
        for i in range(topo.F):
            rep.setdefault(comp[i], i)
        target = {c: max(nbs, key=lambda k: carea[k]) for c, nbs in border.items()}
        if not target:
            break
        new = lab.copy()
        for i in range(topo.F):
            t = target.get(comp[i])
            if t is not None:
                new[i] = lab[rep[t]]
        lab = new
    return topo.components(lab)


def set_seams(me, topo, chart):
    ep = topo.edge_pair
    a = np.where(ep[:, 0] >= 0, chart[np.maximum(ep[:, 0], 0)], -1)
    b = np.where(ep[:, 1] >= 0, chart[np.maximum(ep[:, 1], 0)], -2)
    seam = (ep[:, 0] < 0) | (a != b)
    me.edges.foreach_set('use_seam', seam)
    me.update()


def _edit_select_faces(lo, mask):
    object_mode()
    bpy.ops.object.mode_set(mode='EDIT')
    ts = bpy.context.scene.tool_settings
    ts.use_uv_select_sync = False
    ts.mesh_select_mode = (False, False, True)
    bm = bmesh.from_edit_mesh(lo.data)
    bm.faces.ensure_lookup_table()
    for v in bm.verts:
        v.select = False
    for e in bm.edges:
        e.select = False
    for f in bm.faces:
        f.select = False
    for i in np.nonzero(mask)[0].tolist():
        bm.faces[i].select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(lo.data)


def unwrap_faces(lo, mask):
    _edit_select_faces(lo, mask)
    bpy.ops.uv.unwrap(method='ANGLE_BASED', fill_holes=True, correct_aspect=True, margin=0.0)
    bpy.ops.object.mode_set(mode='OBJECT')


# Packing strategies, tightest first. Blender's concave packer occasionally
# lets two different islands overlap; the fallbacks trade a little coverage
# for safety (convex hulls / bounding boxes cannot interpenetrate).
PACK_STRATEGIES = (('CONCAVE', 'ANY', 1.0), ('CONCAVE', 'ANY', 1.5),
                   ('CONVEX', 'ANY', 1.0), ('AABB', 'AXIS_ALIGNED', 1.0))


def pack_all(lo, strategy=0):
    shape, rot, mscale = PACK_STRATEGIES[strategy]
    _edit_select_faces(lo, np.ones(len(lo.data.polygons), bool))
    bpy.ops.uv.select_all(action='SELECT')
    bpy.ops.uv.average_islands_scale()
    try:
        bpy.ops.uv.pack_islands(rotate=True, rotate_method=rot, shape_method=shape,
                                margin_method='FRACTION', margin=PACK_MARGIN * mscale)
    except TypeError:
        bpy.ops.uv.pack_islands(rotate=True, margin=PACK_MARGIN * mscale)
    bpy.ops.object.mode_set(mode='OBJECT')


def chart_is_bad(U, idx, area3, res=512):
    if len(idx) < 2:
        return False
    s = signed_areas(U[idx])
    if (s < 0).sum() > (s > 0).sum():
        s = -s
    real = area3[idx] > 1e-14
    if (s[real] <= 0).any():
        return True                                  # flipped / collapsed
    ratio = np.abs(s[real]) / area3[idx][real]
    ratio /= max(ratio.mean(), 1e-30)
    if len(ratio) > 20 and np.percentile(ratio, 5) < CHART_MIN_STRETCH:
        return True                                  # heavy compression
    T = U[idx]
    mn = T.reshape(-1, 2).min(0)
    ext = (T.reshape(-1, 2).max(0) - mn).max()
    if ext <= 0:
        return True
    _, conflicts, _, _ = raster_uv((T - mn) / ext, res)
    return conflicts > 3                             # self-overlap


def split_chart(topo, chart, c, next_id):
    idx = np.nonzero(chart == c)[0]
    X = topo.cent[idx] - topo.cent[idx].mean(0)
    _, _, vt = np.linalg.svd(X, full_matrices=False)
    d = X @ vt[0]
    half = dict(zip(idx.tolist(), (d > np.median(d)).tolist()))
    seen = set()
    ids = []
    for s in idx.tolist():
        if s in seen:
            continue
        cid = c if not ids else next_id
        if ids:
            next_id += 1
        ids.append(cid)
        seen.add(s)
        st = [s]
        while st:
            i = st.pop()
            chart[i] = cid
            for j in topo.nb[i]:
                if j not in seen and j in half and half[j] == half[i]:
                    seen.add(j)
                    st.append(j)
    return ids, next_id


def build_uvs(lo):
    me = lo.data
    me.uv_layers.new(name='UVMap')
    topo = Topo(me)
    chart, C = cluster_charts(topo)
    log(f"  initial charts: {C}")
    set_seams(me, topo, chart)

    dirty = set(range(C))
    hist = []
    for _ in range(UV_FIX_ITERS):
        unwrap_faces(lo, np.isin(chart, list(dirty)))
        U = get_uvs(me)
        bad = [c for c in sorted(dirty) if chart_is_bad(U, np.nonzero(chart == c)[0], topo.area)]
        hist.append((C, len(bad)))
        if not bad:
            break
        dirty = set()
        for c in bad:
            ids, C = split_chart(topo, chart, c, C)
            dirty.update(ids)
        set_seams(me, topo, chart)
    log(f"  chart validation (charts, bad): {hist}")

    # Final layout check at texture resolution. A chart overlapping ITSELF is
    # split and re-unwrapped; two DIFFERENT charts overlapping is a packer
    # problem, fixed by repacking with the next (safer) strategy.
    strategy = 0
    pack_all(lo, strategy)
    overlap_hist = []
    for _ in range(UV_FIX_ITERS):
        U = get_uvs(me)
        pairs = []
        raster_uv(U, TEX_SIZE, pairs=pairs)
        flagged = {int(chart[a]) for a, b in pairs if chart[a] == chart[b]}
        flagged |= set(chart[signed_areas(U) <= 0].tolist())
        cross = sum(1 for a, b in pairs if chart[a] != chart[b])
        # A chart can unwrap into several UV islands; if it is clean on its
        # own, the overlap came from the packer placing those islands.
        self_charts = {c for c in flagged if chart_is_bad(U, np.nonzero(chart == c)[0], topo.area, 1024)}
        cross += len(flagged - self_charts)
        overlap_hist.append((len(self_charts), cross, PACK_STRATEGIES[strategy][0]))
        if not self_charts and not cross:
            break
        if self_charts:
            dirty = set()
            for c in sorted(self_charts):
                ids, C = split_chart(topo, chart, c, C)
                dirty.update(ids)
            set_seams(me, topo, chart)
            unwrap_faces(lo, np.isin(chart, list(dirty)))
        elif strategy + 1 < len(PACK_STRATEGIES):
            strategy += 1
        else:
            break
        pack_all(lo, strategy)
    log(f"  post-pack check (self-overlapping charts, cross-chart pairs, packer): {overlap_hist}")

    U = get_uvs(me)
    badf, conflicts, cov, mask = raster_uv(U, TEX_SIZE, want_mask=True)
    sa = signed_areas(U)
    stats = dict(charts=int(C), overlap_faces=len(badf), overlap_texels=conflicts,
                 flipped_faces=int((sa < 0).sum()), uv_area=round(float(np.abs(sa).sum()), 3),
                 texel_coverage=round(float(mask.mean()), 3),
                 in_0_1=bool((U >= 0).all() and (U <= 1).all()))
    if stats['uv_area'] < 0.15:
        log("  WARNING: UV coverage is very low - check the layout")
    return mask, stats


# --------------------------------------------------- 3. cage distances ---
def measure_deviation(src, lo, samples=300000):
    me = lo.data
    verts = [v.co.copy() for v in me.vertices]
    polys = [tuple(p.vertices) for p in me.polygons]
    bvh = BVHTree.FromPolygons(verts, polys)
    dg = bpy.context.evaluated_depsgraph_get()
    hme = src.evaluated_get(dg).data
    n = len(hme.vertices)
    co = np.empty(n * 3, np.float32)
    hme.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    idx = np.random.default_rng(0).choice(n, min(samples, n), replace=False)
    d = np.empty(len(idx))
    for k, i in enumerate(idx.tolist()):
        p = Vector(co[i])
        loc, nrm, _, dist = bvh.find_nearest(p)
        d[k] = dist if (p - loc).dot(nrm) >= 0 else -dist
    out = d[d > 0] if (d > 0).any() else np.array([0.0])
    inn = -d[d < 0] if (d < 0).any() else np.array([0.0])
    return dict(out_p999=float(np.percentile(out, 99.9)), out_max=float(out.max()),
                in_p999=float(np.percentile(inn, 99.9)), in_max=float(inn.max()))


# ---------------------------------------------------------- 4. baking ---
class BakeProxy:
    """Linked-mesh copy of the source with COPIED materials, so emission
    re-routing never touches the original object or its materials."""

    def __init__(self, src):
        dg = bpy.context.evaluated_depsgraph_get()
        self.owns_mesh = bool(src.modifiers)
        me = bpy.data.meshes.new_from_object(src.evaluated_get(dg)) if self.owns_mesh else src.data
        self.obj = bpy.data.objects.new(src.name + "_BAKEPROXY", me)
        self.obj.matrix_world = src.matrix_world.copy()
        bpy.context.scene.collection.objects.link(self.obj)
        self.mats = []
        self.rigs = []
        for i, slot in enumerate(self.obj.material_slots):
            orig = src.material_slots[i].material if i < len(src.material_slots) else None
            mat = orig.copy() if orig else bpy.data.materials.new("BAKE_default")
            mat.use_nodes = True
            slot.link = 'OBJECT'
            slot.material = mat
            self.mats.append(mat)
            self.rigs.append(self._rig(mat))
        # no material slots at all: every channel is treated as a constant

    @staticmethod
    def _rig(mat):
        nt = mat.node_tree
        outs = [n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL']
        out = next((n for n in outs if n.is_active_output), outs[0] if outs else None)
        if out is None:
            out = nt.nodes.new('ShaderNodeOutputMaterial')
        surf = out.inputs['Surface']
        orig = surf.links[0].from_socket if surf.is_linked else None
        bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        emit = nt.nodes.new('ShaderNodeEmission')
        emit.inputs['Strength'].default_value = 1.0
        return dict(nt=nt, out=out, orig=orig, bsdf=bsdf, emit=emit)

    def channel_constant(self, name, default):
        vals = []
        for r in self.rigs:
            if r['bsdf'] is None:
                vals.append(default)
                continue
            inp = r['bsdf'].inputs[name]
            if inp.is_linked:
                return None
            vals.append(inp.default_value)
        return vals[0] if vals and all(abs(v - vals[0]) < 1e-4 for v in vals) else None

    def route(self, channel):
        """channel: Principled input name, or None for the original shading."""
        for r in self.rigs:
            nt, out, emit, bsdf = r['nt'], r['out'], r['emit'], r['bsdf']
            for l in list(out.inputs['Surface'].links) + list(emit.inputs['Color'].links):
                nt.links.remove(l)
            if channel is None:
                if r['orig'] is not None:
                    nt.links.new(r['orig'], out.inputs['Surface'])
                continue
            if bsdf is not None and bsdf.inputs[channel].is_linked:
                nt.links.new(bsdf.inputs[channel].links[0].from_socket, emit.inputs['Color'])
            else:
                if bsdf is not None:
                    v = bsdf.inputs[channel].default_value
                else:
                    v = {'Base Color': (0.8, 0.8, 0.8, 1), 'Roughness': 0.5, 'Metallic': 0.0}[channel]
                emit.inputs['Color'].default_value = tuple(v) if hasattr(v, '__len__') else (v, v, v, 1)
            nt.links.new(emit.outputs['Emission'], out.inputs['Surface'])

    def remove(self):
        me = self.obj.data
        bpy.data.objects.remove(self.obj)
        for m in self.mats:
            bpy.data.materials.remove(m)
        if self.owns_mesh:
            bpy.data.meshes.remove(me)


def img_to_u8(img):
    a = np.empty(TEX_SIZE * TEX_SIZE * 4, np.float32)
    img.pixels.foreach_get(a)
    return np.clip(np.round(a * 255), 0, 255).astype(np.uint8).reshape(TEX_SIZE, TEX_SIZE, 4)


def bake_maps(src, lo, cage, mask, dev, size_world, rep):
    scene = bpy.context.scene
    proxy = BakeProxy(src)
    src_hidden = (src.hide_get(), src.hide_render)
    src.hide_set(True)

    # temporary target material with a lone (unlinked) image node
    tmp = bpy.data.materials.new("BAKE_target_tmp")
    tmp.use_nodes = True
    node = tmp.node_tree.nodes.new('ShaderNodeTexImage')
    lo.data.materials.clear()
    lo.data.materials.append(tmp)
    scratch = {}
    for cs in ('sRGB', 'Non-Color'):
        im = bpy.data.images.new(f"BAKE_scratch_{cs}", TEX_SIZE, TEX_SIZE, alpha=False)
        im.colorspace_settings.name = cs
        scratch[cs] = im

    world_tmp = None
    if scene.world is None:
        world_tmp = scene.world = bpy.data.worlds.new("BAKE_world_tmp")
    ao_prev = scene.world.light_settings.distance
    scene.world.light_settings.distance = AO_DISTANCE_REL * size_world
    samples_prev = scene.cycles.samples

    # channels: name -> (bake type, principled input, colorspace, samples)
    jobs = [('AO', 'AO', None, 'Non-Color', SAMPLES_AO)]
    const = {}
    if proxy.rigs:
        jobs.append(('BaseColor', 'EMIT', 'Base Color', 'sRGB', SAMPLES_COLOR))
    else:
        const['BaseColor'] = 0.906      # Blender's default 0.8 grey, sRGB-encoded
        log("  source has no materials - base color filled with default grey")
    for name, inp, default in (('Roughness', 'Roughness', 0.5), ('Metallic', 'Metallic', 0.0)):
        v = proxy.channel_constant(inp, default)
        if v is None:
            jobs.append((name, 'EMIT', inp, 'Non-Color', SAMPLES_DATA))
        else:
            const[name] = v
            log(f"  {name} is constant {v:.3f} in the source - filled, not baked")
    rep['constant_channels'] = {k: round(v, 4) for k, v in const.items()}

    def bake(btype, cs, samples, channel, ext, ray):
        proxy.route(channel)
        node.image = scratch[cs]
        tmp.node_tree.nodes.active = node
        node.select = True
        scene.cycles.samples = samples
        solo_select([proxy.obj, lo], lo)
        kw = dict(type=btype, use_selected_to_active=True, use_cage=True, cage_object=cage.name,
                  max_ray_distance=ray, margin=BAKE_MARGIN, use_clear=True, target='IMAGE_TEXTURES')
        if btype == 'NORMAL':
            kw.update(normal_space='TANGENT', normal_r='POS_X', normal_g='POS_Y', normal_b='POS_Z')
        bpy.ops.object.bake(**kw)
        return img_to_u8(scratch[cs])

    scale = sum(lo.matrix_world.to_scale()) / 3
    cage_mod = cage.modifiers['CageInflate']
    cages = sorted({max(dev['out_p999'] * f, 1e-5 * size_world / scale) for f in CAGE_FACTORS})
    comp = {}
    done = np.zeros((TEX_SIZE, TEX_SIZE), bool)
    # for texels no cage gets a front-facing hit on: keep the most decisive
    # normal seen (furthest from B=0) so a clear back-face hit can be negated
    best_n = None
    best_d = np.full((TEX_SIZE, TEX_SIZE), -1, np.int16)
    passes = []
    thr = normal_b_byte(VALID_NORMAL_B)
    iso = isolate_render([proxy.obj, lo])
    iso.__enter__()
    try:
        for i, ext in enumerate(cages):
            cage_mod.strength = ext
            ray = (ext + dev['in_max'] * RAY_IN_FACTOR) * scale
            t = time.time()
            nrm = bake('NORMAL', 'Non-Color', SAMPLES_NORMAL, None, ext, ray)
            hit = nrm[..., :3].max(-1) > 2
            valid = (nrm[..., 2] >= thr) & hit & mask
            take = valid & ~done
            dec = np.where(hit, np.abs(nrm[..., 2].astype(np.int16) - 128), -1)
            upd = (dec > best_d) & ~done
            if best_n is None:
                best_n = nrm.copy()
            best_n[upd] = nrm[upd]
            best_d[upd] = dec[upd]
            if i == 0:
                comp['Normal'] = nrm          # first pass fills everything
            elif not take.any():
                passes.append((round(ext * scale, 6), 0))
                continue
            else:
                comp['Normal'][take] = nrm[take]
            for name, btype, inp, cs, spp in jobs:
                arr = bake(btype, cs, spp, inp, ext, ray)
                if i == 0:
                    comp[name] = arr
                else:
                    comp[name][take] = arr[take]
            done |= take
            passes.append((round(ext * scale, 6), int(take.sum())))
            log(f"  cage {ext * scale:.5f}: +{int(take.sum())} texels, "
                f"{int((mask & ~done).sum())} still invalid ({time.time() - t:.0f}s)")
    finally:
        iso.__exit__()
        proxy.route(None)
        proxy.remove()
        scene.world.light_settings.distance = ao_prev
        if world_tmp:
            scene.world = None
            bpy.data.worlds.remove(world_tmp)
        scene.cycles.samples = samples_prev
        for im in scratch.values():
            bpy.data.images.remove(im)
        lo.data.materials.clear()
        bpy.data.materials.remove(tmp)
        src.hide_set(src_hidden[0])
        src.hide_render = src_hidden[1]

    # texels no cage resolved: a clear back-face hit (B < 0) comes from flipped
    # or thin source geometry and is negated; a grazing front hit is kept
    rem = mask & ~done
    miss = rem & (best_d < 0)
    comp['Normal'][rem] = best_n[rem]
    flipped = rem & ~miss & (best_n[..., 2] < 128)
    comp['Normal'][flipped, :3] = 255 - comp['Normal'][flipped, :3]
    rep['bake'] = dict(cages_world=[round(c * scale, 6) for c in cages], passes=passes,
                       unresolved_texels=int(rem.sum()), negated_backface=int(flipped.sum()),
                       missed_texels=int(miss.sum()))
    return comp, const, mask & ~miss


def dilate_and_fill(comp, filled, const):
    R = TEX_SIZE
    src = np.where(filled, np.arange(R * R).reshape(R, R), -1)
    for _ in range(BAKE_MARGIN):
        un = src < 0
        if not un.any():
            break
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            sh = np.roll(src, (dy, dx), (0, 1))
            m = un & (sh >= 0)
            src[m] = sh[m]
            un &= ~m
    flat_src = src.ravel()
    empty = flat_src < 0
    take = np.maximum(flat_src, 0)
    out = {}
    for k, arr in comp.items():
        f = arr.reshape(-1, 4)[take]
        if k == 'Normal':
            f[empty] = (128, 128, 255, 255)
        else:
            f[empty] = arr[filled].mean(0).astype(np.uint8)
        f[:, 3] = 255
        out[k] = f.reshape(R, R, 4)
    for k, v in const.items():
        g = int(round(v * 255))
        out[k] = np.full((R, R, 4), (g, g, g, 255), np.uint8)
    return out


def save_png(name, arr, path, colorspace, alpha=False):
    im = bpy.data.images.get(name)
    if im:
        bpy.data.images.remove(im)
    im = bpy.data.images.new(name, TEX_SIZE, TEX_SIZE, alpha=alpha)
    im.colorspace_settings.name = colorspace
    if alpha:
        im.alpha_mode = 'CHANNEL_PACKED'
    im.pixels.foreach_set((arr.astype(np.float32) / 255.0).ravel())
    im.filepath_raw = path
    im.file_format = 'PNG'
    im.save()
    im.source = 'FILE'
    im.filepath = path
    im.reload()
    return im


def normal_b_byte(b):
    """Tangent-space normal Z in [-1, 1] -> 8-bit channel value."""
    return int(round((b + 1.0) * 0.5 * 255))


def inspect_maps(maps, mask, rep):
    n = maps['Normal'][mask]
    st = lambda a: [round(float(a.min()) / 255, 3), round(float(a.mean()) / 255, 3), round(float(a.max()) / 255, 3)]
    rep['texture_checks'] = dict(
        normal_backfacing_texels=int((n[:, 2] < 128).sum()),
        normal_grazing_texels=int((n[:, 2] < normal_b_byte(VALID_NORMAL_B)).sum()),
        normal_mean_z=round(float(n[:, 2].mean()) / 255 * 2 - 1, 3),
        basecolor_black_texels=int((maps['BaseColor'][mask][:, :3].max(-1) <= 1).sum()),
        ao_min_mean_max=st(maps['AO'][mask][:, 0]),
        roughness_min_mean_max=st(maps['Roughness'][mask][:, 0]),
        metallic_min_mean_max=st(maps['Metallic'][mask][:, 0]))


def build_material(base, images):
    mat = bpy.data.materials.get(f"M_{base}") or bpy.data.materials.new(f"M_{base}")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    out.location = (700, 0)
    bs = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bs.location = (350, 0)
    nt.links.new(bs.outputs['BSDF'], out.inputs['Surface'])

    def tex(k, y):
        n = nt.nodes.new('ShaderNodeTexImage')
        n.name = n.label = k
        n.image = images[k]
        n.location = (-450, y)
        return n

    tb, tao, tr, tm, tn = (tex('BaseColor', 400), tex('AO', 120), tex('Roughness', -160),
                           tex('Metallic', -440), tex('Normal', -720))
    if AO_IN_PREVIEW:
        mix = nt.nodes.new('ShaderNodeMix')
        mix.data_type = 'RGBA'
        mix.blend_type = 'MULTIPLY'
        mix.inputs['Factor'].default_value = 1.0
        mix.location = (-50, 300)
        mix.label = "AO (Blender preview only)"
        nt.links.new(tb.outputs['Color'], mix.inputs['A'])
        nt.links.new(tao.outputs['Color'], mix.inputs['B'])
        nt.links.new(mix.outputs['Result'], bs.inputs['Base Color'])
    else:
        nt.links.new(tb.outputs['Color'], bs.inputs['Base Color'])
    nt.links.new(tr.outputs['Color'], bs.inputs['Roughness'])
    nt.links.new(tm.outputs['Color'], bs.inputs['Metallic'])
    nm = nt.nodes.new('ShaderNodeNormalMap')
    nm.location = (-100, -720)
    nm.uv_map = 'UVMap'
    nt.links.new(tn.outputs['Color'], nm.inputs['Color'])
    nt.links.new(nm.outputs['Normal'], bs.inputs['Normal'])
    return mat


# --------------------------------------------------- 6. verification ---
def render_comparison(src, lo, out_dir, rep):
    scene = bpy.context.scene
    r = scene.render
    prev = dict(engine=r.engine, x=r.resolution_x, y=r.resolution_y, pct=r.resolution_percentage,
                path=r.filepath, cam=scene.camera, samples=scene.cycles.samples,
                src_r=src.hide_render, lo_r=lo.hide_render)
    cam_d = bpy.data.cameras.new("CMP_cam")
    cam = bpy.data.objects.new("CMP_cam", cam_d)
    sun_d = bpy.data.lights.new("CMP_sun", 'SUN')
    sun_d.energy = 3.5
    sun = bpy.data.objects.new("CMP_sun", sun_d)
    sun.rotation_euler = (math.radians(50), 0, math.radians(35))
    for o in (cam, sun):
        scene.collection.objects.link(o)
    scene.camera = cam
    world_prev = scene.world
    world = bpy.data.worlds.new("CMP_world")      # neutral grey fill light
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND')
    bg.inputs['Color'].default_value = (0.18, 0.18, 0.18, 1)
    bg.inputs['Strength'].default_value = 1.0
    scene.world = world
    r.engine = 'CYCLES'
    r.resolution_x = r.resolution_y = COMPARE_RES
    r.resolution_percentage = 100
    scene.cycles.samples = 64

    corners = [lo.matrix_world @ Vector(c) for c in lo.bound_box]
    center = sum(corners, Vector()) / 8
    radius = max((c - center).length for c in corners)
    fov = 2 * math.atan(cam_d.sensor_width / (2 * cam_d.lens))
    dist = radius / math.sin(fov / 2) * 1.02
    views = {'front': Vector((0.15, -1, 0.35)), 'three_quarter': Vector((-1, -0.75, 0.25))}
    cmp_dir = os.path.join(out_dir, "compare")
    os.makedirs(cmp_dir, exist_ok=True)
    results = {}
    iso = isolate_render([src, lo])
    iso.__enter__()
    try:
        for vname, d in views.items():
            cam.location = center + d.normalized() * dist
            cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
            # key light from above and to the left of the camera
            right = d.cross(Vector((0, 0, 1))).normalized()
            key = (d.normalized() + right * 0.6 + Vector((0, 0, 0.9))).normalized()
            sun.rotation_euler = (-key).to_track_quat('-Z', 'Y').to_euler()
            px = {}
            for tag, show, hide in (('original', src, lo), ('optimized', lo, src)):
                show.hide_render = False
                hide.hide_render = True
                r.filepath = os.path.join(cmp_dir, f"{vname}_{tag}.png")
                bpy.ops.render.render(write_still=True)
                im = bpy.data.images.load(r.filepath)
                a = np.empty(im.size[0] * im.size[1] * 4, np.float32)
                im.pixels.foreach_get(a)
                px[tag] = a.reshape(im.size[1], im.size[0], 4)
                bpy.data.images.remove(im)
            diff = px['original'][..., :3] - px['optimized'][..., :3]
            mse = float((diff ** 2).mean())
            results[vname] = dict(mae=round(float(np.abs(diff).mean()), 4),
                                  psnr_db=round(10 * math.log10(1 / max(mse, 1e-12)), 2))
            side = np.concatenate([px['original'], px['optimized']], axis=1)
            im = bpy.data.images.new(f"CMP_{vname}", side.shape[1], side.shape[0])
            im.pixels.foreach_set(side.ravel())
            im.filepath_raw = os.path.join(cmp_dir, f"{vname}_side_by_side.png")
            im.file_format = 'PNG'
            im.save()
            bpy.data.images.remove(im)
    finally:
        iso.__exit__()
        scene.world = world_prev
        bpy.data.worlds.remove(world)
        bpy.data.objects.remove(cam)
        bpy.data.objects.remove(sun)
        bpy.data.cameras.remove(cam_d)
        bpy.data.lights.remove(sun_d)
        r.engine, r.resolution_x, r.resolution_y = prev['engine'], prev['x'], prev['y']
        r.resolution_percentage, r.filepath, scene.camera = prev['pct'], prev['path'], prev['cam']
        scene.cycles.samples = prev['samples']
        src.hide_render, lo.hide_render = prev['src_r'], prev['lo_r']
    rep['comparison'] = results


# ------------------------------------------------------------- driver ---
def resolve_output(base):
    if OUTPUT_DIR:
        root = bpy.path.abspath(OUTPUT_DIR)
    elif bpy.data.filepath:
        root = os.path.join(os.path.dirname(bpy.data.filepath), f"{base}_GameReady")
    else:
        root = os.path.join(os.path.expanduser("~"), "Documents", "Blender", f"{base}_GameReady")
    os.makedirs(os.path.join(root, "Textures"), exist_ok=True)
    return root


def write_report(path, rep):
    lines = []

    def emit(d, ind=0):
        for k, v in d.items():
            if isinstance(v, dict):
                lines.append("  " * ind + f"{k}:")
                emit(v, ind + 1)
            else:
                lines.append("  " * ind + f"{k}: {v}")
    emit(rep)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


def process(src):
    t_start = time.time()
    base = ASSET_NAME or re.sub(r'[^A-Za-z0-9]+', '_', src.name).strip('_') or "Asset"
    out_dir = resolve_output(base)
    tex_dir = os.path.join(out_dir, "Textures")
    scene = bpy.context.scene
    rep = dict(source=src.name, output_dir=out_dir, gpu=enable_gpu(scene))
    log(f"== {src.name} -> {out_dir} ({rep['gpu']})")

    log("1/6 duplicate + decimate")
    lo, rep['geometry'] = build_lowpoly(src, base)
    log(f"  {rep['geometry']}")

    log("2/6 UV charts")
    mask, rep['uv'] = build_uvs(lo)
    log(f"  {rep['uv']}")

    log("3/6 projection distances")
    dev = measure_deviation(src, lo)
    rep['deviation_local'] = {k: round(v, 6) for k, v in dev.items()}
    log(f"  {rep['deviation_local']}")
    cage = lo.copy()
    cage.data = lo.data.copy()
    cage.name = f"{base}_BakeCage"
    lo.users_collection[0].objects.link(cage)
    mod = cage.modifiers.new('CageInflate', 'DISPLACE')
    mod.direction = 'NORMAL'
    mod.mid_level = 0.0
    cage.display_type = 'WIRE'
    cage.hide_render = True

    log("4/6 multi-cage bake")
    size_world = max(lo.dimensions) or 1.0
    comp, const, filled = bake_maps(src, lo, cage, mask, dev, size_world, rep)
    maps = dilate_and_fill(comp, filled, const)
    inspect_maps(maps, mask, rep)
    log(f"  {rep['bake']}")
    log(f"  {rep['texture_checks']}")

    log("5/6 save textures, material, export")
    ms = np.zeros((TEX_SIZE, TEX_SIZE, 4), np.uint8)
    ms[..., 0] = ms[..., 1] = ms[..., 2] = maps['Metallic'][..., 0]
    ms[..., 3] = 255 - maps['Roughness'][..., 0]
    spec = [('BaseColor', 'sRGB'), ('Normal', 'Non-Color'), ('Roughness', 'Non-Color'),
            ('Metallic', 'Non-Color'), ('AO', 'Non-Color')]
    images = {}
    for k, cs in spec:
        images[k] = save_png(f"T_{base}_{k}", maps[k], os.path.join(tex_dir, f"T_{base}_{k}.png"), cs)
    images['MetallicSmoothness'] = save_png(f"T_{base}_MetallicSmoothness", ms,
                                            os.path.join(tex_dir, f"T_{base}_MetallicSmoothness.png"),
                                            'Non-Color', alpha=True)
    del maps, comp, ms
    mat = build_material(base, images)
    lo.data.materials.clear()
    lo.data.materials.append(mat)

    src.hide_set(True)
    src.hide_render = True
    cage.hide_set(True)
    if not KEEP_CAGE:
        cm = cage.data
        bpy.data.objects.remove(cage)
        bpy.data.meshes.remove(cm)

    if EXPORT_FBX:
        solo_select([lo], lo)
        fbx = os.path.join(out_dir, f"SM_{base}.fbx")
        bpy.ops.export_scene.fbx(
            filepath=fbx, use_selection=True, object_types={'MESH'}, apply_unit_scale=True,
            apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y',
            bake_space_transform=True, use_mesh_modifiers=True, mesh_smooth_type='FACE',
            use_tspace=True, use_triangles=True, add_leaf_bones=False, bake_anim=False,
            path_mode='RELATIVE', embed_textures=False)
        rep['fbx'] = fbx

    log("6/6 verification")
    rep['final_tris'] = tri_count(lo.data)
    rep['under_budget'] = rep['final_tris'] < MAX_TRIS
    rep['source_preserved'] = dict(exists=src.name in bpy.data.objects, hidden=src.hide_get(),
                                   materials=[s.material.name if s.material else None for s in src.material_slots],
                                   uv_layers=[u.name for u in src.data.uv_layers])
    if RENDER_COMPARISON:
        render_comparison(src, lo, out_dir, rep)
    rep['seconds'] = round(time.time() - t_start, 1)
    write_report(os.path.join(out_dir, "report.txt"), rep)
    solo_select([lo], lo)
    return lo, rep


def main():
    object_mode()
    sel = [o for o in bpy.context.selected_objects if o.type == 'MESH']
    if not sel and bpy.context.active_object and bpy.context.active_object.type == 'MESH':
        sel = [bpy.context.active_object]
    sel = [o for o in sel if not o.name.endswith(("_LowPoly", "_BakeCage", "_BAKEPROXY"))]
    if not sel:
        raise RuntimeError("Select the high-poly mesh(es) to optimize.")
    results = [process(src) for src in sel]
    if SAVE_BLEND:
        if bpy.data.filepath:
            bpy.ops.wm.save_mainfile()
        else:
            out = results[0][1]['output_dir']
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, os.path.basename(out) + ".blend"))
    log("done: " + ", ".join(f"{lo.name} ({rep['final_tris']} tris)" for lo, rep in results))


if __name__ == "__main__":
    main()
