using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.InputSystem;

namespace EPViewer
{
    /// <summary>
    /// Nicer HUD fonts where the platform has them. Desktop players and the Editor ask the OS for
    /// Segoe UI (then Inter, Roboto, Helvetica, Arial). WebGL has no OS fonts, so it keeps Unity's
    /// built-in font and nothing breaks.
    /// </summary>
    public static class HudFonts
    {
        static Font _main;
        static bool _tried;

        public static Font Main { get { Load(); return _main; } }
        // One dynamic OS font only: a second one (a mono face) made IMGUI draw stale strings.
        public static Font Mono => Main;

        static void Load()
        {
            if (_tried) return;
            _tried = true;
#if !UNITY_WEBGL || UNITY_EDITOR
            try
            {
                var installed = new HashSet<string>(Font.GetOSInstalledFontNames());
                string Pick(params string[] names) { foreach (var n in names) if (installed.Contains(n)) return n; return null; }
                var main = Pick("Segoe UI", "Inter", "Roboto", "Helvetica Neue", "Helvetica", "Arial");
                if (main != null) _main = Font.CreateDynamicFontFromOSFont(main, 16);
            }
            catch (Exception e) { Debug.LogWarning("[EPViewer] OS fonts unavailable, using the built-in font: " + e.Message); }
#endif
        }

        /// <summary>Apply the main font to a style when one was found; leave the skin font otherwise.</summary>
        public static GUIStyle With(GUIStyle s, bool mono = false)
        {
            var f = mono ? Mono : Main;
            if (f) s.font = f;
            return s;
        }
    }

    /// <summary>
    /// BAS-style analytics popup in the look of Open-FDD's trend and distribution views:
    /// a dark slate window with a zone air temperature trend (setpoint and deadband reference,
    /// heating-active shading, live playback cursor) and a box-and-whisker summary of the loaded
    /// annual results. Everything is drawn at runtime (IMGUI plus one procedural Texture2D), so the
    /// scene and material assets stay untouched. It is added to the viewer object at load time.
    ///
    /// Open it by clicking the ZONE TEMP card or the Trend / Box plot buttons on the dashboard,
    /// or with T (trend) and B (box plot). Esc or the close button hides it. Clicking inside the
    /// trend moves playback to that hour.
    ///
    /// The data are the saved hourly EnergyPlus results (zone air, outdoor dry-bulb, delivered
    /// sensible heating). The setpoint and deadband lines are the Lesson 04 CDL thermostat's
    /// 21.0 C and plus or minus 0.5 K; they are a reference, not something the annual run used.
    /// </summary>
    public class AnalyticsPopup : MonoBehaviour
    {
        public enum Tab { Trend, Distribution }
        public enum Range { Week, Month, Year }

        public static AnalyticsPopup Instance { get; private set; }
        public static bool PointerOver;

        public ResultsPlayer player;
        public bool open;
        public Tab tab = Tab.Trend;
        public Range range = Range.Year;
        public float setpointC = 21.0f, halfBandK = 0.5f;
        const float HeatingActiveKW = 0.001f;  // 1 W, same threshold as the dashboard

        // Open-FDD / BAS dark slate palette
        static readonly Color Bg = Hex(0x0b1220), Panel = Hex(0x111a2e), Plot = Hex(0x0f172a), Grid = Hex(0x23324d),
            Border = Hex(0x2c3e5f), Text = Hex(0xe2e8f0), Muted = Hex(0x94a3b8), Sky = Hex(0x38bdf8), Amber = Hex(0xf59e0b),
            HeatRed = Hex(0xef4444), Teal = Hex(0x2dd4bf), Violet = Hex(0xa78bfa), Cursor = Hex(0xf8fafc);

        Texture2D white, dot, chart;
        Color32[] buf;
        const int TexW = 1600, TexH = 520;
        GUIStyle win, title, label, small, mono, tabOn, tabOff, btn, tagStyle, value;
        float styleScale = -1f;
        Rect windowRect;
        // trend cache
        int cZone = -2, cH0 = -1, cH1 = -1; Range cRange; float lo, hi, tick;
        // stats cache
        int sZone = -2;
        readonly List<BoxStats> stats = new List<BoxStats>();

        static Color Hex(int rgb) => new Color(((rgb >> 16) & 255) / 255f, ((rgb >> 8) & 255) / 255f, (rgb & 255) / 255f, 1f);

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Attach()
        {
            var p = FindAnyObjectByType<ResultsPlayer>();
            if (p && !p.GetComponent<AnalyticsPopup>()) p.gameObject.AddComponent<AnalyticsPopup>().player = p;
        }

