using System.Collections;
using UnityEngine;
using UnityEngine.InputSystem;

namespace EPViewer
{
    public enum ColorMode { ZoneAir, Surfaces }

    /// <summary>Plays the hourly EnergyPlus results over the year, colours zones or surfaces, and draws the IMGUI panel.</summary>
    public class ResultsPlayer : MonoBehaviour
    {
        public BuildingLoader building;
        public LiveClient live;
        public float hour = 0;               // fractional hour index into the year
        public bool playing = false;
        public float hoursPerSecond = 6f;
        public ColorMode mode = ColorMode.ZoneAir;
        public ResultsData data;
        public SurfaceView selected;
        public bool showUI = true;
        public static bool PointerOverUI;
        /// <summary>Pointer over this panel or the thermostat-style SimDotsHud card.</summary>
        public static bool PointerOverAnyUI => PointerOverUI || SimDotsHud.PointerOver || AnalyticsPopup.PointerOver;
        /// <summary>Result index of the zone the HUD shows when nothing is selected: the zone with the most annual ideal-loads energy.</summary>
        public int hudZoneIndex = -1;

        static readonly float[] Speeds = { 1, 6, 24, 168, 720 };
        Texture2D legend, spark;
        int lastHour = -1, sparkHour = -1;
        SurfaceView sparkFor;
        float sparkLo, sparkHi;
        Rect panel = new Rect(12, 12, 440, 0);
        Rect bar = new Rect(12, 12, 400, 48);
        GUIStyle titleStyle, bodyStyle, buttonStyle, hintStyle;
        float styleScale = -1f;

        void Start()
        {
#if UNITY_WEBGL && !UNITY_EDITOR
            StartCoroutine(InitWeb());
#else
            Init();
#endif
        }

        /// <summary>WebGL: wait for the geometry download, then fetch the results over HTTP.</summary>
        IEnumerator InitWeb()
        {
            if (!building) building = GetComponent<BuildingLoader>();
            if (!live) live = GetComponent<LiveClient>();
            float t0 = Time.realtimeSinceStartup;
            while (!building.Loaded && Time.realtimeSinceStartup - t0 < 60f) yield return null;
            ResultsData d = null;
            yield return ResultsData.LoadAsync(r => d = r);
            Finish(d);
        }

        public void Init()
        {
            if (!building) building = GetComponent<BuildingLoader>();
            if (!live) live = GetComponent<LiveClient>();
            Finish(ResultsData.Load(Application.streamingAssetsPath));
        }

        void Finish(ResultsData loaded)
        {
            data = loaded;
            if (data == null) Debug.LogWarning("[EPViewer] no results_meta.json in StreamingAssets (run export_results.py)");
            else
            {
                foreach (var z in building.zones) z.resultIndex = data.zoneIndex.TryGetValue(z.zoneName.ToUpperInvariant(), out var i) ? i : -1;
                foreach (var s in building.surfaces) s.resultIndex = data.surfIndex.TryGetValue(s.surfaceName.ToUpperInvariant(), out var j) ? j : -1;
                hudZoneIndex = data.MostConditionedZone();
                Debug.Log($"[EPViewer] loaded {data.meta.zones.Length} zones, {data.meta.surfaces?.Length ?? 0} surfaces x {data.Hours} hours");
            }
            legend = TempColors.Legend();
            Apply(true);
        }

        public void SetHour(int h) { hour = h; Apply(true); }

        // ---- values for SimDotsHud (all straight from EnergyPlus results or the live stream; NaN when unknown)
        public bool LiveOn => live && live.Active;

        /// <summary>Saved annual results versus a live Lesson 04 co-simulation, or a plain EnergyPlus stream.</summary>
        public string ModeLabel
        {
            get
            {
                if (LiveOn && live.last != null && live.last.source == "cdl-cosim")
                    return "LIVE CDL + ENERGYPLUS CO-SIM";
                if (LiveOn) return "LIVE ENERGYPLUS";
                if (live && live.listen && live.messages == 0) return "WAITING FOR LIVE UDP";
                if (data != null) return "SAVED ANNUAL REPLAY";
                return "NO DATA";
            }
        }

