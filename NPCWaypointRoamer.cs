using System.Collections.Generic;
using UnityEngine;
using UnityEngine.AI;

[RequireComponent(typeof(NavMeshAgent))]
public class NPCWaypointRoamer : MonoBehaviour
{
    [System.Serializable]
    public class Waypoint
    {
        public Transform point;
        public Vector2 waitTimeRange = Vector2.zero;
    }

    [Header("Path")]
    [SerializeField] private List<Waypoint> waypoints = new List<Waypoint>();
    [SerializeField] private bool loopRoute = true;
    [SerializeField] private bool startAtClosest = true;
    [SerializeField] private int startIndex = 0;
    [SerializeField] private float arrivalDistance = 0.2f;
    [SerializeField] private float walkSpeed = 3.5f;

    [Header("Animation")]
    [SerializeField] private bool driveAnimator = true;
    [SerializeField] private string isWalkingParam = "IsWalking";
    [SerializeField] private string speedParam = "Speed";

    private NavMeshAgent agent;
    private Animator animator;
    private int currentIndex;
    private float waitTimer;
    private bool isWaiting;

    private void Awake()
    {
        agent = GetComponent<NavMeshAgent>();
        animator = GetComponentInChildren<Animator>();
        ApplyWalkSpeed();
    }

    private void Start()
    {
        if (waypoints.Count == 0)
        {
            enabled = false;
            return;
        }

        currentIndex = Mathf.Clamp(startIndex, 0, waypoints.Count - 1);
        if (startAtClosest)
        {
            currentIndex = GetClosestWaypointIndex();
        }

        MoveToCurrentWaypoint();
    }

    private void Update()
    {
        if (waypoints.Count == 0)
        {
            return;
        }

        if (isWaiting)
        {
            waitTimer -= Time.deltaTime;
            if (waitTimer <= 0f)
            {
                isWaiting = false;
                agent.isStopped = false;
                AdvanceWaypoint();
                MoveToCurrentWaypoint();
            }
        }
        else if (HasArrived())
        {
            HandleArrival();
        }

        UpdateAnimator();
    }

    private bool HasArrived()
    {
        if (agent.pathPending)
        {
            return false;
        }

        if (agent.remainingDistance > Mathf.Max(arrivalDistance, agent.stoppingDistance))
        {
            return false;
        }

        if (agent.hasPath && agent.velocity.sqrMagnitude > 0.01f)
        {
            return false;
        }

        return true;
    }

    private void HandleArrival()
    {
        var target = waypoints[currentIndex].point;
        if (target == null)
        {
            AdvanceWaypoint();
            MoveToCurrentWaypoint();
            return;
        }

        var waitRange = waypoints[currentIndex].waitTimeRange;
        if (waitRange.x > waitRange.y)
        {
            waitRange = new Vector2(waitRange.y, waitRange.x);
        }

        var waitTime = Random.Range(waitRange.x, waitRange.y);
        if (waitTime > 0f)
        {
            isWaiting = true;
            waitTimer = waitTime;
            agent.isStopped = true;
            return;
        }

        AdvanceWaypoint();
        MoveToCurrentWaypoint();
    }

    private void MoveToCurrentWaypoint()
    {
        var target = waypoints[currentIndex].point;
        if (target == null)
        {
            AdvanceWaypoint();
            target = waypoints[currentIndex].point;
        }

        agent.isStopped = false;
        agent.SetDestination(target.position);
    }

    private void AdvanceWaypoint()
    {
        if (waypoints.Count == 0)
        {
            return;
        }

        currentIndex++;
        if (currentIndex >= waypoints.Count)
        {
            if (loopRoute)
            {
                currentIndex = 0;
            }
            else
            {
                currentIndex = waypoints.Count - 1;
            }
        }
    }

    private int GetClosestWaypointIndex()
    {
        var closestIndex = 0;
        var closestDistance = float.MaxValue;
        var position = transform.position;

        for (int i = 0; i < waypoints.Count; i++)
        {
            var waypoint = waypoints[i].point;
            if (waypoint == null)
            {
                continue;
            }

            var distance = Vector3.SqrMagnitude(waypoint.position - position);
            if (distance < closestDistance)
            {
                closestDistance = distance;
                closestIndex = i;
            }
        }

        return closestIndex;
    }

    private void UpdateAnimator()
    {
        if (!driveAnimator || animator == null)
        {
            return;
        }

        var speed = agent.velocity.magnitude;
        if (!string.IsNullOrWhiteSpace(isWalkingParam))
        {
            animator.SetBool(isWalkingParam, speed > 0.1f && !isWaiting);
        }

        if (!string.IsNullOrWhiteSpace(speedParam))
        {
            animator.SetFloat(speedParam, speed);
        }
    }

    private void OnValidate()
    {
        if (arrivalDistance < 0f)
        {
            arrivalDistance = 0f;
        }

        if (walkSpeed < 0f)
        {
            walkSpeed = 0f;
        }

        for (int i = 0; i < waypoints.Count; i++)
        {
            var waypoint = waypoints[i];
            if (waypoint == null)
            {
                continue;
            }

            if (waypoint.waitTimeRange.x < 0f)
            {
                waypoint.waitTimeRange.x = 0f;
            }

            if (waypoint.waitTimeRange.y < 0f)
            {
                waypoint.waitTimeRange.y = 0f;
            }
        }

        if (agent == null)
        {
            agent = GetComponent<NavMeshAgent>();
        }

        ApplyWalkSpeed();
    }

    private void ApplyWalkSpeed()
    {
        if (agent == null)
        {
            return;
        }

        agent.speed = walkSpeed;
    }
}
