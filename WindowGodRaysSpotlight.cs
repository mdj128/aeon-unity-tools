using UnityEngine;

/// <summary>
/// Generates a straight, window-like god-ray cookie for a Spot Light.
/// Produces parallel soft beams (no radial spiral) with subtle animated breakup.
/// Attach to a Spot Light and aim it through your window toward the interior.
/// </summary>
[DisallowMultipleComponent]
[RequireComponent(typeof(Light))]
public class WindowGodRaysSpotlight : MonoBehaviour
{
    [Header("Beam Layout")]
    [Tooltip("Number of main beams across the light cone.")]
    [Range(1, 12)] public int beamCount = 5;

    [Tooltip("Beam thickness; larger values give wider shafts.")]
    [Range(0.01f, 0.5f)] public float beamWidth = 0.18f;

    [Tooltip("Softness of beam edges; higher = softer edges.")]
    [Range(0.1f, 2f)] public float beamSoftness = 0.8f;

    [Tooltip("Random offset of beam centers to avoid perfect spacing.")]
    [Range(0f, 0.4f)] public float beamJitter = 0.12f;

    [Tooltip("Rotate the beam pattern (degrees) to align with window direction.")]
    [Range(-90f, 90f)] public float beamAngle = 0f;

    [Header("Noise Breakup")]
    [Tooltip("Strength of small-scale noise that breaks up the beams.")]
    [Range(0f, 1f)] public float noiseStrength = 0.45f;

    [Tooltip("Scale of the noise; higher = finer detail.")]
    [Range(1f, 12f)] public float noiseScale = 5f;

    [Tooltip("Animate the noise for a gentle dust shimmer.")]
    public bool animateNoise = true;

    [Tooltip("Units per second the noise scrolls downward (positive = down).")]
    public float noiseFlowSpeed = 0.35f;

    [Tooltip("Seconds between cookie refreshes when animating.")]
    [Range(0.05f, 0.5f)] public float updateInterval = 0.15f;

    [Header("Falloff")]
    [Tooltip("How quickly brightness drops toward cone edges.")]
    [Range(0.5f, 5f)] public float radialFalloff = 2.5f;

    [Tooltip("Base brightness of the rays.")]
    [Range(0.2f, 1f)] public float baseBrightness = 0.85f;

    [Tooltip("Texture resolution of the generated cookie.")]
    [Range(64, 512)] public int cookieResolution = 256;

    Light _light;
    Texture2D _cookie;
    Color[] _pixels;
    float _lastUpdateTime;
    Vector2 _noiseOffset;

    void Awake()
    {
        _light = GetComponent<Light>();
        if (_light.type != LightType.Spot)
            Debug.LogWarning($"{nameof(WindowGodRaysSpotlight)} expects a Spot Light; current type is {_light.type}.");

        _pixels = new Color[cookieResolution * cookieResolution];
        BuildCookie(force: true);
    }

    void OnEnable()
    {
        if (_cookie == null) BuildCookie(force: true);
        _light.cookie = _cookie;
        _lastUpdateTime = Time.time;
    }

    void OnDisable()
    {
        if (_light != null && _light.cookie == _cookie) _light.cookie = null;
    }

    void OnDestroy()
    {
        if (_cookie != null)
        {
            Destroy(_cookie);
            _cookie = null;
        }
    }

    void Update()
    {
        if (!animateNoise) return;
        if (Time.time - _lastUpdateTime < updateInterval) return;

        _noiseOffset.y += noiseFlowSpeed * updateInterval;
        BuildCookie(force: false);
        _lastUpdateTime = Time.time;
    }

    void BuildCookie(bool force)
    {
        if (_cookie == null)
        {
            _cookie = new Texture2D(cookieResolution, cookieResolution, TextureFormat.R8, false, true);
            _cookie.wrapMode = TextureWrapMode.Clamp;
            _cookie.filterMode = FilterMode.Bilinear;
        }

        // Precompute beam centers with jitter.
        float[] centers = new float[beamCount];
        float spacing = 1f / Mathf.Max(1, beamCount);
        for (int i = 0; i < beamCount; i++)
        {
            float basePos = spacing * (i + 0.5f);
            float jitter = (Random.value * 2f - 1f) * beamJitter * spacing;
            centers[i] = Mathf.Clamp01(basePos + jitter);
        }

        float angleRad = beamAngle * Mathf.Deg2Rad;
        float cosA = Mathf.Cos(angleRad);
        float sinA = Mathf.Sin(angleRad);
        float invRes = 1f / (cookieResolution - 1);
        float sigma = beamWidth * beamWidth * beamSoftness;

        for (int y = 0; y < cookieResolution; y++)
        {
            for (int x = 0; x < cookieResolution; x++)
            {
                int idx = y * cookieResolution + x;

                // Normalized coordinates centered at (0,0).
                float u = (x * invRes - 0.5f) * 2f;
                float v = (y * invRes - 0.5f) * 2f;

                // Rotate by beamAngle so beams can be aligned to the window.
                float rx = u * cosA - v * sinA;
                float ry = u * sinA + v * cosA;

                // Convert back to 0..1 for beam evaluation.
                float bu = rx * 0.5f + 0.5f;
                float bv = ry * 0.5f + 0.5f;

                // Beam contribution: distance to nearest center along X (bu).
                float beamStrength = 0f;
                for (int i = 0; i < centers.Length; i++)
                {
                    float dist = Mathf.Abs(bu - centers[i]);
                    float contrib = Mathf.Exp(-(dist * dist) / Mathf.Max(1e-5f, sigma));
                    beamStrength = Mathf.Max(beamStrength, contrib);
                }

                // Radial falloff to keep edges dark and avoid square cookie artifacts.
                float r = Mathf.Sqrt(u * u + v * v);
                float vignette = Mathf.Clamp01(Mathf.Pow(1f - r, radialFalloff));

                // Noise breakup.
                float n = Mathf.PerlinNoise((bu + _noiseOffset.x) * noiseScale,
                                            (bv + _noiseOffset.y) * noiseScale);
                float noiseMask = Mathf.Lerp(1f - noiseStrength, 1f, n);

                float value = baseBrightness * beamStrength * vignette * noiseMask;
                value = Mathf.Clamp01(value);
                _pixels[idx] = new Color(value, value, value, 1f);
            }
        }

        _cookie.SetPixels(_pixels);
        _cookie.Apply();
        _light.cookie = _cookie;
    }
}
