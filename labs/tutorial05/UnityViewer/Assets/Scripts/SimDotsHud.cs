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
        public const float DesignWidth = 360f;
        public static bool PointerOver;

        // design tokens from nf-boptest-sdk/examples/AGENTS.md
        static readonly Color Panel = Hex(0x101e34), Panel2 = Hex(0x152741), Line = Hex(0x24395a),
            Text = Hex(0xe2eaf4), Muted = Hex(0x93a7c1), Teal = Hex(0x2bb3a3), Teal2 = Hex(0x1d7f75),
            Amber = Hex(0xf2a93b), Red = Hex(0xe5484d), Lcd = Hex(0xa6d45e), LcdText = Hex(0x18260c), ModeBg = Hex(0x26391b);
        const float ActiveAboveKW = 0.001f;  // 1 W, like the thermostat's heatingActiveAbove

        Texture2D dot, white;
        GUIStyle h1, small, mono, lcdLabel, lcdTemp, lcdMono, modeStyle, button, badge;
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
            if (dot && h1 != null && Mathf.Abs(styleScale - s) < 0.01f) return;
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
            h1 = new GUIStyle(GUI.skin.label) { fontSize = F(18), fontStyle = FontStyle.Bold, richText = true, normal = { textColor = Text } };
            small = new GUIStyle(GUI.skin.label) { fontSize = F(13), wordWrap = true, normal = { textColor = Muted } };
            mono = new GUIStyle(small) { wordWrap = false };
            lcdLabel = new GUIStyle(GUI.skin.label) { fontSize = F(13), normal = { textColor = LcdText } };
            lcdTemp = new GUIStyle(GUI.skin.label) { fontSize = F(42), fontStyle = FontStyle.Bold, normal = { textColor = LcdText } };
            lcdMono = new GUIStyle(GUI.skin.label) { fontSize = F(14), normal = { textColor = LcdText } };
            modeStyle = new GUIStyle(GUI.skin.label) { fontSize = F(13), fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleCenter, normal = { textColor = Lcd } };
            badge = new GUIStyle(GUI.skin.label) { fontSize = F(12), alignment = TextAnchor.MiddleCenter };
            button = new GUIStyle(GUI.skin.button) { fontSize = F(14), fontStyle = FontStyle.Bold };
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
            caption = $"Hour {h + 1} of {d.Hours} · hourly EnergyPlus results (eplusout.sql)";
        }

        void OnGUI()
        {
            if (!player || !player.showUI) { PointerOver = false; return; }
            EnsureStyles();
            float s = HudMetrics.Scale;
            float w = Mathf.Min(DesignWidth * s, Screen.width * 0.48f);
            float x = Screen.width - w - 12f * s, y = 12f * s, pad = 16f * s, iw = w - 2 * pad;
            float height = rect.height > 0 ? rect.height : 360;
            rect = new Rect(x, y, w, height);
            Frame(rect, Panel, Line);
            float cy = y + pad;

            // header: title + unit toggle
            GUI.Label(new Rect(x + pad, cy - 2, iw - 70f * s, 28f * s), "HOUSE <color=#2bb3a3>THERMOSTAT</color>", h1);
            if (GUI.Button(new Rect(x + w - pad - 64f * s, cy, 64f * s, 26f * s), fahrenheit ? "°C" : "°F", button))
            { fahrenheit = !fahrenheit; PlayerPrefs.SetInt("EPViewer.fahrenheit", fahrenheit ? 1 : 0); }
            cy += 34f * s;

            // connection badge
            bool liveOn = player.LiveOn;
            string conn = liveOn ? "LIVE" : live && live.listen ? (string.IsNullOrEmpty(live.streamStatus) ? "WAITING" : live.streamStatus.ToUpperInvariant()) : player.data != null ? "REPLAY" : "NO DATA";
            Color connCol = liveOn ? Teal : conn.StartsWith("ERROR") ? Red : Muted;
            float rowH = 22f * s;
            GUI.Label(new Rect(x + pad, cy, 120f * s, rowH), "CONNECTION ·", mono);
            var br = new Rect(x + pad + 118f * s, cy, 150f * s, rowH);
            Frame(br, Panel, connCol); badge.normal.textColor = connCol; GUI.Label(br, conn, badge);
            cy += rowH + 4f * s;
            GUI.Label(new Rect(x + pad, cy, iw, rowH), "ENERGYPLUS · LESSON 01 HOUSE · MODEL OUTPUT", mono);
            cy += rowH + 6f * s;

            // LCD
            var zone = player.HudZone;
            float t = player.HudZoneTemp(zone);
            bool hasLoads = player.HudLoads(zone, out var heatKW, out var coolKW);
            string hvac = !hasLoads ? "HVAC · --" : heatKW > ActiveAboveKW ? $"HVAC · HEATING {heatKW:0.00} kW" : coolKW > ActiveAboveKW ? $"HVAC · COOLING {coolKW:0.00} kW" : "HVAC · IDLE";
            string modelTime = liveOn ? live.timeLabel : player.data != null ? player.data.Label(player.CurrentHour) : "--";
            float outdoor = liveOn ? live.outdoor : player.data != null ? player.data.Outdoor(player.CurrentHour) : float.NaN;
            float lcdH = 156f * s;
            var lcd = new Rect(x + pad, cy, iw, lcdH);
            Fill(lcd, Lcd);
            GUI.Label(new Rect(lcd.x + 12f * s, lcd.y + 8f * s, iw - 24f * s, 20f * s), ("ROOM AIR · " + (zone ? zone.zoneName : "--")).ToUpperInvariant(), lcdLabel);
            GUI.Label(new Rect(lcd.x + 10f * s, lcd.y + 28f * s, iw - 20f * s, 58f * s), Temp(t), lcdTemp);
            GUI.Label(new Rect(lcd.x + 12f * s, lcd.y + 92f * s, iw - 24f * s, 22f * s), "MODEL TIME · " + modelTime, lcdMono);
            var mr = new Rect(lcd.x + 12f * s, lcd.y + lcdH - 28f * s, Mathf.Min(iw - 24f * s, 12f * s + hvac.Length * 8.2f * s), 22f * s);
            Fill(mr, ModeBg); GUI.Label(mr, hvac, modeStyle);
            cy += lcdH + 8f * s;
            GUI.Label(new Rect(x + pad, cy, iw, rowH), "Outdoor " + Temp(outdoor) + (liveOn ? "  ·  live stream" : "  ·  click a surface to pick a zone"), mono);
            cy += rowH + 6f * s;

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
            GUI.Label(new Rect(x + pad, cy, iw, 32), caption, small);
            cy += small.CalcHeight(new GUIContent(caption), iw) + 4;
            string hint = liveOn ? "Dots: one per EnergyPlus zone timestep of the simulated day. Teal = newest timestep received, amber = next one requested."
                                 : "Dots: one per hour of the simulated day. Teal = the hour shown (a stored EnergyPlus result).";
            GUI.Label(new Rect(x + pad, cy, iw, 40), hint, small);
            cy += small.CalcHeight(new GUIContent(hint), iw) + pad;

            if (Event.current.type == EventType.Repaint) rect.height = cy - y;
            PointerOver = rect.Contains(Event.current.mousePosition);
        }
    }
}
