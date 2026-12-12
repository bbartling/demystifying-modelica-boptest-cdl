using UnityEngine;

namespace EPViewer
{
    /// <summary>A procedural quadcopter: fuselage, canopy, battery, camera gimbal, diagonal arms,
    /// motor bells, shrouds, three-blade props, rotor-blur discs, nav LEDs and skids.
    /// The motor hum, crash power-down and soft bonk are the same procedural clips as before.
    /// The body has no collider, so surface clicks still hit the house.</summary>
    public class ProceduralDrone : MonoBehaviour
    {
        public enum Phase { Flying, Crashing, Crashed, Recovering }

        public Transform[] props;
        public Transform[] blades;
        public Transform visual;
        public float propRpm = 2200f, bobAmp = 0.045f, bobHz = 1.6f, maxTilt = 18f;
        public Phase phase = Phase.Flying;
        public bool IsDown => phase == Phase.Crashing || phase == Phase.Crashed;

        Vector3 tilt;
        Vector3 _home;
        float _homeYaw;
        float _spin;
        float _throttle;
        bool _impactPlayed;
        bool _audioOk;
        float _bonkCooldown;
        AudioSource _motor, _bonk, _crash;
        Material[] _blurMats;
        Material _headlamp;
        float _propLoad = 0.35f;

