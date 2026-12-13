using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Networking;

namespace EPViewer
{
    [Serializable] public class SurfJ { public string name; public string type; public string boundary; public string host; public float[] v; }
    [Serializable] public class ZoneJ { public string name; public SurfJ[] surfaces; }
    [Serializable] public class GeometryJ { public string source; public float northAxis; public ZoneJ[] zones; public SurfJ[] shading; }
    [Serializable] public class MetaJ { public string[] zones; public string[] surfaces; public int hours; public int[] month; public int[] day; public int[] hour; public float[] outdoor; }

    /// <summary>Hourly results written by export_results.py into StreamingAssets.</summary>
    public class ResultsData
    {
        public MetaJ meta;
        public float[] zoneTemps, surfTemps, heat, cool; // [index * hours + hour]
        public readonly Dictionary<string, int> zoneIndex = new Dictionary<string, int>();
        public readonly Dictionary<string, int> surfIndex = new Dictionary<string, int>();
        public int Hours => meta.hours;

        static readonly string[] BinFiles = { "results_zone_temps.bin", "results_surf_temps.bin", "results_heat.bin", "results_cool.bin" };

        /// <summary>Editor and desktop players: read the files straight from the StreamingAssets folder.</summary>
        public static ResultsData Load(string dir)
        {
            var metaPath = Path.Combine(dir, "results_meta.json");
            if (!File.Exists(metaPath)) return null;
            var bins = new byte[BinFiles.Length][];
            for (int i = 0; i < BinFiles.Length; i++)
            {
                var p = Path.Combine(dir, BinFiles[i]);
                bins[i] = File.Exists(p) ? File.ReadAllBytes(p) : null;
            }
            return FromParts(File.ReadAllText(metaPath), bins);
        }

        /// <summary>WebGL players: StreamingAssets is a URL next to index.html, so fetch the files with UnityWebRequest.</summary>
        public static IEnumerator LoadAsync(Action<ResultsData> done)
        {
            byte[] meta = null;
            yield return StreamingFile.Fetch("results_meta.json", b => meta = b);
            if (meta == null) { done(null); yield break; }
            var bins = new byte[BinFiles.Length][];
            for (int i = 0; i < BinFiles.Length; i++)
            {
                int k = i;
                yield return StreamingFile.Fetch(BinFiles[k], b => bins[k] = b);
            }
            done(FromParts(System.Text.Encoding.UTF8.GetString(meta), bins));
        }

        static ResultsData FromParts(string metaJson, byte[][] bins)
        {
            var r = new ResultsData { meta = JsonUtility.FromJson<MetaJ>(metaJson) };
            for (int i = 0; i < r.meta.zones.Length; i++) r.zoneIndex[r.meta.zones[i].ToUpperInvariant()] = i;
            if (r.meta.surfaces != null)
                for (int i = 0; i < r.meta.surfaces.Length; i++) r.surfIndex[r.meta.surfaces[i].ToUpperInvariant()] = i;
            r.zoneTemps = ToFloats(bins[0]);
            r.surfTemps = ToFloats(bins[1]);
            r.heat = ToFloats(bins[2]);
            r.cool = ToFloats(bins[3]);
            return r;
        }

        static float[] ToFloats(byte[] b)
        {
            if (b == null) return null;
            var f = new float[b.Length / 4];
            Buffer.BlockCopy(b, 0, f, 0, f.Length * 4);
            return f;
        }

        /// <summary>Index of the zone with the largest annual ideal-loads heating + cooling (the conditioned room),
        /// or -1 when no zone has any load. Picked from the results, not from zone names.</summary>
        public int MostConditionedZone()
        {
            if (heat == null || cool == null) return -1;
            int best = -1; double bestSum = 0;
            for (int z = 0; z < meta.zones.Length; z++)
            {
                double sum = 0;
                for (int h = 0; h < Hours; h++)
                {
                    float a = Get(heat, z, h), c = Get(cool, z, h);
                    if (!float.IsNaN(a)) sum += Mathf.Abs(a);
                    if (!float.IsNaN(c)) sum += Mathf.Abs(c);
                }
                if (sum > bestSum) { bestSum = sum; best = z; }
            }
            return best;
        }

