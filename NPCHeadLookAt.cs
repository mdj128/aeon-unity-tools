using UnityEngine;

[RequireComponent(typeof(Animator))]
public class NPCHeadLookAt : MonoBehaviour
{
    [Header("Look At Settings")]
    [SerializeField] private float lookAtRange = 10f;
    [SerializeField] private float lookAtSpeed = 2f;
    [SerializeField] private float maxLookAngle = 90f;
    
    [Header("IK Weights")]
    [SerializeField] [Range(0f, 1f)] private float bodyWeight = 0.1f;
    [SerializeField] [Range(0f, 1f)] private float headWeight = 0.8f;
    [SerializeField] [Range(0f, 1f)] private float eyesWeight = 1f;
    [SerializeField] [Range(0f, 1f)] private float clampWeight = 0.5f;
    
    [Header("Look Position Offset")]
    [SerializeField] private Vector3 lookTargetOffset = new Vector3(0, 1.6f, 0);
    
    [Header("Smoothing")]
    [SerializeField] private bool smoothLookAt = true;
    [SerializeField] private float smoothDamping = 0.1f;
    
    [Header("Override Target")]
    [SerializeField] private Transform explicitTarget; // If set, head will look at this transform instead of tagged Player

    private Transform player;
    private Animator animator;
    private float currentLookWeight = 0f;
    private Vector3 currentLookPosition;
    private Vector3 lookVelocity;
    private bool hasIK = false;
    
    void Start()
    {
        animator = GetComponent<Animator>();
        ResolvePlayer();
        
        if (animator.avatar != null && animator.avatar.isHuman)
        {
            hasIK = true;
        }
        else
        {
            Debug.LogWarning($"NPCHeadLookAt on {gameObject.name}: Animator doesn't have a humanoid avatar. IK will not work.");
        }
        
        currentLookPosition = transform.position + transform.forward * 2f + lookTargetOffset;
    }
    
    void Update()
    {
        if (!hasIK) return;
        // Prefer explicit override target if provided
        var target = explicitTarget != null ? explicitTarget : player;
        if (target == null || !target.gameObject.activeInHierarchy)
        {
            if (explicitTarget == null)
            {
                ResolvePlayer();
                target = player;
            }
            if (target == null) return;
        }
        
        float distanceToPlayer = Vector3.Distance(transform.position, target.position);
        bool shouldLook = false;
        
        if (distanceToPlayer <= lookAtRange)
        {
            Vector3 directionToPlayer = (target.position - transform.position).normalized;
            float angle = Vector3.Angle(transform.forward, directionToPlayer);
            
            if (angle <= maxLookAngle)
            {
                shouldLook = true;
            }
        }
        
        float targetWeight = shouldLook ? 1f : 0f;
        currentLookWeight = Mathf.Lerp(currentLookWeight, targetWeight, Time.deltaTime * lookAtSpeed);
        
        if (shouldLook || currentLookWeight > 0.01f)
        {
            Vector3 targetPosition = target.position + lookTargetOffset;
            
            if (smoothLookAt)
            {
                currentLookPosition = Vector3.SmoothDamp(currentLookPosition, targetPosition, ref lookVelocity, smoothDamping);
            }
            else
            {
                currentLookPosition = Vector3.Lerp(currentLookPosition, targetPosition, Time.deltaTime * lookAtSpeed * 2f);
            }
        }
    }

    void ResolvePlayer()
    {
        GameObject playerObject = GameObject.FindGameObjectWithTag("Player");
        if (playerObject != null)
        {
            player = playerObject.transform;
        }
    }

    public void SetExplicitTarget(Transform t)
    {
        explicitTarget = t;
    }
    
    void OnAnimatorIK(int layerIndex)
    {
        if (!hasIK || animator == null) return;
        
        if (currentLookWeight > 0.01f)
        {
            animator.SetLookAtWeight(currentLookWeight, bodyWeight, headWeight, eyesWeight, clampWeight);
            animator.SetLookAtPosition(currentLookPosition);
        }
        else
        {
            animator.SetLookAtWeight(0f);
        }
    }
    
    void OnDrawGizmosSelected()
    {
        Gizmos.color = Color.yellow;
        Gizmos.DrawWireSphere(transform.position, lookAtRange);
        
        Gizmos.color = Color.cyan;
        Vector3 leftBoundary = Quaternion.Euler(0, -maxLookAngle, 0) * transform.forward;
        Vector3 rightBoundary = Quaternion.Euler(0, maxLookAngle, 0) * transform.forward;
        
        Gizmos.DrawRay(transform.position, leftBoundary * lookAtRange);
        Gizmos.DrawRay(transform.position, rightBoundary * lookAtRange);
        
        if (Application.isPlaying && currentLookWeight > 0.01f)
        {
            Gizmos.color = Color.red;
            Gizmos.DrawWireSphere(currentLookPosition, 0.1f);
        }
    }
}
