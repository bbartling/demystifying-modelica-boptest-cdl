using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Networking;
#if !(UNITY_WEBGL && !UNITY_EDITOR)
using System.Collections.Concurrent;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
#endif

namespace EPViewer
{
    /// <summary>One EnergyPlus timestep from live_stream.py (or one hour replayed by flask_app.py).</summary>
    [Serializable]
    public class LiveMsg
    {
        public string time; public float outdoor; public string[] names; public float[] temps; public string[] surfNames; public float[] surfTemps;
        // model time of the end of the timestep (hour 0-24, minute 0-59) and the zone timesteps per hour
        public int month, day, hour, minute, stepsPerHour;
        // zones that report HVAC loads, with their sensible heating and cooling rates in W
        public string[] hvacNames; public float[] heatW, coolW;
        public string source;
        // "ON" / "OFF" from Lesson 2 co-simulation. Empty when the stream has no CDL command.
        public string cdlHeating;
        // Optional cooling call from Lesson 2; older packets omit it and Unity leaves this empty.
        public string cdlCooling;
    }

    /// <summary>GET /api/live from flask_app.py: the newest message, its sequence number and the stream status.</summary>
    [Serializable]
    public class LivePoll { public string status; public string source; public int seq; public LiveMsg msg; }

    /// <summary>Live temperatures while EnergyPlus runs.
    /// Editor and desktop players: UDP datagrams from live_stream.py on localhost.
    /// WebGL players (no sockets in the browser): poll flask_app.py's /api/live on the page's own origin.</summary>
    public class LiveClient : MonoBehaviour
    {
        public int port = 8765;
        [Tooltip("Flask server used when the page origin is unknown (Editor).")]
        public string editorBaseUrl = "http://127.0.0.1:5005/";
        public float pollSeconds = 0.25f;
        public bool listen = false;
        public string timeLabel = "";
        public float outdoor;
        public int messages;
        public LiveMsg last;
        /// <summary>Flask stream status: idle, running, finished or failed ("" over UDP, where it is unknown).</summary>
        public string streamStatus = "";
        public string streamSource = "";
        /// <summary>True only while the Flask stream reports "running", i.e. the next timestep has been asked of EnergyPlus but not received.</summary>
        public bool Pending { get; private set; }
        public bool Active => listen && messages > 0;

        public static bool IsWebBuild
        {
            get
            {
#if UNITY_WEBGL && !UNITY_EDITOR
                return true;
#else
                return false;
#endif
            }
        }

        readonly Dictionary<string, float> zones = new Dictionary<string, float>();
        readonly Dictionary<string, float> surfaces = new Dictionary<string, float>();
        readonly Dictionary<string, float> heatW = new Dictionary<string, float>();
        readonly Dictionary<string, float> coolW = new Dictionary<string, float>();

        void Start() { if (listen) SetListening(true); }

        void ApplyMsg(LiveMsg msg)
        {
            if (msg == null) return;
            Fill(zones, msg.names, msg.temps);
            Fill(surfaces, msg.surfNames, msg.surfTemps);
            heatW.Clear(); coolW.Clear();
            Fill(heatW, msg.hvacNames, msg.heatW);
            Fill(coolW, msg.hvacNames, msg.coolW);
            timeLabel = msg.time; outdoor = msg.outdoor; last = msg;
        }

        static void Fill(Dictionary<string, float> d, string[] n, float[] t)
        {
            if (n == null || t == null) return;
            for (int i = 0; i < n.Length && i < t.Length; i++) d[n[i].ToUpperInvariant()] = t[i];
        }

        public float Zone(string name) => zones.TryGetValue(name.ToUpperInvariant(), out var t) ? t : float.NaN;
        public float Surface(string name) => surfaces.TryGetValue(name.ToUpperInvariant(), out var t) ? t : float.NaN;

        /// <summary>Streamed sensible heating / cooling of a zone in kW; false when the stream does not report that zone.</summary>
        public bool Loads(string zone, out float heatKW, out float coolKW)
        {
            heatKW = coolKW = float.NaN;
            var key = zone.ToUpperInvariant();
            if (!heatW.TryGetValue(key, out var h) || !coolW.TryGetValue(key, out var c)) return false;
            heatKW = h * 0.001f; coolKW = c * 0.001f;
            return true;
        }