        public static ProceduralDrone Build(Vector3 position)
        {
            var root = new GameObject("Drone");
            root.transform.position = position;
            var visual = new GameObject("Visual").transform;
            visual.SetParent(root.transform, false);
            visual.localScale = Vector3.one * 1.35f;

            var shell = BuildingLoader.MakeLit(new Color(0.16f, 0.17f, 0.19f));
            var canopy = BuildingLoader.MakeLit(new Color(0.22f, 0.45f, 0.62f));
            canopy.SetFloat("_Smoothness", 0.72f);
            var carbon = BuildingLoader.MakeLit(new Color(0.08f, 0.08f, 0.09f));
            carbon.SetFloat("_Smoothness", 0.45f);
            var bell = BuildingLoader.MakeLit(new Color(0.12f, 0.12f, 0.13f));
            bell.SetFloat("_Smoothness", 0.7f);
            var bladeMat = BuildingLoader.MakeLit(new Color(0.82f, 0.84f, 0.86f));
            var lens = BuildingLoader.MakeLit(new Color(0.05f, 0.08f, 0.12f));
            lens.SetFloat("_Smoothness", 0.9f);
            var skid = BuildingLoader.MakeLit(new Color(0.25f, 0.25f, 0.27f));
            var battery = BuildingLoader.MakeLit(new Color(0.10f, 0.11f, 0.12f));

            // Sculpted body: lower shell, top canopy, underside battery, nose camera.
            Part(PrimitiveType.Cube, visual, new Vector3(0f, 0.01f, 0.02f), new Vector3(0.28f, 0.09f, 0.42f), Quaternion.identity, shell);
            Part(PrimitiveType.Sphere, visual, new Vector3(0f, 0.07f, -0.02f), new Vector3(0.26f, 0.12f, 0.34f), Quaternion.identity, canopy);
            Part(PrimitiveType.Cube, visual, new Vector3(0f, -0.055f, 0.0f), new Vector3(0.20f, 0.045f, 0.28f), Quaternion.identity, battery);
            Part(PrimitiveType.Cube, visual, new Vector3(0f, -0.02f, 0.22f), new Vector3(0.08f, 0.05f, 0.07f), Quaternion.Euler(18f, 0f, 0f), shell);
            Part(PrimitiveType.Sphere, visual, new Vector3(0f, -0.03f, 0.27f), Vector3.one * 0.055f, Quaternion.identity, lens);
            Part(PrimitiveType.Sphere, visual, new Vector3(0f, -0.03f, 0.295f), Vector3.one * 0.028f, Quaternion.identity, Glow(new Color(0.5f, 0.85f, 1f), 1.2f));

            // Landing skids.
            for (int s = -1; s <= 1; s += 2)
            {
                float x = 0.11f * s;
                Part(PrimitiveType.Cube, visual, new Vector3(x, -0.10f, 0.02f), new Vector3(0.018f, 0.016f, 0.46f), Quaternion.identity, skid);
                Part(PrimitiveType.Cube, visual, new Vector3(x, -0.07f, 0.12f), new Vector3(0.016f, 0.06f, 0.016f), Quaternion.identity, skid);
                Part(PrimitiveType.Cube, visual, new Vector3(x, -0.07f, -0.10f), new Vector3(0.016f, 0.06f, 0.016f), Quaternion.identity, skid);
            }

            var props = new Transform[4];
            var blades = new Transform[12];
            var blurs = new Material[4];
            float reach = 0.46f;
            Vector3[] tips =
            {
                new Vector3(reach, 0.04f, reach), new Vector3(-reach, 0.04f, reach),
                new Vector3(reach, 0.04f, -reach), new Vector3(-reach, 0.04f, -reach)
            };
            for (int i = 0; i < 4; i++)
            {
                var tip = tips[i];
                var flat = new Vector3(tip.x, 0f, tip.z);
                var aim = Quaternion.LookRotation(flat.normalized, Vector3.up) * Quaternion.Euler(-8f, 0f, 0f);
                Part(PrimitiveType.Cube, visual, flat * 0.52f + Vector3.up * 0.03f, new Vector3(0.035f, 0.018f, reach * 1.15f), aim, carbon);
                Part(PrimitiveType.Cylinder, visual, tip, new Vector3(0.09f, 0.028f, 0.09f), Quaternion.identity, bell);
                Ring(visual, tip + Vector3.up * 0.045f, 0.16f, carbon);

                var pivot = new GameObject("Prop" + i).transform;
                pivot.SetParent(visual, false);
                pivot.localPosition = tip + Vector3.up * 0.055f;
                for (int b = 0; b < 3; b++)
                {
                    var yaw = Quaternion.Euler(0f, b * 120f, 0f);
                    var blade = Part(PrimitiveType.Cube, pivot, yaw * new Vector3(0f, 0f, 0.09f),
                        new Vector3(0.028f, 0.006f, 0.16f), Quaternion.Euler(8f, b * 120f, 0f), bladeMat);
                    blade.name = "Blade";
                    blades[i * 3 + b] = blade.transform;
                }
                var blurMat = BuildingLoader.MakeLit(new Color(0.85f, 0.9f, 0.95f, 0.18f), true);
                var blur = Part(PrimitiveType.Cylinder, pivot, Vector3.zero, new Vector3(0.30f, 0.004f, 0.30f), Quaternion.identity, blurMat);
                blur.name = "Blur";
                blurs[i] = blurMat;
                props[i] = pivot;
            }

            // Port red, starboard green, rear amber strobe, nose headlamp.
            var port = Glow(new Color(1f, 0.15f, 0.12f), 2.2f);
            var starboard = Glow(new Color(0.15f, 1f, 0.35f), 2.2f);
            var strobe = Glow(new Color(1f, 0.55f, 0.1f), 2.4f);
            var head = Glow(new Color(0.85f, 0.95f, 1f), 3.5f);
            Part(PrimitiveType.Sphere, visual, new Vector3(-0.12f, 0.02f, -0.08f), Vector3.one * 0.035f, Quaternion.identity, port);
            Part(PrimitiveType.Sphere, visual, new Vector3(0.12f, 0.02f, -0.08f), Vector3.one * 0.035f, Quaternion.identity, starboard);
            Part(PrimitiveType.Sphere, visual, new Vector3(0f, 0.08f, -0.16f), Vector3.one * 0.03f, Quaternion.identity, strobe);
            Part(PrimitiveType.Sphere, visual, new Vector3(0f, 0.02f, 0.20f), Vector3.one * 0.04f, Quaternion.identity, head);

            var d = root.AddComponent<ProceduralDrone>();
            d.props = props;
            d.blades = blades;
            d.visual = visual;
            d._blurMats = blurs;
            d._headlamp = head;
            d.EnsureAudio();
            return d;
        }

        static Material Glow(Color c, float intensity)
        {
            var m = BuildingLoader.MakeLit(c);
            m.EnableKeyword("_EMISSION");
            m.SetColor("_EmissionColor", c * intensity);
            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", c);
            return m;
        }

