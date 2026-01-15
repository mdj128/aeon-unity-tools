using UnityEngine;
using UnityEditor;
using System.IO;

public class ExportTexture2D
{
    [MenuItem("Tools/Export Selected Texture2D as PNG")]
    static void Export()
    {
        var tex = Selection.activeObject as Texture2D;
        if (!tex)
        {
            Debug.LogError("Select a Texture2D");
            return;
        }

        var path = EditorUtility.SaveFilePanel(
            "Export Texture",
            Application.dataPath,
            tex.name,
            "png"
        );

        if (string.IsNullOrEmpty(path)) return;

        ExportToPng(tex, path);
    }

    public static void ExportToPng(Texture2D tex, string absolutePath)
    {
        if (!tex)
        {
            Debug.LogError("Texture is null");
            return;
        }

        if (string.IsNullOrEmpty(absolutePath))
        {
            Debug.LogError("Output path is empty");
            return;
        }

        File.WriteAllBytes(absolutePath, tex.EncodeToPNG());
        AssetDatabase.Refresh();
    }
}
