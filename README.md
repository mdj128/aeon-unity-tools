# Aeon Unity Tools

Small, one-off Unity helpers (MonoBehaviours + editor utilities) for common scene polish and workflow tasks.

## What’s here

### Lighting & atmosphere
- `FireLightFlicker.cs`: Adds a natural flicker to point/spot lights (intensity, range, color).
- `GodRaysSpotlight.cs`: Procedurally generates a radial spotlight cookie and animates subtle rotation/flicker.
- `WindowGodRaysSpotlight.cs`: Generates straight, window-like beam cookies with animated noise breakup.

### Particles & ambience
- `AmbientDust.cs`: Preset-style particle system for indoor dust motes (soft particles + gentle drift).
- `SnowfallEffect.cs`: Configures a snowfall particle system with wind/turbulence.
- `ButterflyFlutter.cs`: Wandering/bobbing motion with optional wing flap animation for a butterfly.

### Audio
- `BackgroundMusic.cs`: Drop-in music player that configures an `AudioSource` and optionally auto-plays.

### NPCs & camera helpers
- `NPCHeadLookAt.cs`: Humanoid IK head/eyes look-at toward player or explicit target.
- `NPCWaypointRoamer.cs`: NavMeshAgent waypoint roaming with wait times + optional animator params.
- `LookAtTarget.cs`: Always-orient toward a target, with optional axis locks (Cinemachine sample namespace).

### Editor utilities
- `TexturePngConverter.cs`: Menu item to export a selected `Texture2D` as PNG.
- `GlbMaterialTexturePostProcess.cs`: Menu item to process a selected `.glb` asset, export textures, and create a URP/Lit material.

## Notes
- Most scripts are “drop-in”: add the component to a GameObject and tweak inspector fields.
- Editor utilities live under the Unity menu `Tools/` and operate on the current Project selection.