        static void Ring(Transform parent, Vector3 center, float radius, Material mat)
        {
            const int n = 10;
            float len = (2f * Mathf.PI * radius / n) * 1.08f;
            for (int i = 0; i < n; i++)
            {
                float a = i * Mathf.PI * 2f / n;
                var radial = new Vector3(Mathf.Cos(a), 0f, Mathf.Sin(a));
                Part(PrimitiveType.Cube, parent, center + radial * radius, new Vector3(0.012f, 0.02f, len),
                    Quaternion.LookRotation(radial, Vector3.up), mat);
            }
        }

        static GameObject Part(PrimitiveType type, Transform parent, Vector3 pos, Vector3 scale, Quaternion rot, Material mat)
        {
            var go = GameObject.CreatePrimitive(type);
            var col = go.GetComponent<Collider>();
            if (col) Destroy(col);
            go.transform.SetParent(parent, false);
            go.transform.localPosition = pos; go.transform.localRotation = rot; go.transform.localScale = scale;
            go.GetComponent<MeshRenderer>().sharedMaterial = mat;
            return go;
        }

        /// <summary>Procedural clips via AudioClip.Create + SetData. WebGL supports that pair;
        /// the PCM-callback overload of Create is not used, because WebGL does not run it.</summary>
        void EnsureAudio()
        {
            if (_audioOk) return;
            try
            {
                _motor = gameObject.AddComponent<AudioSource>();
                _motor.clip = MakeHumClip();
                _motor.loop = true;
                _motor.playOnAwake = false;
                _motor.spatialBlend = 0f;
                _bonk = ChildSource("Bonk", MakeBonkClip(), false);
                _crash = ChildSource("Crash", MakeCrashClip(), false);
                _audioOk = _motor.clip != null;
            }
            catch (System.Exception err)
            {
                Debug.LogWarning("[EPViewer] drone audio unavailable: " + err.Message);
                _audioOk = false;
            }
        }

        AudioSource ChildSource(string name, AudioClip clip, bool loop)
        {
            var go = new GameObject(name);
            go.transform.SetParent(transform, false);
            var source = go.AddComponent<AudioSource>();
            source.clip = clip;
            source.loop = loop;
            source.playOnAwake = false;
            source.spatialBlend = 0f;
            return source;
        }

        public void StartFlightAudio()
        {
            EnsureAudio();
            if (_motor == null || _motor.clip == null) return;
            _motor.pitch = 0.9f;
            _motor.volume = 0.28f;
            if (!_motor.isPlaying) _motor.Play();
        }

        public void SetThrottle(float throttle) => _throttle = Mathf.Clamp01(throttle);

        public void BeginCrash()
        {
            if (phase != Phase.Flying) return;
            _home = transform.position;
            _homeYaw = transform.eulerAngles.y;
            _spin = Random.Range(220f, 420f) * (Random.value > 0.5f ? 1f : -1f);
            _impactPlayed = false;
            phase = Phase.Crashing;
        }

        public void BeginRecover()
        {
            if (phase != Phase.Crashed && phase != Phase.Crashing) return;
            phase = Phase.Recovering;
            _impactPlayed = false;
            if (visual) visual.localRotation = Quaternion.identity;
            StartFlightAudio();
        }

        /// <summary>Face the flight heading, lean into the motion, bob, spin the props, and hum with the throttle.</summary>
        public void Tick(float yaw, Vector3 moveDir, float dt)
        {
            if (phase != Phase.Flying)
                return;
            transform.rotation = Quaternion.Euler(0, yaw, 0);
            var local = Quaternion.Euler(0, -yaw, 0) * moveDir;
            var want = new Vector3(local.z * maxTilt, 0, -local.x * maxTilt);
            tilt = Vector3.Lerp(tilt, want, 1f - Mathf.Exp(-6f * dt));
            if (visual)
            {
                visual.localRotation = Quaternion.Euler(tilt);
                visual.localPosition = Vector3.up * Mathf.Sin(Time.time * Mathf.PI * 2f * bobHz) * bobAmp;
            }
            _propLoad = Mathf.MoveTowards(_propLoad, Mathf.Lerp(0.35f, 1.6f, _throttle), dt * 2.2f);
            Spin(_propLoad, dt);
            SetLamp(new Color(0.85f, 0.95f, 1f), 3.2f + 0.6f * _throttle);
            if (_bonkCooldown > 0f) _bonkCooldown -= dt;
            if (_motor != null && _motor.isPlaying)
            {
                _motor.pitch = 0.82f + 0.7f * _throttle;
                _motor.volume = 0.22f + 0.38f * _throttle;
            }
        }

