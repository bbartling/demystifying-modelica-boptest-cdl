using System;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using Object = UnityEngine.Object;

namespace EPViewer.EditorTools
{
    /// <summary>Tools > EnergyPlus > Build Viewer Scene, plus a batch entry point that also renders screenshots.</summary>
    public static class ViewerSceneBuilder
    {
        public const string ScenePath = "Assets/Scenes/Viewer.unity";

        [MenuItem("Tools/EnergyPlus/Build Viewer Scene")]
        public static void BuildScene()
        {
            Directory.CreateDirectory("Assets/Scenes");
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

            var sun = new GameObject("Sun").AddComponent<Light>();
            sun.type = LightType.Directional; sun.intensity = 1.1f; sun.shadows = LightShadows.Soft;
            sun.transform.rotation = Quaternion.Euler(50, -30, 0);
            var fill = new GameObject("Fill").AddComponent<Light>();
            fill.type = LightType.Directional; fill.intensity = 0.4f; fill.shadows = LightShadows.None;
            fill.transform.rotation = Quaternion.Euler(35, 150, 0);
            RenderSettings.ambientMode = AmbientMode.Trilight;
            RenderSettings.ambientSkyColor = new Color(0.75f, 0.78f, 0.85f);
            RenderSettings.ambientEquatorColor = new Color(0.55f, 0.55f, 0.55f);
            RenderSettings.ambientGroundColor = new Color(0.3f, 0.3f, 0.3f);

            var camGo = new GameObject("Main Camera") { tag = "MainCamera" };
            var cam = camGo.AddComponent<Camera>();
            cam.clearFlags = CameraClearFlags.SolidColor; cam.backgroundColor = new Color(0.12f, 0.13f, 0.16f);
            cam.nearClipPlane = 0.05f; cam.farClipPlane = 2000f; cam.fieldOfView = 50;
            camGo.AddComponent<AudioListener>();
            var rig = camGo.AddComponent<CameraRig>();

            var ground = GameObject.CreatePrimitive(PrimitiveType.Plane);
            ground.name = "Ground"; Object.DestroyImmediate(ground.GetComponent<Collider>());
            ground.GetComponent<Renderer>().sharedMaterial = SaveMat(BuildingLoader.MakeLit(new Color(0.22f, 0.25f, 0.22f)), "Ground");

            var viewer = new GameObject("EnergyPlusViewer");
            var loader = viewer.AddComponent<BuildingLoader>();
            var live = viewer.AddComponent<LiveClient>();
            var player = viewer.AddComponent<ResultsPlayer>();
            player.building = loader; player.live = live;
            var hud = viewer.AddComponent<SimDotsHud>();
            hud.player = player; hud.live = live;
            viewer.AddComponent<ViewerBootstrap>().rig = rig;
            // saved material assets: the WebGL build only keeps shader variants that some built material uses
            loader.opaqueTemplate = SaveMat(BuildingLoader.MakeLit(new Color(0.85f, 0.85f, 0.85f)), "Opaque");
            loader.glassTemplate = SaveMat(BuildingLoader.MakeLit(new Color(0.55f, 0.8f, 1f, 0.45f), true), "Glass");

            // build once to frame the camera and size the ground, then clear: meshes are rebuilt at Play
            loader.Build();
            rig.Frame(loader.bounds);
            ground.transform.position = new Vector3(loader.bounds.center.x, loader.bounds.min.y - 0.03f, loader.bounds.center.z);
            ground.transform.localScale = Vector3.one * Mathf.Max(4f, Mathf.Max(loader.bounds.size.x, loader.bounds.size.z) * 0.6f);
            loader.Clear();

            EditorSceneManager.SaveScene(scene, ScenePath);
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(ScenePath, true) };
            Debug.Log("[EPViewer] saved " + ScenePath);
        }

        static Material SaveMat(Material m, string name)
        {
            Directory.CreateDirectory("Assets/Materials");
            var p = "Assets/Materials/" + name + ".mat";
            var existing = AssetDatabase.LoadAssetAtPath<Material>(p);
            if (existing)
            {
                // update in place so the asset keeps its GUID (no churn in the scene file or git)
                m.name = existing.name;
                EditorUtility.CopySerialized(m, existing);
                EditorUtility.SetDirty(existing);
                AssetDatabase.SaveAssets();
                return existing;
            }
            m.name = name;
            AssetDatabase.CreateAsset(m, p);
            return m;
        }

