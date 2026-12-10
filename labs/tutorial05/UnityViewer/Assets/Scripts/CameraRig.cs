using UnityEngine;
using UnityEngine.InputSystem;

namespace EPViewer
{
    /// <summary>Orbit / pan / zoom camera with a first-person walk toggle (F). New Input System.</summary>
    public class CameraRig : MonoBehaviour
    {
        public Vector3 target;
        public float distance = 120, yaw = 30, pitch = 55;
        public bool walkMode;
        public float walkSpeed = 3f, eyeHeight = 1.7f;
        public static bool DraggedThisClick;
        Vector2 pressPos; float wYaw, wPitch;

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
            bool overUI = ResultsPlayer.PointerOverUI;
            if (m.leftButton.wasPressedThisFrame) { pressPos = m.position.ReadValue(); DraggedThisClick = false; }
            if (m.leftButton.isPressed && (m.position.ReadValue() - pressPos).sqrMagnitude > 25) DraggedThisClick = true;
            var d = m.delta.ReadValue();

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
    }
}
