using UnityEngine;

namespace EPViewer
{
    /// <summary>
    /// Thermostat-style instrument card in the look of the nf-boptest-sdk "thermostat" example:
    /// dark navy panel, green LCD with room temperature, model time and HVAC state, and a row of
    /// time-step dots. Teal marks the newest timestep whose values actually arrived (hourly results,
    /// or a live EnergyPlus timestep); amber marks the next one while the live stream is running and
    /// it has not arrived yet. The dots show progress only. Nothing here is interpolated or invented:
    /// unknown values are drawn as dashes.
    /// </summary>
    public class SimDotsHud : MonoBehaviour
    {
        public ResultsPlayer player;
        public LiveClient live;
        public bool fahrenheit = true;  // display only; all values stay in degC
        public const float DesignWidth = 560f;
        public static bool PointerOver;

        // design tokens from nf-boptest-sdk/examples/AGENTS.md
        static readonly Color Panel = Hex(0x101e34), Panel2 = Hex(0x152741), Line = Hex(0x24395a),
            Text = Hex(0xe2eaf4), Muted = Hex(0x93a7c1), Teal = Hex(0x2bb3a3), Teal2 = Hex(0x1d7f75),
            Amber = Hex(0xf2a93b), Red = Hex(0xe5484d), Lcd = Hex(0xa6d45e), LcdText = Hex(0x18260c), ModeBg = Hex(0x26391b);
        const float ActiveAboveKW = 0.001f;  // 1 W, like the thermostat's heatingActiveAbove

        Texture2D dot, white;
        GUIStyle h1, small, mono, lcdLabel, lcdTemp, lcdMono, modeStyle, button, badge, kpiValue;
        Rect rect;
        float styleScale = -1f;

        static Color Hex(int rgb) => new Color(((rgb >> 16) & 255) / 255f, ((rgb >> 8) & 255) / 255f, (rgb & 255) / 255f, 1f);

        void Awake()
        {
            fahrenheit = PlayerPrefs.GetInt("EPViewer.fahrenheit", 1) == 1;
            if (!player) player = GetComponent<ResultsPlayer>();
            if (!live) live = GetComponent<LiveClient>();
        }

        void EnsureStyles()
        {
            float s = HudMetrics.Scale;
            if (dot && h1 != null && kpiValue != null && Mathf.Abs(styleScale - s) < 0.01f) return;
            styleScale = s;
            int F(float px) => Mathf.Max(11, Mathf.RoundToInt(px * s));
            if (!dot)
            {
            const int S = 32;
            dot = new Texture2D(S, S, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Bilinear };
            for (int y = 0; y < S; y++)
                for (int x = 0; x < S; x++)
                {
                    float d = Vector2.Distance(new Vector2(x + 0.5f, y + 0.5f), new Vector2(S / 2f, S / 2f));
                    dot.SetPixel(x, y, new Color(1, 1, 1, Mathf.Clamp01(S / 2f - d)));
                }
            dot.Apply();
            white = Texture2D.whiteTexture;
            }
            h1 = new GUIStyle(GUI.skin.label) { fontSize = F(20), fontStyle = FontStyle.Bold, richText = true, normal = { textColor = Text } };
            kpiValue = new GUIStyle(h1) { fontSize = F(26), wordWrap = false };
            small = new GUIStyle(GUI.skin.label) { fontSize = F(13), wordWrap = true, normal = { textColor = Muted } };
            mono = new GUIStyle(small) { wordWrap = false };
            lcdLabel = new GUIStyle(GUI.skin.label) { fontSize = F(13), normal = { textColor = LcdText } };
            lcdTemp = new GUIStyle(GUI.skin.label) { fontSize = F(42), fontStyle = FontStyle.Bold, normal = { textColor = LcdText } };
            lcdMono = new GUIStyle(GUI.skin.label) { fontSize = F(14), normal = { textColor = LcdText } };
            modeStyle = new GUIStyle(GUI.skin.label) { fontSize = F(13), fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleCenter, normal = { textColor = Lcd } };
            badge = new GUIStyle(GUI.skin.label) { fontSize = F(12), alignment = TextAnchor.MiddleCenter };
            button = new GUIStyle(GUI.skin.button) { fontSize = F(14), fontStyle = FontStyle.Bold };
            foreach (var st in new[] { h1, kpiValue, small, modeStyle, badge, button }) HudFonts.With(st);
            foreach (var st in new[] { mono, lcdLabel, lcdTemp, lcdMono }) HudFonts.With(st, true);
        }

        void Fill(Rect r, Color c) { var old = GUI.color; GUI.color = c; GUI.DrawTexture(r, white); GUI.color = old; }
        void Frame(Rect r, Color fill, Color border)
        {
            Fill(r, border);
            Fill(new Rect(r.x + 1, r.y + 1, r.width - 2, r.height - 2), fill);
        }
        void Dot(Vector2 c, float size, Color col) { var old = GUI.color; GUI.color = col; GUI.DrawTexture(new Rect(c.x - size / 2, c.y - size / 2, size, size), dot); GUI.color = old; }