        static string Arg(string name, string fallback)
        {
            var a = Environment.GetCommandLineArgs();
            for (int i = 0; i < a.Length - 1; i++) if (a[i] == name) return a[i + 1];
            return fallback;
        }

        /// <summary>Batch entry: build the scene, then render screenshots (-shotsDir, default ../results/screenshots).</summary>
        public static void BuildAndScreenshot()
        {
            BuildScene();
            EditorSceneManager.OpenScene(ScenePath);
            var loader = Object.FindAnyObjectByType<BuildingLoader>();
            var player = Object.FindAnyObjectByType<ResultsPlayer>();
            var cam = Camera.main;
            var rig = cam.GetComponent<CameraRig>();
            loader.Build();
            player.Init();
            if (player.data == null) throw new Exception("No results in StreamingAssets; run labs/tutorial05/run_all.py first");
            var outDir = Path.GetFullPath(Arg("-shotsDir", Path.Combine(Application.dataPath, "..", "..", "results", "screenshots")));
            Directory.CreateDirectory(outDir);
            int cold = player.data.ColdJanuaryHour(), hot = player.data.HotJulyAfternoon();

            // 1-2: roof hidden, attic kept: room walls and the attic floor/gables coloured by zone air
            loader.SetUpperZonesVisible(true); loader.SetRoofsVisible(false); player.SetMode(ColorMode.ZoneAir);
            Shot(player, rig, cam, loader, cold, 25, 40, 1.0f, Path.Combine(outDir, "01_cold_january_zone_air.png"));
            Shot(player, rig, cam, loader, hot, 25, 40, 1.0f, Path.Combine(outDir, "02_hot_july_zone_air.png"));
            // 3-4: attic and ceiling hidden, look into the room: inside surface temperatures
            loader.SetUpperZonesVisible(false); player.SetMode(ColorMode.Surfaces);
            Shot(player, rig, cam, loader, cold, 200, 50, 0.85f, Path.Combine(outDir, "03_cold_january_inside_surfaces.png"));
            Shot(player, rig, cam, loader, hot, 200, 50, 0.85f, Path.Combine(outDir, "04_hot_july_inside_surfaces.png"));
            // 5: the whole house with its roof, roof surfaces coloured
            loader.SetUpperZonesVisible(true); loader.SetRoofsVisible(true);
            Shot(player, rig, cam, loader, hot, 25, 30, 1.0f, Path.Combine(outDir, "05_hot_july_roof_surfaces.png"));
            Debug.Log("[EPViewer] screenshots written to " + outDir);
        }

        static void Shot(ResultsPlayer player, CameraRig rig, Camera cam, BuildingLoader loader, int hour, float yaw, float pitch, float zoom, string path)
        {
            player.SetHour(hour);
            rig.Frame(loader.bounds, yaw, pitch);
            rig.distance *= zoom; rig.ApplyOrbit();
            const int W = 1600, H = 900;
            var rt = new RenderTexture(W, H, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            cam.targetTexture = rt; cam.aspect = (float)W / H;
            cam.Render();
            RenderTexture.active = rt;
            var tex = new Texture2D(W, H, TextureFormat.RGB24, false);
            tex.ReadPixels(new Rect(0, 0, W, H), 0, 0);
            // legend bar along the bottom: TempColors.Min..Max, white ticks at 0, 20 and 24 C
            for (int x = 0; x < 600; x++)
            {
                float t = Mathf.Lerp(TempColors.Min, TempColors.Max, x / 599f);
                bool tick = Mathf.Abs(t) < 0.07f || Mathf.Abs(t - 20) < 0.07f || Mathf.Abs(t - 24) < 0.07f;
                var c = tick ? Color.white : TempColors.For(t);
                for (int y = 24; y < 48; y++) tex.SetPixel(30 + x, y, c);
            }
            tex.Apply();
            File.WriteAllBytes(path, tex.EncodeToPNG());
            cam.targetTexture = null; RenderTexture.active = null; Object.DestroyImmediate(rt);
            var d = player.data;
            var sb = new System.Text.StringBuilder();
            foreach (var z in loader.zones) sb.Append($" {z.zoneName} {z.lastTemp:0.0} C;");
            if (player.mode == ColorMode.Surfaces)
                foreach (var s in loader.surfaces) if (s.gameObject.activeSelf) sb.Append($" {s.surfaceName} {s.lastTemp:0.0};");
            Debug.Log($"[EPViewer] shot {Path.GetFileName(path)}: {d.Label(hour)}, outdoor {d.Outdoor(hour):0.0} C,{sb}");
        }
    }
}