        /// <summary>Fall, tumble, and lie still. Returns true while the caller should skip flight controls.</summary>
        public bool TickDown(float groundY, float dt)
        {
            if (phase == Phase.Flying) return false;
            if (phase == Phase.Crashing) TickCrash(groundY, dt);
            else if (phase == Phase.Crashed) TickCrashed(dt);
            else TickRecover(dt);
            return phase != Phase.Flying;
        }

        void TickCrash(float groundY, float dt)
        {
            float floor = groundY + 0.45f;
            transform.position += Vector3.down * (16f * dt);
            _homeYaw += _spin * dt;
            transform.rotation = Quaternion.Euler(Mathf.Sin(Time.time * 9f) * 70f, _homeYaw, Mathf.Cos(Time.time * 7f) * 55f);
            _propLoad = Mathf.MoveTowards(_propLoad, 0.05f, dt * 1.4f);
            Spin(_propLoad, dt);
            SetLamp(new Color(1f, 0.55f, 0.08f), 2.4f);
            if (_motor != null)
            {
                _motor.pitch = Mathf.MoveTowards(_motor.pitch, 0.45f, dt);
                _motor.volume = Mathf.MoveTowards(_motor.volume, 0.12f, dt * 0.4f);
            }
            if (transform.position.y <= floor)
            {
                var p = transform.position;
                p.y = floor;
                transform.position = p;
                transform.rotation = Quaternion.Euler(78f, _homeYaw, 28f);
                if (visual) { visual.localRotation = Quaternion.identity; visual.localPosition = Vector3.zero; }
                if (!_impactPlayed)
                {
                    _impactPlayed = true;
                    PlayCrash();
                }
                if (_motor != null && _motor.isPlaying) _motor.Pause();
                phase = Phase.Crashed;
            }
        }

        void TickCrashed(float dt)
        {
            _propLoad = Mathf.MoveTowards(_propLoad, 0f, dt * 0.4f);
            Spin(_propLoad, dt);
            SetLamp(new Color(0.95f, 0.12f, 0.08f), 1.6f + 0.4f * Mathf.PingPong(Time.time, 0.35f));
            if (_motor != null && _motor.isPlaying) _motor.Pause();
        }

        void TickRecover(float dt)
        {
            Vector3 to = _home - transform.position;
            float dist = to.magnitude;
            if (dist < 0.2f)
            {
                transform.position = _home;
                transform.rotation = Quaternion.Euler(0f, _homeYaw, 0f);
                if (visual) visual.localRotation = Quaternion.identity;
                phase = Phase.Flying;
                StartFlightAudio();
                return;
            }
            transform.position += to.normalized * Mathf.Min(dist, 18f * dt);
            transform.rotation = Quaternion.Slerp(transform.rotation, Quaternion.Euler(0f, _homeYaw, 0f), 1f - Mathf.Exp(-4f * dt));
            _propLoad = Mathf.MoveTowards(_propLoad, 1.3f, dt * 2f);
            Spin(_propLoad, dt);
            SetLamp(new Color(0.85f, 0.95f, 1f), 3f);
            if (_motor != null)
            {
                if (!_motor.isPlaying) _motor.Play();
                _motor.pitch = 1.15f;
                _motor.volume = 0.4f;
            }
        }

        /// <summary>Soft bonk when a flying drone settles onto the floor. The crash gag uses PlayCrash instead.</summary>
        public void NotifyGentleLanding()
        {
            if (phase != Phase.Flying || _bonk == null || _bonk.clip == null || _bonkCooldown > 0f) return;
            _bonkCooldown = 0.6f;
            _bonk.pitch = 0.8f + Random.Range(0f, 0.3f);
            _bonk.volume = 0.45f;
            _bonk.Play();
        }

        void PlayCrash()
        {
            if (_crash == null || _crash.clip == null) return;
            _crash.pitch = 0.85f + Random.Range(0f, 0.25f);
            _crash.volume = 0.9f;
            _crash.Play();
        }

