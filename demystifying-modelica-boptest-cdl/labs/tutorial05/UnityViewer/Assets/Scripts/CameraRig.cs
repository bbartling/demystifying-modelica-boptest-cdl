using UnityEngine;
using UnityEngine.InputSystem;

namespace EPViewer
{
    /// <summary>Orbit / pan / zoom camera (default) with a first-person walk toggle (F) and an optional
    /// drone fly-around toggle (G): a small procedural quadcopter you fly with WASD while the camera chases it.
    /// New Input System.</summary>
    public class CameraRig : MonoBehaviour
    {
        public Vector3 target;
        public float distance = 120, yaw = 30, pitch = 55;
        public bool walkMode;
        public float walkSpeed = 3f, eyeHeight = 1.7f;
        public static bool DraggedThisClick;
        [Header("Drone fly-around (G)")]
        public bool droneMode;
        [Tooltip("Drone speed in m/s; 0 = scale with the building")]
        public float droneSpeed = 0f;
        public float chaseDistance = 3.5f;
        public bool DroneDown => drone && drone.IsDown;
        Vector2 pressPos; float wYaw, wPitch, dYaw, dPitch = 15f;
        ProceduralDrone drone;

        public void Frame(Bounds b, float yawDeg = 30, float pitchDeg = 55)
        {
            target = b.center; yaw = yawDeg; pitch = pitchDeg;
            distance = Mathf.Max(b.size.x, b.size.y, b.size.z) * 1.6f;
            ApplyOrbit();
        }

        public void ApplyOrbit()
        {
            var rot = Quaternion.Euler(pitch, yaw, 0);
            transform.position = target - rot * Vector3.forward * distance;
            transform.rotation = rot;
        }

        void Update()
        {
            var m = Mouse.current; var k = Keyboard.current;
            if (m == null) return;
            bool overUI = ResultsPlayer.PointerOverAnyUI;
            if (m.leftButton.wasPressedThisFrame) { pressPos = m.position.ReadValue(); DraggedThisClick = false; }
            if (m.leftButton.isPressed && (m.position.ReadValue() - pressPos).sqrMagnitude > 25) DraggedThisClick = true;
            var d = m.delta.ReadValue();

            if (k != null && k.gKey.wasPressedThisFrame) SetDrone(!droneMode);
            if (droneMode)
            {
                if (k != null && k.fKey.wasPressedThisFrame) SetDrone(false);
                else
                {
                    if (k != null && k.kKey.wasPressedThisFrame) CrashDrone();
                    if (k != null && k.rKey.wasPressedThisFrame) RecoverDrone();
                    UpdateDrone(m, k, d, overUI);
                    return;
                }
            }

            if (k != null && k.fKey.wasPressedThisFrame)
            {
                walkMode = !walkMode;
                if (walkMode)
                {
                    transform.position = new Vector3(target.x, FloorY() + eyeHeight, target.z);
                    wYaw = yaw; wPitch = 0;
                }
                else ApplyOrbit();
            }

            if (walkMode)
            {
                if (m.rightButton.isPressed || (m.leftButton.isPressed && !overUI)) { wYaw += d.x * 0.15f; wPitch = Mathf.Clamp(wPitch - d.y * 0.15f, -80, 80); }
                transform.rotation = Quaternion.Euler(wPitch, wYaw, 0);
                Vector3 mv = Vector3.zero;
                if (k != null)
                {
                    if (k.wKey.isPressed) mv += Vector3.forward; if (k.sKey.isPressed) mv += Vector3.back;
                    if (k.aKey.isPressed) mv += Vector3.left; if (k.dKey.isPressed) mv += Vector3.right;
                    if (k.eKey.isPressed) mv += Vector3.up; if (k.qKey.isPressed) mv += Vector3.down;
                }
                var flat = Quaternion.Euler(0, wYaw, 0);
                float sp = walkSpeed * (k != null && k.shiftKey.isPressed ? 3 : 1);
                transform.position += flat * new Vector3(mv.x, 0, mv.z) * sp * Time.deltaTime + Vector3.up * mv.y * sp * Time.deltaTime;
                return;
            }

            if (!overUI)
            {
                if (m.leftButton.isPressed && DraggedThisClick) { yaw += d.x * 0.25f; pitch = Mathf.Clamp(pitch - d.y * 0.25f, 5, 89); }
                if (m.rightButton.isPressed || m.middleButton.isPressed)
                {
                    float s = distance * 0.0015f;
                    target -= transform.right * d.x * s + Vector3.ProjectOnPlane(transform.up, Vector3.up).normalized * d.y * s;
                }
                float scroll = m.scroll.ReadValue().y;
                if (Mathf.Abs(scroll) > 0.01f) distance = Mathf.Clamp(distance * (scroll > 0 ? 0.9f : 1.1f), 1, 2000);
            }
            ApplyOrbit();
        }