        /// <summary>"ON", "OFF", heat/cool summary, or empty when this view has no CDL command.</summary>
        public string CdlCommand
        {
            get
            {
                if (!LiveOn || live.last == null) return "";
                var h = live.last.cdlHeating;
                var c = live.last.cdlCooling;
                var heat = h == "ON" || h == "OFF" ? h : "";
                var cool = c == "ON" || c == "OFF" ? c : "";
                if (heat == "" && cool == "") return "";
                if (cool == "") return heat;
                if (heat == "") return cool;
                return $"H:{heat} C:{cool}";
            }
        }
        public int CurrentHour => H;
        public ZoneView HudZone
        {
            get
            {
                if (selected) return selected.zone;
                if (!building) return null;
                foreach (var z in building.zones) if (hudZoneIndex >= 0 && z.resultIndex == hudZoneIndex) return z;
                return building.zones.Count > 0 ? building.zones[0] : null;
            }
        }
        public float HudZoneTemp(ZoneView z) => z ? ZoneT(z, H) : float.NaN;
        public bool HudLoads(ZoneView z, out float heatKW, out float coolKW)
        {
            heatKW = coolKW = float.NaN;
            if (!z) return false;
            if (LiveOn) return live.Loads(z.zoneName, out heatKW, out coolKW);
            if (data == null || data.heat == null || data.cool == null || z.resultIndex < 0) return false;
            heatKW = data.Get(data.heat, z.resultIndex, H); coolKW = data.Get(data.cool, z.resultIndex, H);
            return !float.IsNaN(heatKW) && !float.IsNaN(coolKW);
        }
        public void SetMode(ColorMode m) { mode = m; Apply(true); }

        float ZoneT(ZoneView z, int h) => live && live.Active ? live.Zone(z.zoneName) : data != null ? data.Get(data.zoneTemps, z.resultIndex, h) : float.NaN;
        float SurfT(SurfaceView s, int h) => live && live.Active ? live.Surface(s.surfaceName) : data != null ? data.Get(data.surfTemps, s.resultIndex, h) : float.NaN;
        int H => data != null ? Mathf.Clamp(Mathf.FloorToInt(hour), 0, data.Hours - 1) : 0;

        public void Apply(bool force = false)
        {
            bool liveOn = live && live.Active;
            int h = H;
            if (!liveOn && h == lastHour && !force) return;
            lastHour = h;
            if (!building) return;
            foreach (var z in building.zones)
            {
                float zt = ZoneT(z, h);
                if (mode == ColorMode.ZoneAir) z.SetZoneTemp(zt, selected && selected.zone == z);
                else
                {
                    z.lastTemp = zt;
                    foreach (var s in z.surfaces)
                    {
                        var t = SurfT(s, h); s.lastTemp = t;
                        var c = TempColors.For(t);
                        s.SetColor(s == selected ? Color.Lerp(c, Color.white, 0.4f) : c);
                    }
                }
            }
        }

        void Update()
        {
            var kb = Keyboard.current; var mouse = Mouse.current;
            if (kb != null)
            {
                if (kb.spaceKey.wasPressedThisFrame) playing = !playing;
                if (kb.hKey.wasPressedThisFrame) building.SetRoofsVisible(!building.showRoofs);
                if (kb.uKey.wasPressedThisFrame) building.SetUpperZonesVisible(!building.showUpperZones);
                if (kb.cKey.wasPressedThisFrame) SetMode(mode == ColorMode.ZoneAir ? ColorMode.Surfaces : ColorMode.ZoneAir);
                if (kb.tabKey.wasPressedThisFrame) showUI = !showUI;
                if (kb.rightArrowKey.wasPressedThisFrame) hour += kb.shiftKey.isPressed ? 24 : 1;
                if (kb.leftArrowKey.wasPressedThisFrame) hour -= kb.shiftKey.isPressed ? 24 : 1;
            }
            if (data != null)
            {
                if (playing) hour += hoursPerSecond * Time.deltaTime;
                if (hour >= data.Hours) hour -= data.Hours;
                if (hour < 0) hour += data.Hours;
            }
            Apply(live && live.Active);

            if (mouse != null && mouse.leftButton.wasReleasedThisFrame && !PointerOverAnyUI && !CameraRig.DraggedThisClick)
            {
                var cam = Camera.main;
                selected = null;
                if (cam && Physics.Raycast(cam.ScreenPointToRay(mouse.position.ReadValue()), out var hit, 5000f))
                    selected = hit.collider.GetComponent<SurfaceView>();
                Apply(true);
            }
        }

