using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

public static class GlbMaterialTexturePostProcess
{
    private const string MenuPath = "Tools/Process Selected GLB";

    [MenuItem(MenuPath)]
    private static void ProcessSelectedGlb()
    {
        var selected = Selection.activeObject;
        if (selected == null)
        {
            Debug.LogError("Select a .glb asset in the Project window.");
            return;
        }

        var glbPath = AssetDatabase.GetAssetPath(selected);
        if (string.IsNullOrEmpty(glbPath) || Path.GetExtension(glbPath).ToLowerInvariant() != ".glb")
        {
            Debug.LogError("Selected asset is not a .glb file.");
            return;
        }

        var assets = AssetDatabase.LoadAllAssetsAtPath(glbPath);
        var material = assets.OfType<Material>().FirstOrDefault();
        if (material == null)
        {
            Debug.LogError("No material found in the selected .glb.");
            return;
        }

        var textures = GetTextures(assets);
        if (textures.Count == 0)
        {
            Debug.LogError("No Texture2D found in the selected .glb.");
            return;
        }

        foreach (var tex in textures)
        {
            EnsureTextureReadable(tex);
        }

        var glbName = Path.GetFileNameWithoutExtension(glbPath);
        var folder = Path.GetDirectoryName(glbPath) ?? "Assets";
        var materialsFolder = EnsureSubfolder(folder, "Materials");
        var texturesFolder = EnsureSubfolder(folder, "Textures");

        var materialAssetPath = NormalizeAssetPath(Path.Combine(materialsFolder, $"M_{glbName}.mat"));
        if (AssetDatabase.LoadAssetAtPath<Material>(materialAssetPath) != null)
        {
            AssetDatabase.DeleteAsset(materialAssetPath);
        }

        var materialCopy = new Material(material) { name = $"M_{glbName}" };
        var urpLit = Shader.Find("Universal Render Pipeline/Lit");
        if (urpLit != null)
        {
            materialCopy.shader = urpLit;
            if (materialCopy.HasProperty("_Smoothness"))
            {
                materialCopy.SetFloat("_Smoothness", 0f);
            }
        }
        else
        {
            Debug.LogWarning("URP/Lit shader not found. Material shader unchanged.");
        }
        AssetDatabase.CreateAsset(materialCopy, materialAssetPath);

        var exportedPngPaths = new string[textures.Count];
        for (var i = 0; i < textures.Count; i++)
        {
            var sourceTexture = textures[i];
            var readableCopy = GetReadableCopy(sourceTexture);
            readableCopy.name = $"T_{glbName}_{i + 1}";

            var pngAssetPath = NormalizeAssetPath(Path.Combine(texturesFolder, $"T_{glbName}_{i + 1}.png"));
            var absolutePngPath = ToAbsolutePath(pngAssetPath);

            ExportTexture2D.ExportToPng(readableCopy, absolutePngPath);
            AssetDatabase.ImportAsset(pngAssetPath, ImportAssetOptions.ForceUpdate);
            exportedPngPaths[i] = pngAssetPath;
        }

        var preferredTexture = GetPreferredTexture(textures);
        var preferredIndex = textures.IndexOf(preferredTexture);
        if (preferredIndex < 0) preferredIndex = 0;

        var preferredPngPath = exportedPngPaths[preferredIndex];
        var pngTexture = AssetDatabase.LoadAssetAtPath<Texture2D>(preferredPngPath);
        if (pngTexture == null)
        {
            Debug.LogError("Failed to import the exported PNG texture.");
            return;
        }

        SetAlbedoTexture(materialCopy, pngTexture);
        EditorUtility.SetDirty(materialCopy);
        AssetDatabase.SaveAssets();

        Debug.Log($"Processed GLB. Created {materialAssetPath} and {exportedPngPaths.Length} texture(s).");
    }

    [MenuItem(MenuPath, true)]
    private static bool ValidateProcessSelectedGlb()
    {
        var selected = Selection.activeObject;
        if (selected == null) return false;
        var path = AssetDatabase.GetAssetPath(selected);
        return !string.IsNullOrEmpty(path) && Path.GetExtension(path).ToLowerInvariant() == ".glb";
    }

    private static System.Collections.Generic.List<Texture2D> GetTextures(Object[] assets)
    {
        return assets
            .OfType<Texture2D>()
            .Where(t => t != null)
            .OrderBy(t => t.name)
            .ToList();
    }

    private static Texture2D GetPreferredTexture(System.Collections.Generic.List<Texture2D> textures)
    {
        if (textures == null || textures.Count == 0) return null;
        if (textures.Count == 1) return textures[0];

        var image0 = textures.FirstOrDefault(t => t.name == "Image_0");
        if (image0 != null) return image0;

        return textures[0];
    }

    private static void SetAlbedoTexture(Material material, Texture2D texture)
    {
        if (material == null || texture == null) return;

        if (material.HasProperty("_BaseMap"))
        {
            material.SetTexture("_BaseMap", texture);
            return;
        }

        if (material.HasProperty("_MainTex"))
        {
            material.SetTexture("_MainTex", texture);
        }
    }


    private static void EnsureTextureReadable(Texture2D texture)
    {
        var texturePath = AssetDatabase.GetAssetPath(texture);
        if (string.IsNullOrEmpty(texturePath)) return;

        var importer = AssetImporter.GetAtPath(texturePath) as TextureImporter;
        if (importer == null)
        {
            Debug.LogWarning($"Could not find TextureImporter for {texturePath}. Will use a readable copy instead.");
            return;
        }

        if (!importer.isReadable)
        {
            importer.isReadable = true;
            importer.SaveAndReimport();
        }
    }

    private static Texture2D GetReadableCopy(Texture2D source)
    {
        if (source == null) return null;
        if (source.isReadable) return source;

        var rt = RenderTexture.GetTemporary(source.width, source.height, 0, RenderTextureFormat.ARGB32);
        var previous = RenderTexture.active;

        Graphics.Blit(source, rt);
        RenderTexture.active = rt;

        var readable = new Texture2D(source.width, source.height, TextureFormat.RGBA32, false);
        readable.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0);
        readable.Apply();

        RenderTexture.active = previous;
        RenderTexture.ReleaseTemporary(rt);
        return readable;
    }

    private static string NormalizeAssetPath(string path)
    {
        return path.Replace("\\", "/");
    }

    private static string EnsureSubfolder(string parentFolder, string subfolderName)
    {
        var normalizedParent = NormalizeAssetPath(parentFolder);
        var target = NormalizeAssetPath(Path.Combine(normalizedParent, subfolderName));
        if (!AssetDatabase.IsValidFolder(target))
        {
            AssetDatabase.CreateFolder(normalizedParent, subfolderName);
        }

        return target;
    }

    private static string ToAbsolutePath(string assetPath)
    {
        var projectRoot = Directory.GetParent(Application.dataPath).FullName;
        return Path.GetFullPath(Path.Combine(projectRoot, assetPath));
    }
}
