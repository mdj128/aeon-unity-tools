using UnityEngine;

/// <summary>
/// Adds subtle, physically‑plausible flicker to a point/spot light to mimic fire.
/// Attach to the same GameObject as the Light component.
/// </summary>
[DisallowMultipleComponent]
[RequireComponent(typeof(Light))]
public class FireLightFlicker : MonoBehaviour
{
    [Header("Intensity")]
    [Tooltip("Average light intensity when the flame is steady.")]
    public float baseIntensity = 2.5f;

    [Tooltip("Peak deviation above/below the base intensity.")]
    public float intensityVariance = 0.8f;

    [Header("Range")]
    [Tooltip("Average light range.")]
    public float baseRange = 8f;

    [Tooltip("Peak deviation above/below the base range.")]
    public float rangeVariance = 1.2f;

    [Header("Color")]
    [Tooltip("Core flame color (orange).")]
    public Color baseColor = new Color(1f, 0.55f, 0.25f);

    [Tooltip("Hot spot color the flame flashes toward (yellow/white).")]
    public Color emberColor = new Color(1f, 0.78f, 0.45f);

    [Tooltip("How strongly the color shifts toward the ember color.")]
    [Range(0f, 1f)]
    public float colorVariance = 0.35f;

    [Header("Noise")]
    [Tooltip("Overall speed of the flicker. Higher = faster flicker.")]
    public float flickerSpeed = 2.5f;

    [Tooltip("Smooths sudden changes. Higher values = smoother flicker.")]
    [Range(0.01f, 1f)]
    public float smoothing = 0.18f;

    Light _light;
    float _seed;
    float _intensityVelocity;
    float _rangeVelocity;

    void Awake()
    {
        _light = GetComponent<Light>();
        _seed = Random.value * 1000f; // ensures each light has different flicker
    }

    void Update()
    {
        float t = Time.time * flickerSpeed;

        // Two different noise streams so intensity and range don't sync perfectly.
        float n1 = Mathf.PerlinNoise(_seed, t);
        float n2 = Mathf.PerlinNoise(t, _seed + 13.37f);
        float n3 = Mathf.PerlinNoise(_seed + 37.42f, t + 7.1f); // color

        // Map noise (0..1) to signed offsets (-1..1)
        float intensityTarget = baseIntensity + (n1 * 2f - 1f) * intensityVariance;
        float rangeTarget = baseRange + (n2 * 2f - 1f) * rangeVariance;

        // Smooth damp for softer movement and to avoid harsh jumps.
        _light.intensity = Mathf.SmoothDamp(_light.intensity, Mathf.Max(0f, intensityTarget),
                                            ref _intensityVelocity, smoothing);
        _light.range = Mathf.SmoothDamp(_light.range, Mathf.Max(0f, rangeTarget),
                                        ref _rangeVelocity, smoothing);

        // Color lerp toward occasional hot flashes.
        float colorT = Mathf.Clamp01(n3 * colorVariance);
        _light.color = Color.Lerp(baseColor, emberColor, colorT);
    }
}