        void Awake() { Instance = this; if (!player) player = GetComponent<ResultsPlayer>(); }
        void OnDestroy() { if (Instance == this) Instance = null; PointerOver = false; }

        public static void Toggle(Tab t)
        {
            var i = Instance; if (!i) return;
            if (i.open && i.tab == t) i.open = false; else { i.open = true; i.tab = t; }
        }
        public static void Show(Tab t) { var i = Instance; if (!i) return; i.open = true; i.tab = t; }
        public static void Hide() { var i = Instance; if (i) i.open = false; }

        void Update()
        {
            var k = Keyboard.current;
            if (k == null) return;
            if (k.tKey.wasPressedThisFrame) Toggle(Tab.Trend);
            if (k.bKey.wasPressedThisFrame) Toggle(Tab.Distribution);
            if (k.escapeKey.wasPressedThisFrame) open = false;
        }

        // ---------------------------------------------------------------- styles
        void EnsureStyles()
        {
            float s = HudMetrics.Scale;
            if (win != null && Mathf.Abs(styleScale - s) < 0.01f) return;
            styleScale = s;
            int F(float px) => Mathf.Max(11, Mathf.RoundToInt(px * s));
            if (!white)
            {
                white = Texture2D.whiteTexture;
                const int S = 32;
                dot = new Texture2D(S, S, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
                for (int y = 0; y < S; y++) for (int x = 0; x < S; x++)
                {
                    float d = Vector2.Distance(new Vector2(x + 0.5f, y + 0.5f), new Vector2(S / 2f, S / 2f));
                    dot.SetPixel(x, y, new Color(1, 1, 1, Mathf.Clamp01(S / 2f - d)));
                }
                dot.Apply();
            }
            var bgTex = new Texture2D(1, 1); bgTex.SetPixel(0, 0, Bg); bgTex.Apply();
            win = new GUIStyle { normal = { background = bgTex }, padding = new RectOffset(0, 0, 0, 0) };
            title = HudFonts.With(new GUIStyle(GUI.skin.label) { fontSize = F(19), fontStyle = FontStyle.Bold, richText = true, normal = { textColor = Text } });
            label = HudFonts.With(new GUIStyle(GUI.skin.label) { fontSize = F(13), richText = true, normal = { textColor = Text } });
            small = HudFonts.With(new GUIStyle(GUI.skin.label) { fontSize = F(12), wordWrap = true, richText = true, normal = { textColor = Muted } });
            mono = HudFonts.With(new GUIStyle(GUI.skin.label) { fontSize = F(12), normal = { textColor = Text } }, true);
            value = HudFonts.With(new GUIStyle(GUI.skin.label) { fontSize = F(12), alignment = TextAnchor.MiddleRight, normal = { textColor = Text } }, true);
            tagStyle = HudFonts.With(new GUIStyle(GUI.skin.label) { fontSize = F(12), fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleCenter, normal = { textColor = Bg } });
            btn = HudFonts.With(new GUIStyle(GUI.skin.button) { fontSize = F(13), fontStyle = FontStyle.Bold });
            tabOff = HudFonts.With(new GUIStyle(GUI.skin.label) { fontSize = F(14), fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleCenter, normal = { textColor = Muted } });
            tabOn = new GUIStyle(tabOff) { normal = { textColor = Text } };
        }

        void Fill(Rect r, Color c) { var o = GUI.color; GUI.color = c; GUI.DrawTexture(r, white); GUI.color = o; }
        void Frame(Rect r, Color fill, Color border) { Fill(r, border); Fill(new Rect(r.x + 1, r.y + 1, r.width - 2, r.height - 2), fill); }
        void Dot(Vector2 c, float size, Color col) { var o = GUI.color; GUI.color = col; GUI.DrawTexture(new Rect(c.x - size / 2, c.y - size / 2, size, size), dot); GUI.color = o; }

        int ZoneIndex()
        {
            var z = player ? player.HudZone : null;
            return z ? z.resultIndex : -1;
        }

        // ---------------------------------------------------------------- GUI
        void OnGUI()
        {
            if (!open || !player || !player.showUI || player.data == null) { PointerOver = false; return; }
            EnsureStyles();
            float s = HudMetrics.Scale;
            float w = Mathf.Min(1060f * s, Screen.width * 0.9f), h = Mathf.Min(640f * s, Screen.height * 0.84f);
            windowRect = new Rect((Screen.width - w) * 0.5f, (Screen.height - h) * 0.42f, w, h);
            GUI.depth = -100;
            GUI.Window(0x4f46, windowRect, DrawWindow, GUIContent.none, win);
            PointerOver = windowRect.Contains(Event.current.mousePosition);
        }

        void DrawWindow(int id)
        {
            float s = HudMetrics.Scale, W = windowRect.width, H = windowRect.height, pad = 16f * s;
            Frame(new Rect(0, 0, W, H), Bg, Border);
            Fill(new Rect(1, 1, W - 2, 3f * s), Teal);
            var zone = player.HudZone;
            string zname = zone ? zone.zoneName : "--";
            GUI.Label(new Rect(pad, 10f * s, W * 0.55f, 30f * s),
                "<color=#2dd4bf>ANALYTICS</color>  ·  " + zname + (tab == Tab.Trend ? "  ·  zone air temperature trend" : "  ·  distribution"), title);
            if (GUI.Button(new Rect(W - pad - 36f * s, 10f * s, 36f * s, 28f * s), "X", btn)) open = false;

            // tabs
            float tx = pad, ty = 46f * s, tw = 130f * s, th = 30f * s;
            if (TabButton(new Rect(tx, ty, tw, th), "Trend  (T)", tab == Tab.Trend)) tab = Tab.Trend;
            if (TabButton(new Rect(tx + tw + 6f * s, ty, tw + 20f * s, th), "Box plot  (B)", tab == Tab.Distribution)) tab = Tab.Distribution;
            Fill(new Rect(pad, ty + th, W - 2 * pad, 1), Border);

            var body = new Rect(pad, ty + th + 12f * s, W - 2 * pad, H - (ty + th + 12f * s) - pad);
            if (tab == Tab.Trend) DrawTrend(body, zone ? zone.resultIndex : -1);
            else DrawBoxes(body, zone ? zone.resultIndex : -1);
        }

        bool TabButton(Rect r, string text, bool on)
        {
            if (on) { Fill(r, Panel); Fill(new Rect(r.x, r.yMax - 3f * HudMetrics.Scale, r.width, 3f * HudMetrics.Scale), Teal); }
            return GUI.Button(r, text, on ? tabOn : tabOff);
        }

        // ---------------------------------------------------------------- trend
        void WindowFor(int hours, out int h0, out int h1)
        {
            int cur = player.CurrentHour;
            switch (range)
            {
                case Range.Week:
                    h0 = Mathf.Clamp((cur - 84) / 24 * 24, 0, Mathf.Max(0, hours - 168)); h1 = Mathf.Min(hours, h0 + 168); break;
                case Range.Month:
                    h0 = Mathf.Clamp((cur - 360) / 168 * 168, 0, Mathf.Max(0, hours - 720)); h1 = Mathf.Min(hours, h0 + 720); break;
                default: h0 = 0; h1 = hours; break;
            }
        }

        void DrawTrend(Rect body, int zi)
        {
            float s = HudMetrics.Scale;
            var d = player.data;
            // range buttons
            float bw = 84f * s, bh = 28f * s, bx = body.xMax - 3 * (bw + 6f * s);
            foreach (Range r in Enum.GetValues(typeof(Range)))
            {
                var old = GUI.backgroundColor; GUI.backgroundColor = r == range ? Teal : Panel;
                if (GUI.Button(new Rect(bx, body.y, bw, bh), r.ToString(), btn)) range = r;
                GUI.backgroundColor = old; bx += bw + 6f * s;
            }
            // legend
            float lx = body.x, ly = body.y + 6f * s;
            lx = Legend(lx, ly, Sky, "Zone air temp", false);
            lx = Legend(lx, ly, Amber, $"Setpoint {setpointC:0.0} °C", false);
            lx = Legend(lx, ly, new Color(Amber.r, Amber.g, Amber.b, 0.35f), $"Deadband {setpointC - halfBandK:0.0}-{setpointC + halfBandK:0.0} °C", true);
            Legend(lx, ly, new Color(HeatRed.r, HeatRed.g, HeatRed.b, 0.55f), "Heating active (delivered heat over 1 W)", true);

            if (zi < 0) { GUI.Label(new Rect(body.x, body.y + 50f * s, body.width, 30f * s), "This zone has no stored results.", label); return; }
            WindowFor(d.Hours, out int h0, out int h1);
            if (zi != cZone || h0 != cH0 || h1 != cH1 || range != cRange) RebuildTrend(zi, h0, h1);

            float left = 58f * s, bottom = 54f * s, top = 44f * s;
            var plot = new Rect(body.x + left, body.y + top, body.width - left - 8f * s, body.height - top - bottom);
            Frame(new Rect(plot.x - 1, plot.y - 1, plot.width + 2, plot.height + 2), Plot, Border);
            GUI.DrawTexture(plot, chart);
            float Y(float t) => plot.yMax - (t - lo) / (hi - lo) * plot.height;
            float X(float hr) => plot.x + (hr - h0) / Mathf.Max(1f, h1 - h0) * plot.width;

            // y labels
            for (float t = Mathf.Ceil(lo / tick) * tick; t <= hi + 1e-3f; t += tick)
                GUI.Label(new Rect(body.x, Y(t) - 9f * s, left - 8f * s, 18f * s), t.ToString(tick < 1f ? "0.0" : "0"), value);
            var vlab = new GUIStyle(small) { alignment = TextAnchor.MiddleCenter, wordWrap = false };
            GUI.Label(new Rect(body.x - 4f * s, plot.y - 22f * s, left, 18f * s), "°C", vlab);
            // x labels at day / week-ish / month boundaries
            int lastLabelX = -9999;
            for (int hr = h0; hr < h1; hr++)
            {
                bool edge = range == Range.Year ? d.meta.day[hr] == 1 && d.meta.hour[hr] == 1
                    : range == Range.Month ? d.meta.hour[hr] == 1 && (d.meta.day[hr] % 5 == 1)
                    : d.meta.hour[hr] == 1;
                if (!edge) continue;
                float x = X(hr);
                if (x - lastLabelX < 56f * s) continue;
                lastLabelX = (int)x;
                Fill(new Rect(x, plot.yMax, 1, 6f * s), Muted);
                string txt = range == Range.Year ? Mon[d.meta.month[hr] - 1] : $"{Mon[d.meta.month[hr] - 1]} {d.meta.day[hr]:00}";
                GUI.Label(new Rect(x - 40f * s, plot.yMax + 6f * s, 80f * s, 18f * s), txt, vlab);
            }
            GUI.Label(new Rect(plot.x, plot.yMax + 26f * s, plot.width, 18f * s),
                $"Model time, hourly EnergyPlus results ({range.ToString().ToLower()} view, hours {h0 + 1}-{h1} of {d.Hours})", vlab);

            // live playback cursor
            int cur = player.CurrentHour;
            if (cur >= h0 && cur < h1)
            {
                float cx = X(cur + 0.5f);
                Fill(new Rect(cx - 1f, plot.y, 2f, plot.height), Cursor);
                float t = d.Get(d.zoneTemps, zi, cur), heat = d.Get(d.heat, zi, cur);
                if (!float.IsNaN(t)) { Dot(new Vector2(cx, Y(t)), 12f * s, Bg); Dot(new Vector2(cx, Y(t)), 9f * s, Cursor); }
                string txt = $"{d.Label(cur)}   {(float.IsNaN(t) ? "--" : t.ToString("0.0"))} °C   heat {(float.IsNaN(heat) ? "--" : (heat * 1000f).ToString("0"))} W";
                var size = tagStyle.CalcSize(new GUIContent(txt)); size.x += 16f * s; size.y += 6f * s;
                float tx = Mathf.Clamp(cx - size.x / 2, plot.x, plot.xMax - size.x);
                Fill(new Rect(tx, plot.y + 4f * s, size.x, size.y), Cursor);
                GUI.Label(new Rect(tx, plot.y + 4f * s, size.x, size.y), txt, tagStyle);
            }

            // click to seek
            var e = Event.current;
            if (e.type == EventType.MouseDown && e.button == 0 && plot.Contains(e.mousePosition))
            {
                int hr = Mathf.Clamp(h0 + Mathf.FloorToInt((e.mousePosition.x - plot.x) / plot.width * (h1 - h0)), 0, d.Hours - 1);
                player.SetHour(hr);
                e.Use();
            }
        }

        static readonly string[] Mon = { "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec" };

        float Legend(float x, float y, Color c, string text, bool box)
        {
            float s = HudMetrics.Scale;
            if (box) Fill(new Rect(x, y + 3f * s, 16f * s, 12f * s), c);
            else Fill(new Rect(x, y + 8f * s, 18f * s, 3f * s), c);
            var size = label.CalcSize(new GUIContent(text));
            GUI.Label(new Rect(x + 22f * s, y, size.x + 4f, 20f * s), text, label);
            return x + 22f * s + size.x + 18f * s;
        }

        void RebuildTrend(int zi, int h0, int h1)
        {
            cZone = zi; cH0 = h0; cH1 = h1; cRange = range;
            var d = player.data;
            if (!chart) chart = new Texture2D(TexW, TexH, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Bilinear };
            buf ??= new Color32[TexW * TexH];
            float mn = setpointC - halfBandK, mx = setpointC + halfBandK;
            for (int hr = h0; hr < h1; hr++)
            {
                float t = d.Get(d.zoneTemps, zi, hr);
                if (float.IsNaN(t)) continue;
                mn = Mathf.Min(mn, t); mx = Mathf.Max(mx, t);
            }
            float span = Mathf.Max(2f, mx - mn);
            tick = span <= 4f ? 0.5f : span <= 10f ? 1f : span <= 24f ? 2f : 5f;
            lo = Mathf.Floor((mn - 0.08f * span) / tick) * tick;
            hi = Mathf.Ceil((mx + 0.08f * span) / tick) * tick;
            int Yp(float t) => Mathf.Clamp(Mathf.RoundToInt((t - lo) / (hi - lo) * (TexH - 1)), 0, TexH - 1);

            Color32 bg = Plot, grid = Grid, sky = Sky, amber = Amber;
            for (int i = 0; i < buf.Length; i++) buf[i] = bg;
            int n = Mathf.Max(1, h1 - h0);
            // heating-active shading, full height
            var heatCol = new Color(HeatRed.r, HeatRed.g, HeatRed.b, 0.09f);
            var heatStrip = new Color(HeatRed.r, HeatRed.g, HeatRed.b, 0.85f);
            for (int x = 0; x < TexW; x++)
            {
                int a = h0 + x * n / TexW, b = Mathf.Max(a + 1, h0 + (x + 1) * n / TexW);
                bool on = false;
                for (int hr = a; hr < b && !on; hr++) { float q = d.Get(d.heat, zi, hr); on = !float.IsNaN(q) && q > HeatingActiveKW; }
                if (!on) continue;
                for (int y = 0; y < TexH; y++) Blend(x, y, heatCol);
                for (int y = 0; y < 10; y++) Blend(x, y, heatStrip);
            }
            // horizontal grid
            for (float t = Mathf.Ceil(lo / tick) * tick; t <= hi + 1e-3f; t += tick)
            { int y = Yp(t); for (int x = 0; x < TexW; x++) buf[y * TexW + x] = grid; }
            // vertical grid at day (week view), 5-day (month) or month (year) boundaries
            for (int hr = h0; hr < h1; hr++)
            {
                bool edge = range == Range.Year ? d.meta.day[hr] == 1 && d.meta.hour[hr] == 1
                    : range == Range.Month ? d.meta.hour[hr] == 1 && (d.meta.day[hr] % 5 == 1)
                    : d.meta.hour[hr] == 1;
                if (!edge) continue;
                int x = (hr - h0) * TexW / n;
                for (int y = 0; y < TexH; y++) buf[y * TexW + x] = grid;
            }
            // deadband band and dashed setpoint
            var band = new Color(Amber.r, Amber.g, Amber.b, 0.13f);
            for (int y = Yp(setpointC - halfBandK); y <= Yp(setpointC + halfBandK); y++) for (int x = 0; x < TexW; x++) Blend(x, y, band);
            foreach (float edgeT in new[] { setpointC - halfBandK, setpointC + halfBandK })
            { int y = Yp(edgeT); for (int x = 0; x < TexW; x++) if (x % 6 < 3) Blend(x, y, new Color(Amber.r, Amber.g, Amber.b, 0.5f)); }
            int sy = Yp(setpointC);
            for (int x = 0; x < TexW; x++) if (x % 18 < 11) for (int dy = -1; dy <= 1; dy++) buf[Mathf.Clamp(sy + dy, 0, TexH - 1) * TexW + x] = amber;
            // zone air line: min/max envelope per column, joined to the previous column, 3 px thick
            int prevLo = -1, prevHi = -1;
            for (int x = 0; x < TexW; x++)
            {
                int a = h0 + x * n / TexW, b = Mathf.Max(a + 1, h0 + (x + 1) * n / TexW);
                // linear interpolation between hourly points when zoomed in
                float fx = h0 + (x + 0.5f) * n / (float)TexW - 0.5f;
                float cmin = float.MaxValue, cmax = float.MinValue;
                if (b - a <= 1)
                {
                    int i0 = Mathf.Clamp(Mathf.FloorToInt(fx), h0, h1 - 1), i1 = Mathf.Min(i0 + 1, h1 - 1);
                    float t0 = d.Get(d.zoneTemps, zi, i0), t1 = d.Get(d.zoneTemps, zi, i1);
                    if (float.IsNaN(t0) || float.IsNaN(t1)) { prevLo = prevHi = -1; continue; }
                    float v = Mathf.Lerp(t0, t1, Mathf.Clamp01(fx - i0));
                    cmin = cmax = v;
                }
                else
                {
                    for (int hr = a; hr < b; hr++) { float t = d.Get(d.zoneTemps, zi, hr); if (float.IsNaN(t)) continue; cmin = Mathf.Min(cmin, t); cmax = Mathf.Max(cmax, t); }
                    if (cmin > cmax) { prevLo = prevHi = -1; continue; }
                }
                int ylo = Yp(cmin), yhi = Yp(cmax);
                int ya = prevLo < 0 ? ylo : Mathf.Min(ylo, prevHi), yb = prevHi < 0 ? yhi : Mathf.Max(yhi, prevLo);
                for (int y = Mathf.Max(0, ya - 1); y <= Mathf.Min(TexH - 1, yb + 1); y++) buf[y * TexW + x] = sky;
                prevLo = ylo; prevHi = yhi;
            }
            chart.SetPixels32(buf);
            chart.Apply(false);
        }

        void Blend(int x, int y, Color c)
        {
            int i = y * TexW + x;
            Color o = buf[i];
            buf[i] = new Color(Mathf.Lerp(o.r, c.r, c.a), Mathf.Lerp(o.g, c.g, c.a), Mathf.Lerp(o.b, c.b, c.a), 1f);
        }

        // ---------------------------------------------------------------- box plot
        public class BoxStats
        {
            public string name, units; public Color color; public int n;
            public float min, q1, median, q3, max, mean, lowWhisker, highWhisker; public float[] outliers;
            public float Iqr => q3 - q1;
        }

        public static BoxStats Summarize(string name, string units, Color color, List<float> v)
        {
            var b = new BoxStats { name = name, units = units, color = color, n = v.Count };
            if (v.Count == 0) { b.min = b.q1 = b.median = b.q3 = b.max = b.mean = b.lowWhisker = b.highWhisker = float.NaN; b.outliers = new float[0]; return b; }
            v.Sort();
            float Q(float p) { float k = (v.Count - 1) * p; int f = Mathf.FloorToInt(k), c = Mathf.Min(f + 1, v.Count - 1); return Mathf.Lerp(v[f], v[c], k - f); }
            b.min = v[0]; b.max = v[v.Count - 1]; b.q1 = Q(0.25f); b.median = Q(0.5f); b.q3 = Q(0.75f);
            double sum = 0; foreach (var x in v) sum += x; b.mean = (float)(sum / v.Count);
            float lo = b.q1 - 1.5f * b.Iqr, hi = b.q3 + 1.5f * b.Iqr;
            b.lowWhisker = b.max; b.highWhisker = b.min;
            var outs = new List<float>();
            foreach (var x in v)
            {
                if (x < lo || x > hi) { outs.Add(x); continue; }
                b.lowWhisker = Mathf.Min(b.lowWhisker, x); b.highWhisker = Mathf.Max(b.highWhisker, x);
            }
            b.outliers = outs.ToArray();
            return b;
        }

        void BuildStats(int zi)
        {
            sZone = zi; stats.Clear();
            var d = player.data;
            var zone = new List<float>(); var zoneHeat = new List<float>(); var oat = new List<float>(); var heatOn = new List<float>();
            for (int h = 0; h < d.Hours; h++)
            {
                float t = d.Get(d.zoneTemps, zi, h), q = d.Get(d.heat, zi, h), o = d.Outdoor(h);
                if (!float.IsNaN(t)) zone.Add(t);
                if (!float.IsNaN(o)) oat.Add(o);
                if (!float.IsNaN(q) && q > HeatingActiveKW) { heatOn.Add(q * 1000f); if (!float.IsNaN(t)) zoneHeat.Add(t); }
            }
            stats.Add(Summarize("Zone air", "°C", Sky, zone));
            stats.Add(Summarize("Zone air, heating hours", "°C", Violet, zoneHeat));
            stats.Add(Summarize("Outdoor dry-bulb", "°C", Teal, oat));
            stats.Add(Summarize("Delivered heat, heating hours", "W", HeatRed, heatOn));
        }

        void DrawBoxes(Rect body, int zi)
        {
            float s = HudMetrics.Scale;
            if (zi < 0) { GUI.Label(new Rect(body.x, body.y, body.width, 30f * s), "This zone has no stored results.", label); return; }
            if (zi != sZone) BuildStats(zi);
            var d = player.data;
            GUI.Label(new Rect(body.x, body.y, body.width, 20f * s),
                $"Full loaded dataset: {d.Hours} hourly EnergyPlus results. Box = Q1 to Q3 (IQR), line = median, whiskers = 1.5 IQR, dots = outliers, diamond = mean.", small);

            float tableH = 150f * s;
            var area = new Rect(body.x, body.y + 28f * s, body.width, body.height - 28f * s - tableH - 10f * s);
            var tempArea = new Rect(area.x, area.y, area.width * 0.70f, area.height);
            var heatArea = new Rect(area.x + area.width * 0.73f, area.y, area.width * 0.27f, area.height);
            float tlo = float.MaxValue, thi = float.MinValue;
            for (int i = 0; i < 3; i++) if (stats[i].n > 0) { tlo = Mathf.Min(tlo, stats[i].min); thi = Mathf.Max(thi, stats[i].max); }
            tlo = Mathf.Min(tlo, setpointC - halfBandK); thi = Mathf.Max(thi, setpointC + halfBandK);
            float tt = Nice(thi - tlo); tlo = Mathf.Floor(tlo / tt) * tt; thi = Mathf.Ceil(thi / tt) * tt;
            var hs = stats[3];
            float hhi = hs.n > 0 ? hs.max : 1000f, ht = Nice(hhi); hhi = Mathf.Ceil(hhi / ht) * ht;

            BoxPanel(tempArea, "Temperatures (°C)", tlo, thi, tt, "0", stats.GetRange(0, 3), true);
            BoxPanel(heatArea, "Delivered heat (W)", 0f, hhi, ht, "0", stats.GetRange(3, 1), false);

            // table
            var tr = new Rect(body.x, body.yMax - tableH, body.width, tableH);
            Frame(tr, Panel, Border);
            string[] cols = { "series", "n", "min", "Q1", "median", "Q3", "max", "mean", "IQR", "outliers" };
            float[] widths = { 0.27f, 0.07f, 0.08f, 0.08f, 0.09f, 0.08f, 0.08f, 0.08f, 0.08f, 0.09f };
            float rowH = (tableH - 8f * s) / 5f, x0 = tr.x + 10f * s, colW = tr.width - 20f * s;
            float cx = x0;
            var head = new GUIStyle(value) { normal = { textColor = Muted } };
            var headL = new GUIStyle(small) { alignment = TextAnchor.MiddleLeft, wordWrap = false };
            for (int c = 0; c < cols.Length; c++) { GUI.Label(new Rect(cx, tr.y + 4f * s, widths[c] * colW - 6f * s, rowH), cols[c], c == 0 ? headL : head); cx += widths[c] * colW; }
            for (int r = 0; r < stats.Count; r++)
            {
                var b = stats[r]; float y = tr.y + 4f * s + rowH * (r + 1);
                if (r % 2 == 0) Fill(new Rect(tr.x + 1, y, tr.width - 2, rowH), new Color(1, 1, 1, 0.03f));
                cx = x0;
                Fill(new Rect(cx, y + rowH * 0.5f - 5f * s, 10f * s, 10f * s), b.color);
                GUI.Label(new Rect(cx + 16f * s, y, widths[0] * colW - 16f * s, rowH), $"{b.name} ({b.units})", new GUIStyle(label) { alignment = TextAnchor.MiddleLeft });
                cx += widths[0] * colW;
                string F1(float v) => float.IsNaN(v) ? "--" : b.units == "W" ? v.ToString("0") : v.ToString("0.0");
                string[] vals = { b.n.ToString(), F1(b.min), F1(b.q1), F1(b.median), F1(b.q3), F1(b.max), F1(b.mean), F1(b.Iqr), b.outliers.Length.ToString() };
                for (int c = 0; c < vals.Length; c++) { GUI.Label(new Rect(cx, y, widths[c + 1] * colW - 6f * s, rowH), vals[c], value); cx += widths[c + 1] * colW; }
            }
        }

        static float Nice(float span)
        {
            float raw = Mathf.Max(1e-3f, span) / 6f, mag = Mathf.Pow(10f, Mathf.Floor(Mathf.Log10(raw))), f = raw / mag;
            return (f < 1.5f ? 1f : f < 3f ? 2f : f < 7f ? 5f : 10f) * mag;
        }

        void BoxPanel(Rect r, string heading, float vlo, float vhi, float vtick, string fmt, List<BoxStats> boxes, bool showSetpoint)
        {
            float s = HudMetrics.Scale;
            Frame(r, Plot, Border);
            GUI.Label(new Rect(r.x + 10f * s, r.y + 4f * s, r.width, 20f * s), heading, label);
            float left = 52f * s;
            var p = new Rect(r.x + left, r.y + 30f * s, r.width - left - 12f * s, r.height - 30f * s - 40f * s);
            float Y(float v) => p.yMax - (v - vlo) / (vhi - vlo) * p.height;
            for (float v = vlo; v <= vhi + 1e-3f; v += vtick)
            {
                Fill(new Rect(p.x, Y(v), p.width, 1), Grid);
                GUI.Label(new Rect(r.x, Y(v) - 9f * s, left - 8f * s, 18f * s), v.ToString(fmt), value);
            }
            if (showSetpoint)
            {
                var band = new Color(Amber.r, Amber.g, Amber.b, 0.14f);
                Fill(new Rect(p.x, Y(setpointC + halfBandK), p.width, Y(setpointC - halfBandK) - Y(setpointC + halfBandK)), band);
                for (float x = p.x; x < p.xMax; x += 14f * s) Fill(new Rect(x, Y(setpointC) - 1f, 8f * s, 2f), Amber);
                var sl = new GUIStyle(small) { alignment = TextAnchor.LowerRight, wordWrap = false, normal = { textColor = Amber } };
                GUI.Label(new Rect(p.x, Y(setpointC + halfBandK) - 18f * s, p.width - 4f * s, 16f * s), $"CDL setpoint {setpointC:0.0} °C ± {halfBandK:0.0} K", sl);
            }
            int n = boxes.Count; float slot = p.width / n;
            var cap = new GUIStyle(small) { alignment = TextAnchor.UpperCenter };
            for (int i = 0; i < n; i++)
            {
                var b = boxes[i];
                float cx = p.x + slot * (i + 0.5f), bw = Mathf.Min(slot * 0.42f, 110f * s);
                GUI.Label(new Rect(cx - slot / 2, p.yMax + 6f * s, slot, 34f * s), b.name, cap);
                if (b.n == 0) continue;
                var line = b.color;
                // whiskers
                Fill(new Rect(cx - 1f, Y(b.highWhisker), 2f, Y(b.q3) - Y(b.highWhisker)), line);
                Fill(new Rect(cx - 1f, Y(b.q1), 2f, Y(b.lowWhisker) - Y(b.q1)), line);
                Fill(new Rect(cx - bw * 0.3f, Y(b.highWhisker) - 1f, bw * 0.6f, 2f), line);
                Fill(new Rect(cx - bw * 0.3f, Y(b.lowWhisker) - 1f, bw * 0.6f, 2f), line);
                // IQR box
                var box = new Rect(cx - bw / 2, Y(b.q3), bw, Mathf.Max(2f, Y(b.q1) - Y(b.q3)));
                Fill(box, line);
                Fill(new Rect(box.x + 2f, box.y + 2f, box.width - 4f, Mathf.Max(0f, box.height - 4f)), new Color(line.r * 0.35f, line.g * 0.35f, line.b * 0.35f, 1f));
                Fill(new Rect(box.x, Y(b.median) - 1.5f, box.width, 3f), Cursor);
                // mean diamond
                var m = new Vector2(cx, Y(b.mean));
                var old = GUI.matrix; GUIUtility.RotateAroundPivot(45f, m);
                Fill(new Rect(m.x - 4f * s, m.y - 4f * s, 8f * s, 8f * s), Amber);
                GUI.matrix = old;
                // outliers (thinned so a long tail stays readable)
                int step = Mathf.Max(1, b.outliers.Length / 160);
                for (int k = 0; k < b.outliers.Length; k += step)
                    Dot(new Vector2(cx + ((k * 37) % 11 - 5) * 0.8f * s, Y(b.outliers[k])), 5f * s, new Color(line.r, line.g, line.b, 0.6f));
            }
        }
    }
}
