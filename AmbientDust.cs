using UnityEngine;

/// <summary>
/// Presets a soft, slow-moving dust mote particle system for indoor sunlight shafts.
/// Add to a GameObject with a ParticleSystem; it will configure modules to a warm, subtle ambience.
/// </summary>
[DisallowMultipleComponent]
[RequireComponent(typeof(ParticleSystem))]
public class AmbientDust : MonoBehaviour
{
    [Header("Volume")]
    [Tooltip("Box size of the dust volume (world space).")]
    public Vector3 boxSize = new Vector3(8f, 3f, 8f);

    [Header("Emission & Lifetime")]
    [Tooltip("Particles per second.")]
    public float emissionRate = 20f; // suggested range 10–30

    [Tooltip("Seconds each mote lives.")]
    public Vector2 lifetime = new Vector2(8f, 15f);

    [Tooltip("Max particles alive at once.")]
    public int maxParticles = 300; // suggested range 200–400

    [Header("Motion")]
    [Tooltip("Start speed range (almost still).")]
    public Vector2 startSpeed = new Vector2(0f, 0.02f);

    [Tooltip("Optional gentle upward drift (y-axis) in world space.")]
    public float upwardDrift = 0.02f;

    [Header("Appearance")]
    [Tooltip("Particle size range.")]
    public Vector2 startSize = new Vector2(0.02f, 0.05f);

    [Tooltip("Alpha range for subtle visibility.")]
    public Vector2 startAlpha = new Vector2(0.05f, 0.1f);

    [Tooltip("Base color (alpha is taken from startAlpha).")]
    public Color baseColor = Color.white;

    [Header("Noise Breakup")]
    public bool enableNoise = true;
    [Tooltip("Noise strength (adds gentle wandering).")]
    public Vector2 noiseStrength = new Vector2(0.1f, 0.3f);
    [Tooltip("Noise frequency (lower = broader sway).")]
    public float noiseFrequency = 0.6f; // suggested 0.3–1
    [Tooltip("Noise scroll speed (movement over time).")]
    public float noiseScrollSpeed = 0.15f;

    [Header("Renderer")]
    [Tooltip("Assign a soft particle material; left empty uses the default particle material.")]
    public Material particleMaterialOverride;

    [Tooltip("Force QualitySettings.softParticles ON (project-wide).")]
    public bool forceSoftParticles = true;

    [Header("Behavior")]
    [Tooltip("Reapply preset when component is enabled.")]
    public bool applyOnEnable = true;

    ParticleSystem _ps;
    Material _autoMaterial;
    Texture2D _autoTexture;

    void Reset()
    {
        ApplyPreset();
    }

    void OnValidate()
    {
        // Keep ranges sensible
        lifetime.x = Mathf.Max(0.1f, Mathf.Min(lifetime.x, lifetime.y));
        lifetime.y = Mathf.Max(lifetime.x, lifetime.y);
        startSpeed.x = Mathf.Max(0f, Mathf.Min(startSpeed.x, startSpeed.y));
        startSpeed.y = Mathf.Max(startSpeed.x, startSpeed.y);
        startSize.x = Mathf.Max(0.001f, Mathf.Min(startSize.x, startSize.y));
        startSize.y = Mathf.Max(startSize.x, startSize.y);
        startAlpha.x = Mathf.Clamp01(startAlpha.x);
        startAlpha.y = Mathf.Clamp01(Mathf.Max(startAlpha.x, startAlpha.y));
        noiseStrength.x = Mathf.Max(0f, Mathf.Min(noiseStrength.x, noiseStrength.y));
        noiseStrength.y = Mathf.Max(noiseStrength.x, noiseStrength.y);

        if (!Application.isPlaying)
            ApplyPreset();
    }

    void Awake()
    {
        _ps = GetComponent<ParticleSystem>();
        if (applyOnEnable)
            ApplyPreset();
    }

    void OnEnable()
    {
        if (applyOnEnable)
            ApplyPreset();
    }