        public float Get(float[] a, int index, int h)
        {
            if (a == null || index < 0) return float.NaN;
            int i = index * meta.hours + Mathf.Clamp(h, 0, meta.hours - 1);
            return i < a.Length ? a[i] : float.NaN;
        }

        static readonly string[] Mon = { "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec" };
        public string Label(int h)
        {
            h = Mathf.Clamp(h, 0, meta.hours - 1);
            return $"{Mon[meta.month[h] - 1]} {meta.day[h]:00}  {meta.hour[h] - 1:00}:00-{meta.hour[h]:00}:00";
        }
        public float Outdoor(int h) => meta.outdoor != null && h >= 0 && h < meta.outdoor.Length ? meta.outdoor[h] : float.NaN;

        /// <summary>Coldest outdoor hour in January and hottest July 15:00-16:00 hour, the same picks as export_results.py.</summary>
        public int ColdJanuaryHour()
        {
            int best = 0; float v = float.MaxValue;
            for (int h = 0; h < Hours; h++) if (meta.month[h] == 1 && Outdoor(h) < v) { v = Outdoor(h); best = h; }
            return best;
        }
        public int HotJulyAfternoon()
        {
            int best = 0; float v = float.MinValue;
            for (int h = 0; h < Hours; h++) if (meta.month[h] == 7 && meta.hour[h] == 16 && Outdoor(h) > v) { v = Outdoor(h); best = h; }
            return best;
        }
    }

    /// <summary>Reads one file from StreamingAssets with UnityWebRequest (works in WebGL, where it is a URL).</summary>
    public static class StreamingFile
    {
        public static string Url(string name)
        {
            var root = Application.streamingAssetsPath;
            if (root.Contains("://")) return root.TrimEnd('/') + "/" + name;
            return new Uri(Path.Combine(root, name)).AbsoluteUri; // file:// in the Editor
        }

        public static IEnumerator Fetch(string name, Action<byte[]> done)
        {
            using (var req = UnityWebRequest.Get(Url(name)))
            {
                yield return req.SendWebRequest();
                if (req.result != UnityWebRequest.Result.Success)
                {
                    Debug.LogWarning("[EPViewer] could not load " + Url(name) + ": " + req.error);
                    done(null);
                }
                else done(req.downloadHandler.data);
            }
        }
    }

    public static class TempColors
    {
        public const float Min = -25f, Max = 45f;
        // purple/navy below freezing, blue cold, green comfortable 20-24 C, yellow to red hot
        public static Color For(float t)
        {
            if (float.IsNaN(t)) return Color.gray;
            if (t < 0f) return Color.Lerp(new Color(0.35f, 0.0f, 0.55f), new Color(0.05f, 0.1f, 0.6f), Mathf.InverseLerp(Min, 0f, t));
            if (t < 20f) return Color.Lerp(new Color(0.05f, 0.25f, 0.95f), new Color(0.35f, 0.85f, 1f), Mathf.InverseLerp(0f, 20f, t));
            if (t <= 24f) return Color.Lerp(new Color(0.2f, 0.8f, 0.3f), new Color(0.45f, 0.9f, 0.2f), Mathf.InverseLerp(20f, 24f, t));
            if (t < 28f) return Color.Lerp(new Color(1f, 0.85f, 0.1f), new Color(1f, 0.45f, 0.05f), Mathf.InverseLerp(24f, 28f, t));
            return Color.Lerp(new Color(1f, 0.3f, 0.05f), new Color(0.7f, 0f, 0f), Mathf.InverseLerp(28f, Max, t));
        }

        public static Texture2D Legend(int w = 256, int h = 16)
        {
            var tex = new Texture2D(w, h) { wrapMode = TextureWrapMode.Clamp };
            for (int x = 0; x < w; x++)
            {
                var c = For(Mathf.Lerp(Min, Max, x / (w - 1f)));
                for (int y = 0; y < h; y++) tex.SetPixel(x, y, c);
            }
            tex.Apply();
            return tex;
        }
    }
}
