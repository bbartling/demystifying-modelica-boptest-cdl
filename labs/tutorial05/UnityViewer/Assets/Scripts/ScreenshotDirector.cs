using System;
using System.Collections;
using System.IO;
using UnityEngine;

namespace EPViewer
{
    /// <summary>
    /// Scripted README screenshots from a built desktop player. Nothing happens unless the player
    /// is started with -epShots DIR, for example:
    ///   EPViewer.exe -screen-width 1920 -screen-height 1080 -screen-fullscreen 0 -epShots C:\temp\shots
    /// It waits for the building and results, picks the coldest January hour, then writes
    /// unity_dashboard.png (orbit view + dashboard), unity_drone.png (drone chase view),
    /// unity_trend.png and unity_boxplot.png (analytics popup), and quits. AudioListener.volume
    /// is set to 0 only for this -epShots run and restored when the director is destroyed.
    /// </summary>
    public class ScreenshotDirector : MonoBehaviour
    {
        public string outDir;
        float _volumeBefore = 1f;
        bool _pauseBefore;
        bool _savedListener;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Attach()
        {
            var args = Environment.GetCommandLineArgs();
            for (int i = 0; i < args.Length - 1; i++)
                if (args[i] == "-epShots")
                {
                    var go = new GameObject("ScreenshotDirector");
                    go.AddComponent<ScreenshotDirector>().outDir = args[i + 1];
                    return;
                }
        }

        IEnumerator Start()
        {
            _volumeBefore = AudioListener.volume;
            _pauseBefore = AudioListener.pause;
            _savedListener = true;
            AudioListener.volume = 0f;
            Directory.CreateDirectory(outDir);
            float t0 = Time.realtimeSinceStartup;
            ResultsPlayer player = null; BuildingLoader loader = null;
            while (Time.realtimeSinceStartup - t0 < 60f)
            {
                player = FindAnyObjectByType<ResultsPlayer>();
                loader = FindAnyObjectByType<BuildingLoader>();
                if (player && player.data != null && loader && loader.Loaded) break;
                yield return null;
            }
            if (!player || player.data == null) { Debug.LogError("[EPViewer] screenshots: no results loaded"); Application.Quit(1); yield break; }
            var rig = FindAnyObjectByType<CameraRig>();
            player.playing = false;
            player.SetHour(player.data.ColdJanuaryHour());
            AnalyticsPopup.Hide();
            if (rig) { rig.Frame(loader.bounds, 35f, 32f); rig.distance *= 0.9f; rig.ApplyOrbit(); }
            yield return Settle(1.0f);
            yield return Shot("unity_dashboard.png");

            if (rig)
            {
                rig.SetDrone(true);
                rig.chaseDistance = 4.2f;
                yield return Settle(2.5f);
                yield return Shot("unity_drone.png");
                rig.SetDrone(false);
                rig.Frame(loader.bounds, 35f, 32f); rig.ApplyOrbit();
            }

            var popup = AnalyticsPopup.Instance;
            if (popup) popup.range = AnalyticsPopup.Range.Year;
            AnalyticsPopup.Show(AnalyticsPopup.Tab.Trend);
            yield return Settle(0.8f);
            yield return Shot("unity_trend.png");
            AnalyticsPopup.Show(AnalyticsPopup.Tab.Distribution);
            yield return Settle(0.8f);
            yield return Shot("unity_boxplot.png");
            Debug.Log("[EPViewer] screenshots written to " + outDir);
            Application.Quit(0);
        }

        void OnDestroy()
        {
            if (!_savedListener) return;
            AudioListener.volume = _volumeBefore;
            AudioListener.pause = _pauseBefore;
        }

        static IEnumerator Settle(float seconds)
        {
            float t = Time.realtimeSinceStartup;
            while (Time.realtimeSinceStartup - t < seconds) yield return null;
        }

        IEnumerator Shot(string name)
        {
            yield return new WaitForEndOfFrame();
            var tex = ScreenCapture.CaptureScreenshotAsTexture();
            var path = Path.Combine(outDir, name);
            File.WriteAllBytes(path, tex.EncodeToPNG());
            Destroy(tex);
            Debug.Log("[EPViewer] shot " + path);
        }
    }
}
