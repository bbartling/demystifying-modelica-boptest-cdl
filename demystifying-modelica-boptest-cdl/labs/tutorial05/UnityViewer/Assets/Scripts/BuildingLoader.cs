using System.Collections;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Rendering;

namespace EPViewer
{
    /// <summary>Reads StreamingAssets/geometry.json (export_geometry.py) and builds one GameObject per zone
    /// and one mesh per surface. Windows and doors are cut out of their host walls.</summary>
    public class BuildingLoader : MonoBehaviour
    {
        public string geometryFile = "geometry.json";
        public bool showRoofs = true;
        public bool showUpperZones = true;
        public bool buildOnAwake = true;

        public readonly List<ZoneView> zones = new List<ZoneView>();
        public readonly List<SurfaceView> surfaces = new List<SurfaceView>();
        public Bounds bounds;
        public int triangleCount;
        [Tooltip("Saved URP Lit materials (Assets/Materials) so the WebGL build keeps the opaque and transparent shader variants.")]
        public Material opaqueTemplate, glassTemplate;
        /// <summary>True once the geometry has been built (in WebGL that happens after an async download).</summary>
        public bool Loaded { get; private set; }
        public event System.Action Built;
        Material opaque, glass;

        void Awake() { if (buildOnAwake && zones.Count == 0) Build(); }

        // EnergyPlus is Z-up (x east, y north); Unity is Y-up (x east, z north)
        static Vector3 ToUnity(float x, float y, float z) => new Vector3(x, z, y);

        static List<Vector3> Verts(SurfJ s)
        {
            var l = new List<Vector3>();
            for (int i = 0; i + 2 < s.v.Length; i += 3) l.Add(ToUnity(s.v[i], s.v[i + 1], s.v[i + 2]));
            return l;
        }

        public static Material MakeLit(Color c, bool transparent = false)
        {
            var sh = Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard");
            var m = new Material(sh) { color = c };
            m.SetColor("_BaseColor", c);
            m.SetFloat("_Smoothness", transparent ? 0.8f : 0.15f);
            if (transparent)
            {
                m.SetFloat("_Surface", 1); m.SetFloat("_Blend", 0);
                m.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha); m.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
                m.SetFloat("_ZWrite", 0);
                m.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                m.SetOverrideTag("RenderType", "Transparent");
                m.renderQueue = (int)RenderQueue.Transparent;
                m.SetShaderPassEnabled("DepthOnly", false);
                m.SetShaderPassEnabled("ShadowCaster", false);
            }
            return m;
        }

        public void Clear()
        {
            for (int i = transform.childCount - 1; i >= 0; i--)
            {
                var g = transform.GetChild(i).gameObject;
                if (Application.isPlaying) Destroy(g); else DestroyImmediate(g);
            }
            zones.Clear(); surfaces.Clear(); triangleCount = 0; Loaded = false;
        }

        public void Build()
        {
#if UNITY_WEBGL && !UNITY_EDITOR
            // WebGL: StreamingAssets is served over HTTP next to index.html, so download it first
            if (Application.isPlaying) { StartCoroutine(BuildFromWeb()); return; }
#endif
            Clear();
            var path = Path.Combine(Application.streamingAssetsPath, geometryFile);
            if (!File.Exists(path)) { Debug.LogError("[EPViewer] geometry not found: " + path + " (run export_geometry.py)"); return; }
            BuildFromJson(File.ReadAllText(path));
        }

        IEnumerator BuildFromWeb()
        {
            Clear();
            byte[] bytes = null;
            yield return StreamingFile.Fetch(geometryFile, b => bytes = b);
            if (bytes == null) { Debug.LogError("[EPViewer] geometry not found at " + StreamingFile.Url(geometryFile) + " (run export_geometry.py, then rebuild WebGL)"); yield break; }
            BuildFromJson(System.Text.Encoding.UTF8.GetString(bytes));
        }

