using UnityEngine;

public class ButterflyFlutter : MonoBehaviour
{
    [Header("Space")]
    [Tooltip("Move relative to the parent transform instead of world space.")]
    public bool useLocalSpace = true;

    [Header("Wander Area")]
    [Min(0f)] public float radius = 1.5f;
    [Min(0f)] public float verticalRange = 0.6f;
    [Min(0.1f)] public float repositionInterval = 2f;
    [Min(0f)] public float maxSpeed = 2f;
    [Min(0.01f)] public float smoothTime = 0.35f;

    [Header("Body Flutter")]
    [Min(0f)] public float bobAmplitude = 0.12f;
    [Min(0f)] public float bobFrequency = 2.5f;
    [Min(0f)] public float yawJitter = 12f;
    [Min(0f)] public float pitchAmplitude = 8f;
    [Min(0f)] public float rollAmplitude = 18f;
    [Min(0f)] public float rotationSpeed = 6f;
    public bool alignToMovement = true;

    [Header("Optional Wings")]
    public Transform leftWing;
    public Transform rightWing;
    [Tooltip("Keep wings attached by reapplying their initial offset relative to the body.")]
    public bool forceAttachWings = true;
    public Vector3 wingAxis = Vector3.up;
    [Min(0f)] public float wingFlapSpeed = 18f;
    [Min(0f)] public float wingFlapAngle = 35f;
    public bool mirrorRightWing = true;

    Vector3 _originLocal;
    Vector3 _originWorld;
    Quaternion _originRotLocal;
    Quaternion _originRotWorld;
    Vector3 _velocity;
    Vector3 _targetOffset;
    float _nextTargetTime;
    float _seed;
    Quaternion _leftWingBase;
    Quaternion _rightWingBase;
    Vector3 _leftWingOffsetPos;
    Vector3 _rightWingOffsetPos;
    Quaternion _leftWingOffsetRot;
    Quaternion _rightWingOffsetRot;

    void OnEnable()
    {
        _seed = Random.value * 1000f;
        CacheOrigin();
        CacheWingBases();
        PickNewTarget();
    }

    void OnValidate()
    {
        smoothTime = Mathf.Max(0.01f, smoothTime);
        repositionInterval = Mathf.Max(0.1f, repositionInterval);
    }

    void CacheOrigin()
    {
        _originLocal = transform.localPosition;
        _originWorld = transform.position;
        _originRotLocal = transform.localRotation;
        _originRotWorld = transform.rotation;
    }

    void CacheWingBases()
    {
        if (leftWing != null)
        {
            _leftWingBase = leftWing.localRotation;
            _leftWingOffsetPos = transform.InverseTransformPoint(leftWing.position);
            _leftWingOffsetRot = Quaternion.Inverse(transform.rotation) * leftWing.rotation;
        }

        if (rightWing != null)
        {
            _rightWingBase = rightWing.localRotation;
            _rightWingOffsetPos = transform.InverseTransformPoint(rightWing.position);
            _rightWingOffsetRot = Quaternion.Inverse(transform.rotation) * rightWing.rotation;
        }
    }

    void PickNewTarget()
    {
        var offset = Random.insideUnitSphere * radius;
        offset.y = Random.Range(-verticalRange, verticalRange);
        _targetOffset = offset;
        _nextTargetTime = Time.time + repositionInterval * Random.Range(0.6f, 1.4f);
    }

    void Update()
    {
        if (Time.time >= _nextTargetTime)
            PickNewTarget();

        var basePos = useLocalSpace ? _originLocal : _originWorld;
        var baseRot = useLocalSpace ? _originRotLocal : _originRotWorld;
        var currentPos = useLocalSpace ? transform.localPosition : transform.position;

        var bob = Mathf.Sin((Time.time + _seed) * bobFrequency) * bobAmplitude;
        var target = basePos + _targetOffset + new Vector3(0f, bob, 0f);
        var newPos = Vector3.SmoothDamp(currentPos, target, ref _velocity, smoothTime, maxSpeed);

        if (useLocalSpace)
            transform.localPosition = newPos;
        else
            transform.position = newPos;

        ApplyRotation(baseRot, currentPos, newPos);
        ApplyWingFlap();
    }

    void ApplyRotation(Quaternion baseRot, Vector3 fromPos, Vector3 toPos)
    {
        var direction = toPos - fromPos;
        var desired = baseRot;

        if (alignToMovement && direction.sqrMagnitude > 0.0001f)
            desired = Quaternion.LookRotation(direction.normalized, Vector3.up);

        var t = Time.time + _seed;
        var yaw = (Mathf.PerlinNoise(t * 0.2f, _seed) - 0.5f) * 2f * yawJitter;
        var pitch = Mathf.Sin(t * 1.7f) * pitchAmplitude;
        var roll = Mathf.Cos(t * 2.1f) * rollAmplitude;
        var flutter = Quaternion.Euler(pitch, yaw, roll);
        var targetRot = desired * flutter;

        if (useLocalSpace)
            transform.localRotation = Quaternion.Slerp(transform.localRotation, targetRot, rotationSpeed * Time.deltaTime);
        else
            transform.rotation = Quaternion.Slerp(transform.rotation, targetRot, rotationSpeed * Time.deltaTime);
    }

    void ApplyWingFlap()
    {
        if (leftWing == null && rightWing == null) return;

        var axis = wingAxis.sqrMagnitude > 0f ? wingAxis.normalized : Vector3.up;
        var angle = Mathf.Sin((Time.time + _seed) * wingFlapSpeed) * wingFlapAngle;
        var flapRot = Quaternion.AngleAxis(angle, axis);

        if (leftWing != null)
        {
            if (forceAttachWings)
            {
                leftWing.position = transform.TransformPoint(_leftWingOffsetPos);
                leftWing.rotation = transform.rotation * _leftWingOffsetRot * flapRot;
            }
            else
            {
                leftWing.localRotation = _leftWingBase * flapRot;
            }
        }

        if (rightWing != null)
        {
            var rightAngle = mirrorRightWing ? -angle : angle;
            var rightFlap = Quaternion.AngleAxis(rightAngle, axis);

            if (forceAttachWings)
            {
                rightWing.position = transform.TransformPoint(_rightWingOffsetPos);
                rightWing.rotation = transform.rotation * _rightWingOffsetRot * rightFlap;
            }
            else
            {
                rightWing.localRotation = _rightWingBase * rightFlap;
            }
        }
    }

    void OnDrawGizmosSelected()
    {
        Gizmos.color = new Color(0.9f, 0.7f, 0.2f, 0.25f);
        var center = useLocalSpace && transform.parent != null ? transform.parent.TransformPoint(_originLocal) : _originWorld;
        Gizmos.DrawWireSphere(center, radius);
    }
}
