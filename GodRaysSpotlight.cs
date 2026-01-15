using UnityEngine;

/// <summary>
/// Procedurally builds a radial "god ray" cookie for a Spot Light and animates slight rotation/intensity.
/// Works in Built-in/URP/HDRP so long as cookies are enabled on the light.
/// Attach to a Light set to Spot.
/// </summary>
[DisallowMultipleComponent]
[RequireComponent(typeof(Light))]
public class GodRaysSpotlight : MonoBehaviour
{
    [Header("Cookie Shape")]
    [Tooltip("Number of bright streaks radiating from the center.")]
    [Range(3, 24)] public int rayCount = 6;

    [Tooltip("Random seed for reproducible streak layout.")]
    public int seed = 12345;

    [Tooltip("How sharp the rays are; higher = thinner, higher contrast.")]
    [Range(0.5f, 3f)] public float sharpness = 0.9f;

    [Tooltip("Soft falloff from center to edge.")]
    [Range(0.1f, 4f)] public float radialFalloff = 3f;

    [Tooltip("Texture resolution of the generated cookie.")]
    [Range(64, 512)] public int cookieResolution = 256;

    [Header("Animation")]
    [Tooltip("Degrees per second to spin the cookie around the spotlight axis.")]
    public float rotationSpeed = 0f;

    [Tooltip("Small flicker on top of the light intensity.")]
    public float intensityVariance = 0f;

    [Tooltip("How quickly the flicker changes.")]
    public float flickerSpeed = 0.5f;

    [Header("Spot Shaping")]
    [Tooltip("Base spot angle.")]
    public float baseSpotAngle = 25f;

    [Tooltip("Peak deviation of the spot angle.")]
    public float spotAngleVariance = 0f;

    [Tooltip("Smooths intensity/angle changes.")]
    [Range(0.01f, 1f)] public float smoothing = 0.35f;

    Light _light;
    Texture2D _cookie;
    float _intensityVel;
    float _angleVel;
    float _seed;

    void Awake()
    {
        _light = GetComponent<Light>();
        _seed = Random.value * 1000f;
        if (_light.type != LightType.Spot)
        {
            Debug.LogWarning($"{nameof(GodRaysSpotlight)} expects a Spot Light; current type is {_light.type}.");
        }
        BuildCookie();
    }

    void OnEnable()
    {
        if (_cookie == null) BuildCookie();
        _light.cookie = _cookie;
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
        // Spin the cookie for subtle motion.
        if (rotationSpeed != 0f)
            transform.Rotate(Vector3.forward, rotationSpeed * Time.deltaTime, Space.Self);

        float t = Time.time * flickerSpeed;
        float n = Mathf.PerlinNoise(_seed, t);

        float targetIntensity = _light.intensity + (n * 2f - 1f) * intensityVariance;
        float targetAngle = baseSpotAngle + (Mathf.PerlinNoise(t, _seed + 12.3f) * 2f - 1f) * spotAngleVariance;

        _light.intensity = Mathf.SmoothDamp(_light.intensity, Mathf.Max(0f, targetIntensity),
                                            ref _intensityVel, smoothing);
        _light.spotAngle = Mathf.SmoothDamp(_light.spotAngle, Mathf.Clamp(targetAngle, 1f, 179f),
                                            ref _angleVel, smoothing);
    }

    void BuildCookie()
    {
        var rnd = new System.Random(seed);
        _cookie = new Texture2D(cookieResolution, cookieResolution, TextureFormat.R8, false, true);
        _cookie.wrapMode = TextureWrapMode.Clamp;
        _cookie.filterMode = FilterMode.Bilinear;

        var pixels = new Color[cookieResolution * cookieResolution];
        Vector2 center = new Vector2(cookieResolution - 1, cookieResolution - 1) * 0.5f;
        float maxRadius = center.x;

        // Random ray directions with slight width variation.
        float[] rayAngles = new float[rayCount];
        for (int i = 0; i < rayCount; i++)
            rayAngles[i] = (float)rnd.NextDouble() * Mathf.PI * 2f;

        for (int y = 0; y < cookieResolution; y++)
        {
            for (int x = 0; x < cookieResolution; x++)
            {
                int idx = y * cookieResolution + x;
                Vector2 p = new Vector2(x, y);
                Vector2 dir = (p - center);
                float r = dir.magnitude / maxRadius;
                if (r > 1f) { pixels[idx] = Color.black; continue; }

                float angle = Mathf.Atan2(dir.y, dir.x);
                if (angle < 0f) angle += Mathf.PI * 2f;

                // Compute contribution from each ray (closest angular distance).
                float rayStrength = 0f;
                for (int i = 0; i < rayAngles.Length; i++)
                {
                    float a = Mathf.Abs(Mathf.DeltaAngle(Mathf.Rad2Deg * angle, Mathf.Rad2Deg * rayAngles[i])) * Mathf.Deg2Rad;
                    float width = Mathf.Lerp(0.05f, 0.12f, (float)rnd.NextDouble()) / sharpness;
                    float contrib = Mathf.Exp(-(a * a) / (2f * width * width));
                    rayStrength = Mathf.Max(rayStrength, contrib);
                }

                // Radial falloff from center outward.
                float falloff = Mathf.Pow(1f - r, radialFalloff);
                float value = Mathf.Clamp01(rayStrength * falloff);
                pixels[idx] = new Color(value, value, value, 1f);
            }
        }

        _cookie.SetPixels(pixels);
        _cookie.Apply();
    }
}
