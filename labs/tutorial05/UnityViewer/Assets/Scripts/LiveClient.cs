using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using UnityEngine;

namespace EPViewer
{
    [System.Serializable]
    public class LiveMsg { public string time; public float outdoor; public string[] names; public float[] temps; public string[] surfNames; public float[] surfTemps; }

    /// <summary>Receives temperatures from live_stream.py (EnergyPlus Python API) over UDP on localhost.</summary>
    public class LiveClient : MonoBehaviour
    {
        public int port = 8765;
        public bool listen = false;
        public string timeLabel = "";
        public float outdoor;
        public int messages;
        public bool Active => listen && messages > 0;

        readonly Dictionary<string, float> zones = new Dictionary<string, float>();
        readonly Dictionary<string, float> surfaces = new Dictionary<string, float>();
        readonly ConcurrentQueue<string> inbox = new ConcurrentQueue<string>();
        UdpClient udp; Thread thread; volatile bool running;

        void Start() { if (listen) SetListening(true); }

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
            string last = null;
            while (inbox.TryDequeue(out var s)) { last = s; messages++; }
            if (last == null) return;
            var msg = JsonUtility.FromJson<LiveMsg>(last);
            if (msg == null) return;
            Fill(zones, msg.names, msg.temps);
            Fill(surfaces, msg.surfNames, msg.surfTemps);
            timeLabel = msg.time; outdoor = msg.outdoor;
        }

        static void Fill(Dictionary<string, float> d, string[] n, float[] t)
        {
            if (n == null || t == null) return;
            for (int i = 0; i < n.Length && i < t.Length; i++) d[n[i].ToUpperInvariant()] = t[i];
        }

        public float Zone(string name) => zones.TryGetValue(name.ToUpperInvariant(), out var t) ? t : float.NaN;
        public float Surface(string name) => surfaces.TryGetValue(name.ToUpperInvariant(), out var t) ? t : float.NaN;

        void Stop()
        {
            running = false;
            try { udp?.Close(); } catch { }
            udp = null;
        }

        void OnDisable() => Stop();
    }
}
