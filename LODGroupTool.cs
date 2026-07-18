using System.Collections.Generic;
using System.IO;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEngine;

// Builds LODGroups from the "<root> -> <name>_LOD0..n" hierarchy convention
// used by the hp_to_lp_bake GLB exports (glTFast does not run Unity's native
// _LOD import convention, so imported props/buildings arrive without groups).
//
// Usage:
//  - Select scene objects (or objects inside a prefab stage) and run
//    Tools/LOD/Add LOD Groups To Selection. Every transform whose direct
//    children match *_LOD<n> gets a configured LODGroup. Undo-able.
//  - Select imported model assets (.glb/.fbx) in the Project window and run
//    the same menu item: each gets instantiated, set up, and saved as a
//    "<model>_LODs.prefab" variant next to the source asset (re-running
//    overwrites it in place, so scene references survive).
public static class LODGroupTool
{
    // Screen-relative height where each LOD level ends. Level i shows while
    // the object is taller than kBaseHeight * kStepFactor^i of the screen;
    // below the last level's threshold the object is culled.
    const float kBaseHeight = 0.4f;   // LOD0 -> LOD1 at 40% screen height
    const float kStepFactor = 0.25f;  // each further LOD ends at a quarter of the previous
    const float kMinHeight = 0.005f;

    static readonly Regex LodRe = new Regex(@"_LOD(\d+)$", RegexOptions.IgnoreCase);

    [MenuItem("Tools/LOD/Add LOD Groups To Selection")]
    static void AddToSelection()
    {
        int groups = 0;
        foreach (GameObject go in Selection.gameObjects)
        {
            if (EditorUtility.IsPersistent(go))
                groups += ProcessAsset(go);
            else
                groups += ProcessHierarchy(go);
        }
        Debug.Log($"[LODGroupTool] configured {groups} LODGroup(s) on {Selection.gameObjects.Length} selected object(s).");
    }

    [MenuItem("Tools/LOD/Add LOD Groups To Selection", true)]
    static bool Validate() => Selection.gameObjects.Length > 0;

    // Imported model prefabs are read-only, so bake the LODGroups into a
    // prefab variant saved beside the source asset.
    static int ProcessAsset(GameObject asset)
    {
        string srcPath = AssetDatabase.GetAssetPath(asset);
        if (string.IsNullOrEmpty(srcPath) || PrefabUtility.GetPrefabAssetType(asset) == PrefabAssetType.NotAPrefab)
        {
            Debug.LogWarning($"[LODGroupTool] '{asset.name}' is not a model/prefab asset, skipped.");
            return 0;
        }

        var instance = (GameObject)PrefabUtility.InstantiatePrefab(asset);
        int groups;
        try
        {
            groups = ProcessHierarchy(instance);
            if (groups > 0)
            {
                string dstPath = Path.Combine(
                    Path.GetDirectoryName(srcPath),
                    Path.GetFileNameWithoutExtension(srcPath) + "_LODs.prefab").Replace('\\', '/');
                PrefabUtility.SaveAsPrefabAsset(instance, dstPath);
                Debug.Log($"[LODGroupTool] saved {dstPath} ({groups} LODGroup(s)).", AssetDatabase.LoadAssetAtPath<GameObject>(dstPath));
            }
            else
            {
                Debug.LogWarning($"[LODGroupTool] no *_LOD children found in '{asset.name}', nothing saved.");
            }
        }
        finally
        {
            Object.DestroyImmediate(instance);
        }
        return groups;
    }

    static int ProcessHierarchy(GameObject root)
    {
        int groups = 0;
        foreach (Transform t in root.GetComponentsInChildren<Transform>(true))
        {
            // gather direct children by LOD index (indices may be sparse)
            var levels = new SortedDictionary<int, List<Renderer>>();
            foreach (Transform child in t)
            {
                Match m = LodRe.Match(child.name);
                if (!m.Success)
                    continue;
                int index = int.Parse(m.Groups[1].Value);
                if (!levels.TryGetValue(index, out List<Renderer> renderers))
                    levels[index] = renderers = new List<Renderer>();
                renderers.AddRange(child.GetComponentsInChildren<Renderer>(true));
            }
            if (levels.Count == 0)
                continue;

            LODGroup group = t.GetComponent<LODGroup>();
            if (group == null)
                group = Undo.AddComponent<LODGroup>(t.gameObject);
            else
                Undo.RecordObject(group, "Configure LODGroup");

            var lods = new LOD[levels.Count];
            int i = 0;
            foreach (KeyValuePair<int, List<Renderer>> level in levels)
            {
                float height = Mathf.Max(kBaseHeight * Mathf.Pow(kStepFactor, i), kMinHeight);
                lods[i] = new LOD(height, level.Value.ToArray());
                i++;
            }
            group.SetLODs(lods);
            group.RecalculateBounds();
            groups++;
        }
        return groups;
    }
}
