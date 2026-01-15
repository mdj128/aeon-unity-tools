using UnityEngine;

[RequireComponent(typeof(ParticleSystem))]
public class SnowfallEffect : MonoBehaviour
{
    [Header("Emission")]
    [Tooltip("Particles spawned per second.")]
    [Min(0f)] public float emissionRate = 200f;

    [Header("Area")]
    [Tooltip("Width/Depth of the snowfall spawn box. Height is set automatically.")]
    public Vector2 spawnArea = new Vector2(20f, 20f);
    [Tooltip("How far above the scene flakes are spawned.")]
    public float spawnHeight = 15f;

    [Header("Flake Appearance")]
    public Vector2 sizeRange = new Vector2(0.05f, 0.12f);
    public Vector2 lifetimeRange = new Vector2(6f, 9f);
    public Color flakeColor = Color.white;

    [Header("Motion")]
    [Tooltip("Downward speed in meters per second.")]
    public float fallSpeed = 2.5f;
    [Tooltip("Horizontal wind direction and strength in world space.")]
    public Vector3 wind = new Vector3(0.75f, 0f, 0.35f);
    [Tooltip("Random turbulence added to each particle.")]
    public float turbulence = 0.5f;

    ParticleSystem _ps;

    void Awake()
    {
        EnsureConfigured();
    }

    void OnValidate()
    {
        EnsureConfigured();
    }

    void EnsureConfigured()
    {
        if (_ps == null) _ps = GetComponent<ParticleSystem>();
        if (_ps == null) return;

        var main = _ps.main;
        main.loop = true;
        main.simulationSpace = ParticleSystemSimulationSpace.World;
        main.startSpeed = 0f; // rely on velocity over lifetime for motion direction
        main.startColor = flakeColor;
        main.startSize = new ParticleSystem.MinMaxCurve(sizeRange.x, sizeRange.y);
        main.startLifetime = new ParticleSystem.MinMaxCurve(lifetimeRange.x, lifetimeRange.y);
        main.gravityModifier = 0f; // controlled by velocity over lifetime

        var emission = _ps.emission;
        emission.rateOverTime = emissionRate;

        var shape = _ps.shape;
        shape.shapeType = ParticleSystemShapeType.Box;
        shape.scale = new Vector3(spawnArea.x, 0.1f, spawnArea.y);
        shape.position = new Vector3(0f, spawnHeight, 0f);
        shape.rotation = Vector3.zero;

        var velocity = _ps.velocityOverLifetime;
        velocity.enabled = true;
        velocity.space = ParticleSystemSimulationSpace.World;
        // Use the same curve mode for all axes to avoid Unity warnings.
        var yCurve = new ParticleSystem.MinMaxCurve(-Mathf.Abs(fallSpeed), -Mathf.Abs(fallSpeed));
        var xCurve = new ParticleSystem.MinMaxCurve(wind.x - turbulence, wind.x + turbulence);
        var zCurve = new ParticleSystem.MinMaxCurve(wind.z - turbulence, wind.z + turbulence);
        velocity.x = xCurve;
        velocity.y = yCurve;
        velocity.z = zCurve;

        var force = _ps.forceOverLifetime;
        force.enabled = false; // reserved for future tweaks

        var noise = _ps.noise;
        noise.enabled = true;
        noise.strength = turbulence;
        noise.frequency = 0.5f;
        noise.scrollSpeed = 0.3f;
        noise.damping = true;

        var collision = _ps.collision;
        collision.enabled = false; // enable if you want flakes to hit colliders

        var renderer = _ps.GetComponent<ParticleSystemRenderer>();
        renderer.renderMode = ParticleSystemRenderMode.Billboard;
        renderer.material = renderer.material; // keep existing material; assign a flake texture if desired
    }

    void OnDrawGizmosSelected()
    {
        Gizmos.color = new Color(0.8f, 0.9f, 1f, 0.35f);
        var center = transform.position + new Vector3(0f, spawnHeight, 0f);
        Gizmos.matrix = Matrix4x4.TRS(center, Quaternion.identity, new Vector3(spawnArea.x, 0.1f, spawnArea.y));
        Gizmos.DrawCube(Vector3.zero, Vector3.one);
    }
}