        float FloorY()
        {
            var loader = FindAnyObjectByType<BuildingLoader>();
            return loader ? loader.bounds.min.y : 0;
        }

        Bounds BuildingBounds()
        {
            var loader = FindAnyObjectByType<BuildingLoader>();
            return loader && loader.Loaded ? loader.bounds : new Bounds(target, Vector3.one * 10f);
        }

        /// <summary>G: spawn a little drone above the house and chase it; G again (or F) returns to the orbit camera.</summary>
        public void SetDrone(bool on)
        {
            ViewerAudio.EnsureListener();
            droneMode = on;
            if (on)
            {
                walkMode = false;
                var b = BuildingBounds();
                var flatBack = Quaternion.Euler(0, yaw, 0) * Vector3.back;
                var spawn = b.center + flatBack * (Mathf.Max(b.size.x, b.size.z) * 0.9f + 2f) + Vector3.up * (b.extents.y + 1.5f);
                if (!drone) drone = ProceduralDrone.Build(spawn);
                drone.transform.position = spawn;
                dYaw = yaw; dPitch = 15f;
                drone.StartFlightAudio();
            }
            else
            {
                if (drone) Destroy(drone.gameObject);
                drone = null;
                ApplyOrbit();
            }
        }

        /// <summary>K, or the HUD button: tumble to the ground and stay there.</summary>
        public void CrashDrone() { if (drone && droneMode) drone.BeginCrash(); }

        /// <summary>R, or the HUD button: pick the drone back up where the crash started.</summary>
        public void RecoverDrone() { if (drone && droneMode) drone.BeginRecover(); }

        void UpdateDrone(Mouse m, Keyboard k, Vector2 d, bool overUI)
        {
            if (!drone) { SetDrone(false); return; }
            if (m.rightButton.isPressed || (m.leftButton.isPressed && !overUI)) { dYaw += d.x * 0.15f; dPitch = Mathf.Clamp(dPitch - d.y * 0.15f, -10f, 70f); }
            if (drone.TickDown(FloorY(), Time.deltaTime))
            {
                ChaseDrone();
                return;
            }
            if (!overUI)
            {
                float scroll = m.scroll.ReadValue().y;
                if (Mathf.Abs(scroll) > 0.01f) chaseDistance = Mathf.Clamp(chaseDistance * (scroll > 0 ? 0.9f : 1.1f), 1.5f, 40f);
            }
            Vector3 mv = Vector3.zero;
            if (k != null)
            {
                if (k.wKey.isPressed) mv += Vector3.forward; if (k.sKey.isPressed) mv += Vector3.back;
                if (k.aKey.isPressed) mv += Vector3.left; if (k.dKey.isPressed) mv += Vector3.right;
                if (k.eKey.isPressed || k.pageUpKey.isPressed) mv += Vector3.up;
                if (k.qKey.isPressed || k.pageDownKey.isPressed) mv += Vector3.down;
            }
            var b = BuildingBounds();
            float speed = droneSpeed > 0 ? droneSpeed : Mathf.Max(4f, Mathf.Max(b.size.x, b.size.z) * 0.6f);
            if (k != null && k.shiftKey.isPressed) speed *= 3f;
            var flat = Quaternion.Euler(0, dYaw, 0);
            var vel = flat * new Vector3(mv.x, 0, mv.z) * speed + Vector3.up * mv.y * speed * 0.6f;
            float floor = b.min.y + 0.4f;
            var p = drone.transform.position + vel * Time.deltaTime;
            bool landed = p.y <= floor && vel.y < -0.5f;
            p.y = Mathf.Max(p.y, floor);
            drone.transform.position = p;
            float throttle = Mathf.Clamp01(mv.magnitude);
            if (k != null && k.shiftKey.isPressed) throttle = 1f;
            drone.SetThrottle(throttle);
            drone.Tick(dYaw, flat * new Vector3(mv.x, 0, mv.z), Time.deltaTime);
            if (landed) drone.NotifyGentleLanding();
            ChaseDrone();
        }

        void ChaseDrone()
        {
            var desired = drone.transform.position + Quaternion.Euler(dPitch, dYaw, 0) * (Vector3.back * chaseDistance) + Vector3.up * 0.4f;
            transform.position = Vector3.Lerp(transform.position, desired, 1f - Mathf.Exp(-8f * Time.deltaTime));
            var look = drone.transform.position + Vector3.up * 0.2f - transform.position;
            if (look.sqrMagnitude > 1e-6f)
                transform.rotation = Quaternion.LookRotation(look, Vector3.up);
        }
    }
}