        public void BuildFromJson(string json)
        {
            Clear();
            var g = JsonUtility.FromJson<GeometryJ>(json);
            opaque = opaqueTemplate ? new Material(opaqueTemplate) : MakeLit(new Color(0.85f, 0.85f, 0.85f));
            glass = glassTemplate ? new Material(glassTemplate) : MakeLit(new Color(0.55f, 0.8f, 1f, 0.45f), true);
            bool first = true;

            foreach (var z in g.zones)
            {
                var zgo = new GameObject(z.name);
                zgo.transform.SetParent(transform, false);
                var zv = zgo.AddComponent<ZoneView>();
                zv.zoneName = z.name; zv.minY = float.MaxValue;

                var holes = new Dictionary<string, List<List<Vector3>>>();
                foreach (var s in z.surfaces)
                    if ((s.type == "Window" || s.type == "Door") && !string.IsNullOrEmpty(s.host))
                    {
                        var key = s.host.ToUpperInvariant();
                        if (!holes.ContainsKey(key)) holes[key] = new List<List<Vector3>>();
                        holes[key].Add(Verts(s));
                    }
                Vector3 zc = Vector3.zero; int zn = 0;
                foreach (var s in z.surfaces) if (s.type == "Floor") foreach (var p in Verts(s)) { zc += p; zn++; }
                if (zn > 0) zc /= zn;

                foreach (var s in z.surfaces)
                {
                    var vs = Verts(s);
                    if (vs.Count < 3) continue;
                    foreach (var p in vs)
                    {
                        if (first) { bounds = new Bounds(p, Vector3.zero); first = false; } else bounds.Encapsulate(p);
                        zv.minY = Mathf.Min(zv.minY, p.y);
                    }
                    holes.TryGetValue(s.name.ToUpperInvariant(), out var h);
                    var normal = Triangulator.Normal(vs);
                    var centroid = Vector3.zero; foreach (var p in vs) centroid += p; centroid /= vs.Count;
                    var inward = Vector3.Dot(normal, zc - centroid) >= 0 ? normal : -normal;
                    if (zn > 0 && s.type != "Window" && s.type != "Door")
                    {
                        // nudge opaque surfaces 2 cm into their own zone so shared surfaces
                        // (room ceiling / attic floor, interior walls) do not z-fight
                        vs = vs.ConvertAll(p => p + inward * 0.02f);
                        if (h != null) h = h.ConvertAll(hl => hl.ConvertAll(p => p + inward * 0.02f));
                    }
                    var tris = Triangulator.Triangulate(vs, s.type == "Wall" || s.type == "Roof" ? h : null, out _);
                    bool isGlass = s.type == "Window";
                    var mr = MakeMesh(zgo, s.name, tris, isGlass ? glass : opaque, !isGlass);
                    if (!mr) continue;
                    if (isGlass) mr.shadowCastingMode = ShadowCastingMode.Off;
                    var sv = mr.gameObject.AddComponent<SurfaceView>();
                    sv.surfaceName = s.name; sv.surfaceType = s.type; sv.zone = zv; sv.rend = mr;
                    zv.surfaces.Add(sv); surfaces.Add(sv);
                }
                zones.Add(zv);
            }
            ApplyVisibility();
            Loaded = true;
            Debug.Log($"[EPViewer] built {zones.Count} zones, {surfaces.Count} surface meshes, {triangleCount} triangles, bounds {bounds.size}");
            Built?.Invoke();
        }

        MeshRenderer MakeMesh(GameObject parent, string name, List<Vector3> tris, Material mat, bool collider)
        {
            if (tris.Count == 0) return null;
            var go = new GameObject(name);
            go.transform.SetParent(parent.transform, false);
            // double-sided: emit both windings with their own normals
            var v = new List<Vector3>(); var nrm = new List<Vector3>(); var idx = new List<int>();
            for (int i = 0; i + 2 < tris.Count; i += 3)
            {
                var a = tris[i]; var b = tris[i + 1]; var c = tris[i + 2];
                var n = Vector3.Cross(b - a, c - a); if (n.sqrMagnitude < 1e-12f) continue; n.Normalize();
                int k = v.Count;
                v.Add(a); v.Add(c); v.Add(b); nrm.Add(n); nrm.Add(n); nrm.Add(n);
                v.Add(a); v.Add(b); v.Add(c); nrm.Add(-n); nrm.Add(-n); nrm.Add(-n);
                for (int j = 0; j < 6; j++) idx.Add(k + j);
            }
            if (idx.Count == 0) { if (Application.isPlaying) Destroy(go); else DestroyImmediate(go); return null; }
            var mesh = new Mesh { name = parent.name + "_" + name };
            if (v.Count > 65000) mesh.indexFormat = IndexFormat.UInt32;
            mesh.SetVertices(v); mesh.SetNormals(nrm); mesh.SetTriangles(idx, 0); mesh.RecalculateBounds();
            triangleCount += idx.Count / 6;
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            var mr = go.AddComponent<MeshRenderer>(); mr.sharedMaterial = mat;
            if (collider) go.AddComponent<MeshCollider>().sharedMesh = mesh;
            return mr;
        }

        /// <summary>Roofs/ceilings toggle (H) and upper-zone toggle (U, e.g. the attic) so you can look inside.</summary>
        public void ApplyVisibility()
        {
            float ground = bounds.min.y + 0.5f;
            foreach (var z in zones)
            {
                bool upper = z.minY > ground;
                foreach (var s in z.surfaces)
                {
                    bool on = (showUpperZones || !upper) && (showRoofs || !s.IsRoofOrCeiling);
                    if (s) s.gameObject.SetActive(on);
                }
            }
        }

        public void SetRoofsVisible(bool on) { showRoofs = on; ApplyVisibility(); }
        public void SetUpperZonesVisible(bool on) { showUpperZones = on; ApplyVisibility(); }
    }
}