        void SetLamp(Color c, float intensity)
        {
            if (_headlamp == null) return;
            _headlamp.color = c;
            if (_headlamp.HasProperty("_BaseColor")) _headlamp.SetColor("_BaseColor", c);
            if (_headlamp.HasProperty("_EmissionColor")) _headlamp.SetColor("_EmissionColor", c * intensity);
        }

        void Spin(float load, float dt)
        {
            if (props == null) return;
            float deg = propRpm * Mathf.Max(0f, load) * 6f * dt;
            float pitch = Mathf.Lerp(6f, 22f, Mathf.Clamp01(load / 1.6f));
            for (int i = 0; i < props.Length; i++)
            {
                if (!props[i]) continue;
                props[i].Rotate(Vector3.up, deg * (i % 2 == 0 ? 1f : -1f), Space.Self);
            }
            if (blades != null)
            {
                for (int i = 0; i < blades.Length; i++)
                {
                    if (!blades[i]) continue;
                    blades[i].localRotation = Quaternion.Euler(pitch, (i % 3) * 120f, 0f);
                }
            }
            if (_blurMats == null) return;
            float alpha = Mathf.Lerp(0.06f, 0.42f, Mathf.Clamp01(load / 1.4f));
            foreach (var mat in _blurMats)
            {
                if (mat == null) continue;
                var c = mat.color;
                c.a = alpha;
                mat.color = c;
                if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", c);
            }
        }

        static AudioClip MakeClip(string name, float[] data, int sampleRate)
        {
            var clip = AudioClip.Create(name, data.Length, 1, sampleRate, false);
            if (clip == null || !clip.SetData(data, 0)) return null;
            return clip;
        }

        static AudioClip MakeHumClip()
        {
            const int sampleRate = 22050;
            var data = new float[sampleRate];
            for (int i = 0; i < sampleRate; i++)
            {
                float t = i / (float)sampleRate;
                float s =
                    0.55f * Mathf.Sin(2f * Mathf.PI * 110f * t) +
                    0.35f * Mathf.Sin(2f * Mathf.PI * 220f * t) +
                    0.20f * Mathf.Sin(2f * Mathf.PI * 330f * t) +
                    0.08f * Mathf.Sin(2f * Mathf.PI * 55f * t);
                s += (Mathf.PerlinNoise(t * 40f, 0.3f) - 0.5f) * 0.15f;
                data[i] = Mathf.Clamp(s * 0.55f, -1f, 1f);
            }
            return MakeClip("DroneHum", data, sampleRate);
        }

        static AudioClip MakeBonkClip()
        {
            const int sampleRate = 22050;
            int n = sampleRate / 4;
            var data = new float[n];
            for (int i = 0; i < n; i++)
            {
                float t = i / (float)sampleRate;
                float env = Mathf.Exp(-t * 18f);
                float s =
                    0.7f * Mathf.Sin(2f * Mathf.PI * 90f * t) * env +
                    0.5f * Mathf.Sin(2f * Mathf.PI * 180f * t) * env +
                    (Mathf.PerlinNoise(t * 30f, 1.2f) - 0.5f) * 0.35f * env;
                data[i] = Mathf.Clamp(s, -1f, 1f);
            }
            return MakeClip("DroneBonk", data, sampleRate);
        }

        static AudioClip MakeCrashClip()
        {
            const int sampleRate = 22050;
            int n = sampleRate;
            var data = new float[n];
            for (int i = 0; i < n; i++)
            {
                float t = i / (float)sampleRate;
                float env = Mathf.Exp(-t * 4.5f);
                float s =
                    0.9f * Mathf.Sin(2f * Mathf.PI * 55f * t) * env +
                    0.7f * Mathf.Sin(2f * Mathf.PI * 90f * t) * env +
                    0.5f * Mathf.Sin(2f * Mathf.PI * 140f * t) * env +
                    (Mathf.PerlinNoise(t * 80f, 0.4f) - 0.5f) * 0.9f * env +
                    0.35f * Mathf.Sin(2f * Mathf.PI * (30f + t * 80f) * t) * env;
                data[i] = Mathf.Clamp(s, -1f, 1f);
            }
            return MakeClip("DroneCrash", data, sampleRate);
        }
    }
}