        string Info(int h)
        {
            if (!selected) return "Click a surface for details.";
            var z = selected.zone;
            string s = $"{z.zoneName} zone air {ZoneT(z, h):0.0} C\n{selected.surfaceName} ({selected.surfaceType}) inside face {SurfT(selected, h):0.0} C";
            if (LiveOn)
            {
                if (live.Loads(z.zoneName, out var hk, out var ck))
                    s += $"\ndelivered sensible heat {hk * 1000f:0} W, cool {ck * 1000f:0} W";
                s += string.IsNullOrEmpty(CdlCommand) ? "\nCDL command not in this stream" : $"\nCDL command {CdlCommand}";
            }
            else if (data != null && z.resultIndex >= 0)
                s += $"\ndelivered sensible heat {data.Get(data.heat, z.resultIndex, h) * 1000f:0} W, cool {data.Get(data.cool, z.resultIndex, h) * 1000f:0} W (hourly replay, no CDL command)";
            return s;
        }

        void BuildSpark(int h)
        {
            if (selected == sparkFor && h == sparkHour) return;
            sparkFor = selected; sparkHour = h;
            const int W = 336, Ht = 60, N = 168;
            spark ??= new Texture2D(W, Ht) { wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Point };
            var px = new Color[W * Ht];
            for (int i = 0; i < px.Length; i++) px[i] = new Color(0, 0, 0, 0.35f);
            var vals = new float[N];
            float lo = 18, hi = 26;
            for (int i = 0; i < N; i++)
            {
                int hh = h - N + 1 + i;
                // Do not repeat Jan 1 across the unavailable history before the
                // simulation starts; those hours have no result data.
                vals[i] = hh < 0 ? float.NaN : mode == ColorMode.Surfaces ? data.Get(data.surfTemps, selected.resultIndex, hh) : data.Get(data.zoneTemps, selected.zone.resultIndex, hh);
                if (!float.IsNaN(vals[i])) { lo = Mathf.Min(lo, vals[i]); hi = Mathf.Max(hi, vals[i]); }
            }
            int Y(float t) => Mathf.Clamp(Mathf.RoundToInt((t - lo) / (hi - lo) * (Ht - 1)), 0, Ht - 1);
            for (int x = 0; x < W; x++) { px[Y(20) * W + x] = new Color(0.3f, 0.9f, 0.3f, 0.6f); px[Y(24) * W + x] = new Color(0.3f, 0.9f, 0.3f, 0.6f); }
            int prev = -1;
            for (int x = 0; x < W; x++)
            {
                float t = vals[Mathf.Min(N - 1, x * N / W)];
                if (float.IsNaN(t)) continue;
                int y = Y(t); var c = TempColors.For(t);
                int a = prev < 0 ? y : Mathf.Min(prev, y), b = prev < 0 ? y : Mathf.Max(prev, y);
                for (int yy = a; yy <= b; yy++) px[yy * W + x] = c;
                prev = y;
            }
            spark.SetPixels(px); spark.Apply();
            sparkLo = lo; sparkHi = hi;
        }