        string Temp(float c)
        {
            if (float.IsNaN(c)) return "--.-" + (fahrenheit ? "°F" : "°C");
            return fahrenheit ? (c * 9f / 5f + 32f).ToString("0.0") + "°F" : c.ToString("0.0") + "°C";
        }

        /// <summary>Dot count, the confirmed (teal) index, the pending (amber) index and a caption.</summary>
        void Dots(out int count, out int active, out int pending, out string caption)
        {
            count = 24; active = -1; pending = -1; caption = "No results loaded yet.";
            if (player.LiveOn && live && live.last != null)
            {
                var m = live.last;
                if (m.stepsPerHour <= 0) { count = 0; caption = "Live message has no timestep fields (update live_stream.py)."; return; }
                int n = m.stepsPerHour, minutes = 60 / n;
                count = 24 * n;
                // the timestep that ends at hour:minute is slot (minute-of-day / step length) - 1
                active = Mathf.Clamp((m.hour * 60 + m.minute) / minutes - 1, 0, count - 1);
                if (live.Pending) pending = (active + 1) % count;
                string src = m.source == "replay" ? "replay of hourly results" : "EnergyPlus Python API";
                caption = $"{live.messages} timesteps received ({minutes}-min steps, {src})" + (pending >= 0 ? " · next timestep pending" : live.streamStatus == "finished" ? " · run finished" : "");
                return;
            }
            var d = player.data;
            if (d == null) return;
            int h = player.CurrentHour;
            active = Mathf.Clamp(d.meta.hour[h] - 1, 0, 23);
            caption = $"Hour {h + 1} of {d.Hours} · SAVED ANNUAL REPLAY (hourly eplusout.sql, no CDL command)";
        }

        void Kpi(Rect r, string kicker, string value, string note, Color accent)
        {
            Frame(r, Panel2, Line);
            Fill(new Rect(r.x, r.y, 4f, r.height), accent);
            float s = HudMetrics.Scale;
            GUI.Label(new Rect(r.x + 12f * s, r.y + 6f * s, r.width - 16f * s, 18f * s), kicker, small);
            GUI.Label(new Rect(r.x + 12f * s, r.y + 24f * s, r.width - 16f * s, 36f * s), value, kpiValue);
            GUI.Label(new Rect(r.x + 12f * s, r.y + r.height - 36f * s, r.width - 16f * s, 32f * s), note, small);
        }