        /// <summary>Base URL of the Flask server: the folder index.html was served from, or editorBaseUrl.</summary>
        public string BaseUrl
        {
            get
            {
                var abs = Application.absoluteURL;
                if (string.IsNullOrEmpty(abs) || !abs.StartsWith("http")) return editorBaseUrl;
                return new Uri(new Uri(abs), "./").AbsoluteUri;
            }
        }
        string Url(string path) => BaseUrl.TrimEnd('/') + "/" + path;

        /// <summary>Ask flask_app.py to start a stream: "energyplus" (Python API run) or "replay" (hourly results).</summary>
        public void RequestStart(string mode)
        {
            if (!listen) SetListening(true);
            StartCoroutine(Post("api/live/start?mode=" + UnityWebRequest.EscapeURL(mode)));
        }
        public void RequestStop() => StartCoroutine(Post("api/live/stop"));

        IEnumerator Post(string path)
        {
            using (var req = UnityWebRequest.PostWwwForm(Url(path), ""))
            {
                yield return req.SendWebRequest();
                if (req.result != UnityWebRequest.Result.Success) { streamStatus = "error: " + req.error; Debug.LogWarning("[EPViewer] live: " + path + " failed: " + req.error); }
            }
        }

#if UNITY_WEBGL && !UNITY_EDITOR
        Coroutine poller; int lastSeq;

        public void SetListening(bool on)
        {
            listen = on;
            if (on && poller == null) { messages = 0; lastSeq = 0; poller = StartCoroutine(Poll()); }
            else if (!on) { if (poller != null) StopCoroutine(poller); poller = null; Pending = false; }
        }

        IEnumerator Poll()
        {
            var wait = new WaitForSeconds(pollSeconds);
            while (listen)
            {
                using (var req = UnityWebRequest.Get(Url("api/live")))
                {
                    yield return req.SendWebRequest();
                    if (req.result == UnityWebRequest.Result.Success)
                    {
                        var p = JsonUtility.FromJson<LivePoll>(req.downloadHandler.text);
                        if (p != null)
                        {
                            streamStatus = p.status ?? ""; streamSource = p.source ?? "";
                            if (p.seq < lastSeq) lastSeq = 0;  // a new run started
                            if (p.seq > lastSeq && p.msg != null && p.msg.names != null && p.msg.names.Length > 0)
                            {
                                lastSeq = p.seq; messages = p.seq;
                                ApplyMsg(p.msg);
                            }
                            Pending = p.status == "running";
                        }
                    }
                    else { streamStatus = "error: " + req.error; Pending = false; }
                }
                yield return wait;
            }
        }

        void OnDisable() { poller = null; Pending = false; }
#else
        readonly ConcurrentQueue<string> inbox = new ConcurrentQueue<string>();
        UdpClient udp; Thread thread; volatile bool running;

        public void SetListening(bool on)
        {
            listen = on;
            if (on && !running)
            {
                messages = 0;
                try
                {
                    udp = new UdpClient(new IPEndPoint(IPAddress.Loopback, port));
                    running = true;
                    thread = new Thread(Loop) { IsBackground = true };
                    thread.Start();
                    Debug.Log("[EPViewer] live: listening on udp://127.0.0.1:" + port);
                }
                catch (SocketException e) { Debug.LogError("[EPViewer] live: cannot bind port " + port + ": " + e.Message); listen = false; }
            }
            else if (!on) Stop();
        }

        void Loop()
        {
            var ep = new IPEndPoint(IPAddress.Any, 0);
            while (running)
            {
                try { var b = udp.Receive(ref ep); inbox.Enqueue(Encoding.UTF8.GetString(b)); }
                catch { if (!running) break; }
            }
        }

        void Update()
        {
            string lastText = null;
            while (inbox.TryDequeue(out var s)) { lastText = s; messages++; }
            if (lastText == null) return;
            ApplyMsg(JsonUtility.FromJson<LiveMsg>(lastText));
        }

        void Stop()
        {
            running = false;
            try { udp?.Close(); } catch { }
            udp = null;
        }

        void OnDisable() => Stop();
#endif
    }
}
