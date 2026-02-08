using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Events;
using UnityEngine.UI;

public class CharacterColorPaletteBinder : MonoBehaviour
{
    public enum TargetOperation
    {
        SetColor = 0,
        SetBaseMapTexture = 1,
        SetColorAndBaseMapTexture = 2
    }

    [Serializable]
    public class ColorButtonBinding
    {
        public Button button;
        public Color color = Color.white;
        public Texture2D baseMapTexture;

        [NonSerialized] public UnityAction cachedAction;
    }

    [Serializable]
    public class RendererColorTarget
    {
        public string label = "Hair";
        public Renderer renderer;
        [Min(0)] public int materialIndex = 0;
        public TargetOperation operation = TargetOperation.SetColor;
        public string preferredColorProperty = "_BaseColor";
        public string preferredTextureProperty = "_BaseMap";
    }

    [Header("What to recolor")]
    [SerializeField] private List<RendererColorTarget> targets = new List<RendererColorTarget>();

    [Header("Palette Buttons")]
    [SerializeField] private List<ColorButtonBinding> paletteButtons = new List<ColorButtonBinding>();

    [Header("Startup")]
    [SerializeField] private bool applyDefaultColorOnStart = true;
    [SerializeField] private int defaultColorIndex = 0;

    private void Start()
    {
        if (!applyDefaultColorOnStart)
        {
            return;
        }

        ApplyColorByIndex(defaultColorIndex);
    }

    private void OnEnable()
    {
        RegisterButtonCallbacks();
    }

    private void OnDisable()
    {
        UnregisterButtonCallbacks();
    }

    public void ApplyColorByIndex(int colorIndex)
    {
        if (colorIndex < 0 || colorIndex >= paletteButtons.Count)
        {
            Debug.LogWarning($"{nameof(CharacterColorPaletteBinder)}: Color index {colorIndex} is out of range.", this);
            return;
        }

        ApplySelection(paletteButtons[colorIndex]);
    }

    private void ApplySelection(ColorButtonBinding binding)
    {
        for (int i = 0; i < targets.Count; i++)
        {
            RendererColorTarget target = targets[i];
            if (target == null || target.renderer == null)
            {
                continue;
            }

            Material[] materials = target.renderer.materials;
            if (materials == null || materials.Length == 0)
            {
                Debug.LogWarning(
                    $"{nameof(CharacterColorPaletteBinder)}: Renderer '{target.label}' has no materials.",
                    target.renderer);
                continue;
            }

            int resolvedMaterialIndex = target.materialIndex;
            if (resolvedMaterialIndex < 0 || resolvedMaterialIndex >= materials.Length)
            {
                if (materials.Length == 1)
                {
                    resolvedMaterialIndex = 0;
                }
                else
                {
                    Debug.LogWarning(
                        $"{nameof(CharacterColorPaletteBinder)}: Material index {target.materialIndex} is out of range for '{target.label}'.",
                        target.renderer);
                    continue;
                }
            }

            Material material = materials[resolvedMaterialIndex];
            ApplyToMaterial(material, binding, target, target.renderer);
        }
    }

    private void ApplyToMaterial(Material material, ColorButtonBinding binding, RendererColorTarget target, Renderer rendererContext)
    {
        bool wantsColor = target.operation == TargetOperation.SetColor ||
                          target.operation == TargetOperation.SetColorAndBaseMapTexture;
        bool wantsTexture = target.operation == TargetOperation.SetBaseMapTexture ||
                            target.operation == TargetOperation.SetColorAndBaseMapTexture;

        if (wantsColor)
        {
            string colorProperty = ResolveColorProperty(material, target.preferredColorProperty);
            if (string.IsNullOrEmpty(colorProperty))
            {
                Debug.LogWarning(
                    $"{nameof(CharacterColorPaletteBinder)}: No color property found on material '{material.name}' for '{target.label}'.",
                    rendererContext);
            }
            else
            {
                SetMaterialColorKeepingAlpha(material, colorProperty, binding.color);

                // Some shaders use _Color, others use _BaseColor. Updating both when present keeps this generic.
                if (colorProperty != "_BaseColor" && material.HasProperty("_BaseColor"))
                {
                    SetMaterialColorKeepingAlpha(material, "_BaseColor", binding.color);
                }

                if (colorProperty != "_Color" && material.HasProperty("_Color"))
                {
                    SetMaterialColorKeepingAlpha(material, "_Color", binding.color);
                }
            }
        }

        if (!wantsTexture)
        {
            return;
        }

        if (binding.baseMapTexture == null)
        {
            Debug.LogWarning(
                $"{nameof(CharacterColorPaletteBinder)}: Button for '{target.label}' has no base map texture assigned.",
                rendererContext);
            return;
        }

        string textureProperty = ResolveTextureProperty(material, target.preferredTextureProperty);
        if (string.IsNullOrEmpty(textureProperty))
        {
            Debug.LogWarning(
                $"{nameof(CharacterColorPaletteBinder)}: No texture property found on material '{material.name}' for '{target.label}'.",
                rendererContext);
            return;
        }

        material.SetTexture(textureProperty, binding.baseMapTexture);
    }

    private void RegisterButtonCallbacks()
    {
        for (int i = 0; i < paletteButtons.Count; i++)
        {
            ColorButtonBinding binding = paletteButtons[i];
            if (binding == null || binding.button == null)
            {
                continue;
            }

            int index = i;
            if (binding.cachedAction == null)
            {
                binding.cachedAction = () => ApplyColorByIndex(index);
            }

            binding.button.onClick.AddListener(binding.cachedAction);
        }
    }

    private void UnregisterButtonCallbacks()
    {
        for (int i = 0; i < paletteButtons.Count; i++)
        {
            ColorButtonBinding binding = paletteButtons[i];
            if (binding == null || binding.button == null || binding.cachedAction == null)
            {
                continue;
            }

            binding.button.onClick.RemoveListener(binding.cachedAction);
        }
    }

    private static string ResolveColorProperty(Material material, string preferredProperty)
    {
        if (!string.IsNullOrEmpty(preferredProperty) && material.HasProperty(preferredProperty))
        {
            return preferredProperty;
        }

        if (material.HasProperty("_Color"))
        {
            return "_Color";
        }

        if (material.HasProperty("_BaseColor"))
        {
            return "_BaseColor";
        }

        return null;
    }

    private static string ResolveTextureProperty(Material material, string preferredProperty)
    {
        if (!string.IsNullOrEmpty(preferredProperty) && material.HasProperty(preferredProperty))
        {
            return preferredProperty;
        }

        if (material.HasProperty("_BaseMap"))
        {
            return "_BaseMap";
        }

        if (material.HasProperty("_MainTex"))
        {
            return "_MainTex";
        }

        return null;
    }

    private static void SetMaterialColorKeepingAlpha(Material material, string propertyName, Color sourceColor)
    {
        Color current = material.GetColor(propertyName);
        current.r = sourceColor.r;
        current.g = sourceColor.g;
        current.b = sourceColor.b;
        material.SetColor(propertyName, current);
    }
}