        void OnGUI()
        {
            if (!player || !player.showUI) { PointerOver = false; return; }
            EnsureStyles();
            float s = HudMetrics.Scale;
            float w = Mathf.Min(DesignWidth * s, Screen.width * 0.52f);
            float x = Screen.width - w - 12f * s, y = 12f * s, pad = 16f * s, iw = w - 2 * pad;
            float height = rect.height > 0 ? rect.height : 520f * s;
            rect = new Rect(x, y, w, height);
            Frame(rect, Panel, Line);
            float cy = y + pad;

            GUI.Label(new Rect(x + pad, cy - 2, iw - 70f * s, 32f * s), "HOUSE <color=#2bb3a3>DASHBOARD</color>", h1);
            if (GUI.Button(new Rect(x + w - pad - 64f * s, cy, 64f * s, 28f * s), fahrenheit ? "°C" : "°F", button))
            { fahrenheit = !fahrenheit; PlayerPrefs.SetInt("EPViewer.fahrenheit", fahrenheit ? 1 : 0); }
            cy += 36f * s;

            bool liveOn = player.LiveOn;
            string mode = player.ModeLabel;
            Color modeCol = mode.StartsWith("LIVE CDL") ? Teal : mode.StartsWith("LIVE") ? Amber : mode.StartsWith("SAVED") ? Muted : Red;
            var pill = new Rect(x + pad, cy, iw, 28f * s);
            Frame(pill, Panel2, modeCol);
            badge.normal.textColor = modeCol;
            GUI.Label(pill, mode, badge);
            cy += 34f * s;

            var zone = player.HudZone;
            float t = player.HudZoneTemp(zone);
            bool hasLoads = player.HudLoads(zone, out var heatKW, out var coolKW);
            float outdoor = liveOn ? live.outdoor : player.data != null ? player.data.Outdoor(player.CurrentHour) : float.NaN;
            string cmd = player.CdlCommand;
            string heatValue = !hasLoads ? "--" : $"{heatKW * 1000f:0} W";
            string heatNote = !hasLoads ? "no sensible-rate series for this zone"
                : liveOn ? "API sample of delivered heating rate"
                : "hourly mean delivered heating";
            string cmdValue = cmd == "ON" || cmd == "OFF" ? cmd : "—";
            string cmdNote = cmd == "ON" || cmd == "OFF"
                ? "Boolean only. ON asks for 21.5 °C"
                : "no CDL command in this view";
            Color cmdCol = cmd == "ON" ? Teal : cmd == "OFF" ? Muted : Line;

            float gap = 8f * s;
            float cardW = (iw - gap) * 0.5f;
            float cardH = 108f * s;
            var zoneCard = new Rect(x + pad, cy, cardW, cardH);
            Kpi(zoneCard, "ZONE TEMP · " + (zone ? zone.zoneName : "--"), Temp(t), "zone air · click for trend", Teal);
            if (GUI.Button(zoneCard, GUIContent.none, GUIStyle.none)) AnalyticsPopup.Toggle(AnalyticsPopup.Tab.Trend);
            Kpi(new Rect(x + pad + cardW + gap, cy, cardW, cardH), "OUTDOOR TEMP", Temp(outdoor), liveOn ? "live dry-bulb" : "saved hourly dry-bulb", Amber);
            cy += cardH + gap;
            Kpi(new Rect(x + pad, cy, cardW, cardH), "DELIVERED SENSIBLE HEAT", heatValue, heatNote, Red);
            Kpi(new Rect(x + pad + cardW + gap, cy, cardW, cardH), "CDL THERMOSTAT COMMAND", cmdValue, cmdNote, cmdCol);
            cy += cardH + 8f * s;
            {
                float abw = (iw - gap) * 0.5f;
                var oldBg = GUI.backgroundColor;
                GUI.backgroundColor = Teal2;
                if (GUI.Button(new Rect(x + pad, cy, abw, 32f * s), "Trend chart  (T)", button)) AnalyticsPopup.Toggle(AnalyticsPopup.Tab.Trend);
                GUI.backgroundColor = Panel2;
                if (GUI.Button(new Rect(x + pad + abw + gap, cy, abw, 32f * s), "Box plot  (B)", button)) AnalyticsPopup.Toggle(AnalyticsPopup.Tab.Distribution);
                GUI.backgroundColor = oldBg;
                cy += 40f * s;
            }
            string modelTime = liveOn ? live.timeLabel : player.data != null ? player.data.Label(player.CurrentHour) : "--";
            string cool = hasLoads && coolKW > ActiveAboveKW ? $"  ·  cooling {coolKW * 1000f:0} W" : "";
            GUI.Label(new Rect(x + pad, cy, iw, 22f * s), "MODEL TIME  " + modelTime + cool, mono);
            cy += 26f * s;

            // live controls (WebGL talks to flask_app.py; the Editor uses the UDP toggle in the left panel)
            if (live && LiveClient.IsWebBuild)
            {
                float bw = (iw - 16f * s) / 3f;
                var old = GUI.backgroundColor;
                GUI.backgroundColor = Teal2;
                if (GUI.Button(new Rect(x + pad, cy, bw, 32f * s), "Run E+", button)) live.RequestStart("energyplus");
                GUI.backgroundColor = Panel2;
                if (GUI.Button(new Rect(x + pad + bw + 8f * s, cy, bw, 32f * s), "Replay", button)) live.RequestStart("replay");
                GUI.backgroundColor = Red;
                if (GUI.Button(new Rect(x + pad + 2 * (bw + 8f * s), cy, bw, 32f * s), "Stop", button)) { live.RequestStop(); live.SetListening(false); }
                GUI.backgroundColor = old;
                cy += 40f * s;
            }

            // time-step dots
            Dots(out int count, out int active, out int pending, out string caption);
            if (count > 0)
            {
                int cols = count <= 30 ? count : count % 32 == 0 ? 32 : 30;
                int rows = Mathf.CeilToInt(count / (float)cols);
                float cell = iw / cols, size = 8f * s, row = 16f * s;
                for (int i = 0; i < count; i++)
                {
                    var c = new Vector2(x + pad + (i % cols + 0.5f) * cell, cy + (i / cols) * row + row * 0.5f);
                    if (i == active) { Dot(c, size + 6, Teal); Dot(c, size + 3, Panel); Dot(c, size, Teal); }
                    else if (i == pending) Dot(c, size, Amber);
                    else Dot(c, size, Line);
                }
                cy += rows * row + 6f * s;
            }
            GUI.Label(new Rect(x + pad, cy, iw, small.CalcHeight(new GUIContent(caption), iw) + 2f), caption, small);
            cy += small.CalcHeight(new GUIContent(caption), iw) + 4;
            string hint = liveOn ? "Dots: one per EnergyPlus zone timestep of the simulated day. Teal = newest timestep received, amber = next one requested."
                                 : "Dots: one per hour of the simulated day. Teal = the hour shown (a stored EnergyPlus result).";
            GUI.Label(new Rect(x + pad, cy, iw, small.CalcHeight(new GUIContent(hint), iw) + 2f), hint, small);
            cy += small.CalcHeight(new GUIContent(hint), iw) + pad;

            if (Event.current.type == EventType.Repaint) rect.height = cy - y;
            PointerOver = rect.Contains(Event.current.mousePosition);
        }
    }
}