    public void ApplyPreset()
    {
        if (_ps == null) _ps = GetComponent<ParticleSystem>();
        if (_ps == null) return;

        var main = _ps.main;
        main.simulationSpace = ParticleSystemSimulationSpace.World;
        main.maxParticles = maxParticles;
        main.gravityModifier = 0f;
        main.startLifetime = new ParticleSystem.MinMaxCurve(lifetime.x, lifetime.y);
        main.startSpeed = new ParticleSystem.MinMaxCurve(startSpeed.x, startSpeed.y);
        main.startSize = new ParticleSystem.MinMaxCurve(startSize.x, startSize.y);
        main.startColor = new ParticleSystem.MinMaxGradient(
            new Color(baseColor.r, baseColor.g, baseColor.b, startAlpha.x),
            new Color(baseColor.r, baseColor.g, baseColor.b, startAlpha.y));
        main.startRotation = 0f;
        main.startRotation3D = false;
        main.simulationSpeed = 1f;

        // Emission
        var emission = _ps.emission;
        emission.rateOverTime = emissionRate;
        emission.enabled = true;

        // Shape
        var shape = _ps.shape;
        shape.enabled = true;
        shape.shapeType = ParticleSystemShapeType.Box;
        shape.scale = boxSize;
        shape.position = Vector3.zero;

        // Velocity (gentle upward drift)
        var vel = _ps.velocityOverLifetime;
        vel.enabled = Mathf.Abs(upwardDrift) > 0.0001f;
        vel.space = ParticleSystemSimulationSpace.World;
        vel.y = upwardDrift;

        // Noise for gentle wandering
        var noise = _ps.noise;
        noise.enabled = enableNoise;
        if (enableNoise)
        {
            noise.strength = new ParticleSystem.MinMaxCurve(noiseStrength.x, noiseStrength.y);
            noise.frequency = noiseFrequency;
            noise.scrollSpeed = noiseScrollSpeed;
            noise.damping = true;
            noise.quality = ParticleSystemNoiseQuality.High;
        }

        // Renderer setup
        var renderer = _ps.GetComponent<ParticleSystemRenderer>();
        renderer.renderMode = ParticleSystemRenderMode.Billboard;
        renderer.cameraVelocityScale = 0f;
        renderer.velocityScale = 0f;
        renderer.normalDirection = -1f;

        // Assign a soft, round particle texture/material if none supplied.
        if (particleMaterialOverride != null)
        {
            renderer.material = particleMaterialOverride;
        }
        else
        {
            if (_autoMaterial == null)
            {
                Shader shader = Shader.Find("Particles/Standard Unlit");
                _autoMaterial = new Material(shader);
                _autoMaterial.renderQueue = 3000; // Transparent
                _autoTexture = GenerateSoftCircleTexture(64);
                _autoMaterial.SetTexture("_MainTex", _autoTexture);
                _autoMaterial.EnableKeyword("_SOFTPARTICLES_ON");
                _autoMaterial.SetFloat("_SoftParticlesEnabled", 1f);
                _autoMaterial.SetFloat("_ColorMode", 0f); // Multiply
                _autoMaterial.SetColor("_Color", Color.white);
            }
            renderer.material = _autoMaterial;
        }

        if (forceSoftParticles)
            QualitySettings.softParticles = true;

        // Make sure system is playing in edit and play mode after changes.
        if (!Application.isPlaying)
            _ps.Simulate(0f, true, true, true);
        _ps.Play();
    }

    void OnDestroy()
    {
        if (_autoMaterial != null)
        {
            Destroy(_autoMaterial);
            _autoMaterial = null;
        }
        if (_autoTexture != null)
        {
            Destroy(_autoTexture);
            _autoTexture = null;
        }
    }

    Texture2D GenerateSoftCircleTexture(int size)
    {
        var tex = new Texture2D(size, size, TextureFormat.RGBA32, false, true);
        tex.wrapMode = TextureWrapMode.Clamp;
        tex.filterMode = FilterMode.Bilinear;

        var pixels = new Color[size * size];
        float half = (size - 1) * 0.5f;
        float maxR = half;
        for (int y = 0; y < size; y++)
        {
            for (int x = 0; x < size; x++)
            {
                int idx = y * size + x;
                float dx = x - half;
                float dy = y - half;
                float r = Mathf.Sqrt(dx * dx + dy * dy) / maxR;
                float alpha = Mathf.Clamp01(1f - Mathf.Pow(r, 1.8f)); // smooth falloff
                pixels[idx] = new Color(1f, 1f, 1f, alpha);
            }
        }
        tex.SetPixels(pixels);
        tex.Apply();
        return tex;
    }
}