        void EnsureGui()
        {
            float s = HudMetrics.Scale;
            if (titleStyle != null && Mathf.Abs(styleScale - s) < 0.01f) return;
            styleScale = s;
            int F(float px) => Mathf.Max(12, Mathf.RoundToInt(px * s));
            titleStyle = new GUIStyle(GUI.skin.label) { richText = true, fontSize = F(18), fontStyle = FontStyle.Bold, wordWrap = true };
            bodyStyle = new GUIStyle(GUI.skin.label) { fontSize = F(15), wordWrap = true };
            buttonStyle = new GUIStyle(GUI.skin.button) { fontSize = F(15), fontStyle = FontStyle.Bold, fixedHeight = F(34) };
            hintStyle = new GUIStyle(bodyStyle) { fontSize = F(13) };
            HudFonts.With(titleStyle); HudFonts.With(bodyStyle); HudFonts.With(buttonStyle); HudFonts.With(hintStyle);
            panel.width = Mathf.Min(HudMetrics.SideWidth * s, Screen.width * 0.46f);
        }

        void OnGUI()
        {
            if (!showUI) { PointerOverUI = false; return; }
            EnsureGui();
            int h = H;
            bool liveOn = live && live.Active;
            float barH = DrawControlBar();
            GUILayout.BeginArea(new Rect(panel.x, panel.y, panel.width, Screen.height - barH - 28f));
            GUILayout.BeginVertical("box");
            GUILayout.Label("<b>EnergyPlus results viewer</b>", titleStyle);
            GUILayout.Label(ModeLabel, titleStyle);
            if (liveOn) GUILayout.Label($"LIVE  {live.timeLabel}   outdoor {live.outdoor:0.0} C   messages {live.messages}", bodyStyle);
            else if (data != null)
            {
                float oat = data.Outdoor(h);
                GUILayout.Label($"{data.Label(h)}     outdoor {(float.IsNaN(oat) ? "n/a" : oat.ToString("0.0") + " C")}", bodyStyle);
                float nh = GUILayout.HorizontalSlider(hour, 0, data.Hours - 1);
                if (Mathf.Abs(nh - hour) > 0.01f) { hour = nh; Apply(true); }
                GUILayout.Space(6);
                GUILayout.BeginHorizontal();
                if (GUILayout.Button("Cold", buttonStyle, GUILayout.Width(HudMetrics.Px(72)))) SetHour(data.ColdJanuaryHour());
                if (GUILayout.Button("Hot", buttonStyle, GUILayout.Width(HudMetrics.Px(64)))) SetHour(data.HotJulyAfternoon());
                GUILayout.EndHorizontal();
            }
            else GUILayout.Label("No results loaded. Run labs/tutorial05/run_all.py", bodyStyle);

            GUILayout.BeginHorizontal();
            if (GUILayout.Toggle(mode == ColorMode.ZoneAir, "Zone air", buttonStyle)) { if (mode != ColorMode.ZoneAir) SetMode(ColorMode.ZoneAir); }
            if (GUILayout.Toggle(mode == ColorMode.Surfaces, "Inside face temp (C)", buttonStyle)) { if (mode != ColorMode.Surfaces) SetMode(ColorMode.Surfaces); }
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            bool roofs = GUILayout.Toggle(building.showRoofs, "Roofs/ceilings (H)", buttonStyle);
            if (roofs != building.showRoofs) building.SetRoofsVisible(roofs);
            bool upper = GUILayout.Toggle(building.showUpperZones, "Upper zones/attic (U)", buttonStyle);
            if (upper != building.showUpperZones) building.SetUpperZonesVisible(upper);
            if (live)
            {
                bool l = GUILayout.Toggle(live.listen, LiveClient.IsWebBuild ? "Live (Flask /api/live)" : "Live UDP " + live.port, buttonStyle);
                if (l != live.listen) { live.SetListening(l); Apply(true); }
            }
            GUILayout.EndHorizontal();

            var rigNote = FindAnyObjectByType<CameraRig>();
            if (rigNote && rigNote.droneMode)
                GUILayout.Label(rigNote.DroneDown
                    ? "Drone is down. K crashed it. R, or Recover on the bar, picks it up. Space still plays the year."
                    : "Flying. K tumbles the drone down (props spin down, crash sound). R recovers. Space still plays the year.",
                    bodyStyle);

            GUILayout.Space(4);
            var r = GUILayoutUtility.GetRect(HudMetrics.Px(480), HudMetrics.Px(22), GUILayout.ExpandWidth(true));
            if (legend) GUI.DrawTexture(r, legend);
            GUILayout.BeginHorizontal();
            GUILayout.Label($"{TempColors.Min:0} C", bodyStyle); GUILayout.FlexibleSpace(); GUILayout.Label("0", bodyStyle); GUILayout.FlexibleSpace();
            GUILayout.Label("20-24 green", bodyStyle); GUILayout.FlexibleSpace(); GUILayout.Label($"{TempColors.Max:0} C", bodyStyle);
            GUILayout.EndHorizontal();

            GUILayout.Label(Info(h), bodyStyle);
            if (selected && data != null && !liveOn)
            {
                BuildSpark(h);
                GUILayout.Label($"past 7 days, {(mode == ColorMode.Surfaces ? "surface" : "zone air")} ({sparkLo:0} to {sparkHi:0} C, lines at 20 and 24 C)", bodyStyle);
                var sr = GUILayoutUtility.GetRect(HudMetrics.Px(420), HudMetrics.Px(84), GUILayout.ExpandWidth(true));
                if (spark) GUI.DrawTexture(sr, spark);
            }
            GUILayout.Label("Mouse: left-drag orbit, right-drag pan, wheel zoom, click to select.  F: walk.  G: drone.  K crash, R recover.  Space plays the year.  T: zone trend, B: box plot.  The bottom bar has the same controls.",
                hintStyle);
            GUILayout.EndVertical();
            if (Event.current.type == EventType.Repaint) panel.height = GUILayoutUtility.GetLastRect().height;
            GUILayout.EndArea();
            PointerOverUI = new Rect(panel.x, panel.y, panel.width, panel.height + 4).Contains(Event.current.mousePosition)
                || bar.Contains(Event.current.mousePosition);
        }

