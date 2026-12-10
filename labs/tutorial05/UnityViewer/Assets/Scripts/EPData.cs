using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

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

        public static ResultsData Load(string dir)
        {
            var metaPath = Path.Combine(dir, "results_meta.json");
            if (!File.Exists(metaPath)) return null;
            var r = new ResultsData { meta = JsonUtility.FromJson<MetaJ>(File.ReadAllText(metaPath)) };
            for (int i = 0; i < r.meta.zones.Length; i++) r.zoneIndex[r.meta.zones[i].ToUpperInvariant()] = i;
            if (r.meta.surfaces != null)
                for (int i = 0; i < r.meta.surfaces.Length; i++) r.surfIndex[r.meta.surfaces[i].ToUpperInvariant()] = i;
            r.zoneTemps = ReadBin(Path.Combine(dir, "results_zone_temps.bin"));
            r.surfTemps = ReadBin(Path.Combine(dir, "results_surf_temps.bin"));
            r.heat = ReadBin(Path.Combine(dir, "results_heat.bin"));
            r.cool = ReadBin(Path.Combine(dir, "results_cool.bin"));
            return r;
        }

        static float[] ReadBin(string p)
        {
            if (!File.Exists(p)) return null;
            var b = File.ReadAllBytes(p);
            var f = new float[b.Length / 4];
            Buffer.BlockCopy(b, 0, f, 0, f.Length * 4);
            return f;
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
