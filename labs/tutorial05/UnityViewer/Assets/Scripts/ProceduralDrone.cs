using UnityEngine;

namespace EPViewer
{
    /// <summary>A tiny quadcopter made of primitives (body, camera ball, four arms and two-blade props, a teal status light).
    /// Adapted from the flyable twin drone in py-bacnet-stacks-playground vibe_code_apps_21 (ProceduralDroneFactory,
    /// DroneVisualBob). It is only a camera toy: no colliders, so surface clicks still hit the house.</summary>
    public class ProceduralDrone : MonoBehaviour
    {
        public Transform[] props;
        public Transform visual;
        public float propRpm = 1800f, bobAmp = 0.05f, bobHz = 1.6f, maxTilt = 14f;
        Vector3 tilt;

        public static ProceduralDrone Build(Vector3 position)
        {
            var root = new GameObject("Drone");
            root.transform.position = position;
            var visual = new GameObject("Visual").transform;
            visual.SetParent(root.transform, false);
            var body = BuildingLoader.MakeLit(new Color(0.45f, 0.45f, 0.48f));
            var arm = BuildingLoader.MakeLit(new Color(0.28f, 0.28f, 0.30f));
            var prop = BuildingLoader.MakeLit(new Color(0.75f, 0.75f, 0.77f));
            var dark = BuildingLoader.MakeLit(new Color(0.18f, 0.18f, 0.20f));
            var teal = BuildingLoader.MakeLit(new Color(0.17f, 0.70f, 0.64f));  // #2bb3a3, the HUD accent

            Part(PrimitiveType.Cube, visual, Vector3.zero, new Vector3(0.40f, 0.16f, 0.55f), Quaternion.identity, body);
            Part(PrimitiveType.Sphere, visual, new Vector3(0, -0.05f, 0.24f), Vector3.one * 0.12f, Quaternion.identity, dark);
            Part(PrimitiveType.Sphere, visual, new Vector3(0, 0.09f, -0.2f), Vector3.one * 0.06f, Quaternion.identity, teal);
            var props = new Transform[4];
            float reach = 0.48f;
            Vector3[] corners = { new Vector3(reach, 0.06f, reach), new Vector3(reach, 0.06f, -reach), new Vector3(-reach, 0.06f, reach), new Vector3(-reach, 0.06f, -reach) };
            for (int i = 0; i < 4; i++)
            {
                var c = corners[i];
                Part(PrimitiveType.Cube, visual, c * 0.5f, new Vector3(0.06f, 0.04f, reach * 1.35f), Quaternion.LookRotation(new Vector3(c.x, 0, c.z)), arm);
                Part(PrimitiveType.Cylinder, visual, c, new Vector3(0.08f, 0.03f, 0.08f), Quaternion.identity, dark);
                var pivot = new GameObject("Prop" + i).transform;
                pivot.SetParent(visual, false);
                pivot.localPosition = c + Vector3.up * 0.04f;
                Part(PrimitiveType.Cube, pivot, Vector3.zero, new Vector3(0.5f, 0.01f, 0.06f), Quaternion.Euler(0, 0, 4), prop);
                props[i] = pivot;
            }
            var d = root.AddComponent<ProceduralDrone>();
            d.props = props; d.visual = visual;
            return d;
        }

        static void Part(PrimitiveType type, Transform parent, Vector3 pos, Vector3 scale, Quaternion rot, Material mat)
        {
            var go = GameObject.CreatePrimitive(type);
            var col = go.GetComponent<Collider>();
            if (col) Destroy(col);
            go.transform.SetParent(parent, false);
            go.transform.localPosition = pos; go.transform.localRotation = rot; go.transform.localScale = scale;
            go.GetComponent<MeshRenderer>().sharedMaterial = mat;
        }

        /// <summary>Face the flight heading, lean into the motion, bob and spin the props.</summary>
        public void Tick(float yaw, Vector3 moveDir, float dt)
        {
            transform.rotation = Quaternion.Euler(0, yaw, 0);
            var local = Quaternion.Euler(0, -yaw, 0) * moveDir;
            var want = new Vector3(local.z * maxTilt, 0, -local.x * maxTilt);
            tilt = Vector3.Lerp(tilt, want, 1f - Mathf.Exp(-6f * dt));
            if (visual)
            {
                visual.localRotation = Quaternion.Euler(tilt);
                visual.localPosition = Vector3.up * Mathf.Sin(Time.time * Mathf.PI * 2f * bobHz) * bobAmp;
            }
            float deg = propRpm * 6f * dt;
            foreach (var p in props) if (p) p.Rotate(Vector3.up, deg, Space.Self);
        }
    }
}