        /// <summary>Bottom control bar. Returns its height so the side panel stays above it.</summary>
        float DrawControlBar()
        {
            EnsureGui();
            float s = HudMetrics.Scale;
            float h = 52f * s;
            float y = Screen.height - h - 10f;
            bar = new Rect(12f, y, Mathf.Min(Screen.width - 24f, 1100f * s), h);
            GUI.Box(bar, GUIContent.none);
            float x = bar.x + 8f, cy = bar.y + 8f, bh = h - 16f;
            float bw = 86f * s;
            if (data != null && GUI.Button(new Rect(x, cy, bw, bh), playing ? "Pause" : "Play", buttonStyle))
                playing = !playing;
            x += bw + 6f;
            GUI.Label(new Rect(x, cy, 70f * s, bh), "Space", hintStyle);
            x += 52f * s;
            foreach (var speed in Speeds)
            {
                float w = 64f * s;
                string label = speed >= 168 ? (speed / 24) + "d/s" : speed + "h/s";
                bool on = Mathf.Approximately(hoursPerSecond, speed);
                if (GUI.Toggle(new Rect(x, cy, w, bh), on, label, buttonStyle) && !on) hoursPerSecond = speed;
                x += w + 4f;
            }
            x += 8f;
            var rig = FindAnyObjectByType<CameraRig>();
            if (rig)
            {
                float dw = 120f * s;
                if (GUI.Button(new Rect(x, cy, dw, bh), rig.droneMode ? "Drone ON" : "Drone G", buttonStyle))
                    rig.SetDrone(!rig.droneMode);
                x += dw + 6f;
                if (rig.droneMode)
                {
                    if (GUI.Button(new Rect(x, cy, 100f * s, bh), "Crash K", buttonStyle)) rig.CrashDrone();
                    x += 106f * s;
                    if (GUI.Button(new Rect(x, cy, 110f * s, bh), "Recover R", buttonStyle)) rig.RecoverDrone();
                }
            }
            return h + 10f;
        }
    }
}
