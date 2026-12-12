using UnityEngine;

namespace EPViewer
{
    /// <summary>A tiny quadcopter made of primitives (body, camera ball, four arms and two-blade props, a teal status light).
    /// Adapted from the flyable twin drone in py-bacnet-stacks-playground vibe_code_apps_21 (ProceduralDroneFactory,
    /// DroneVisualBob, DroneController sounds and the crash-and-tumble gag).
    /// The body has no collider, so surface clicks still hit the house.</summary>
    public class ProceduralDrone : MonoBehaviour
    {
        public enum Phase { Flying, Crashing, Crashed, Recovering }

        public Transform[] props;
        public Transform visual;
        public float propRpm = 1800f, bobAmp = 0.05f, bobHz = 1.6f, maxTilt = 14f;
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

        public static ProceduralDrone Build(Vector3 position)
        {
            var root = new GameObject("Drone");
            root.transform.position = position;
            var visual = new GameObject("Visual").transform;
            visual.SetParent(root.transform, false);
            var body = BuildingLoader.MakeLit(new Color(0.45f, 0.45f, 0.48f));
            var arm = BuildingLoader.MakeLit(new Color(0.28f, 0.28f, 0.30f));
            var prop = BuildingLoader.MakeLit(new Color(0.75f, 0.75f, 0.77f));
            var dark = BuildingLoader.MakeLit(new Color(0.18f, 0.18f, 0.20f));
            var teal = BuildingLoader.MakeLit(new Color(0.17f, 0.70f, 0.64f));

            Part(PrimitiveType.Cube, visual, Vector3.zero, new Vector3(0.40f, 0.16f, 0.55f), Quaternion.identity, body);
            Part(PrimitiveType.Sphere, visual, new Vector3(0, -0.05f, 0.24f), Vector3.one * 0.12f, Quaternion.identity, dark);
            Part(PrimitiveType.Sphere, visual, new Vector3(0, 0.09f, -0.2f), Vector3.one * 0.06f, Quaternion.identity, teal);
            var props = new Transform[4];
            float reach = 0.48f;
            Vector3[] corners = { new Vector3(reach, 0.06f, reach), new Vector3(reach, 0.06f, -reach), new Vector3(-reach, 0.06f, reach), new Vector3(-reach, 0.06f, -reach) };
            for (int i = 0; i < 4; i++)
            {
                var c = corners[i];
                Part(PrimitiveType.Cube, visual, c * 0.5f, new Vector3(0.06f, 0.04f, reach * 1.35f), Quaternion.LookRotation(new Vector3(c.x, 0, c.z)), arm);
                Part(PrimitiveType.Cylinder, visual, c, new Vector3(0.08f, 0.03f, 0.08f), Quaternion.identity, dark);
                var pivot = new GameObject("Prop" + i).transform;
                pivot.SetParent(visual, false);
                pivot.localPosition = c + Vector3.up * 0.04f;
                Part(PrimitiveType.Cube, pivot, Vector3.zero, new Vector3(0.5f, 0.01f, 0.06f), Quaternion.Euler(0, 0, 4), prop);
                props[i] = pivot;
            }
            var d = root.AddComponent<ProceduralDrone>();
            d.props = props; d.visual = visual;
            d.EnsureAudio();
            return d;
        }

        static void Part(PrimitiveType type, Transform parent, Vector3 pos, Vector3 scale, Quaternion rot, Material mat)
        {
            var go = GameObject.CreatePrimitive(type);
            var col = go.GetComponent<Collider>();
            if (col) Destroy(col);
            go.transform.SetParent(parent, false);
            go.transform.localPosition = pos; go.transform.localRotation = rot; go.transform.localScale = scale;
            go.GetComponent<MeshRenderer>().sharedMaterial = mat;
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
            Spin(Mathf.Lerp(0.35f, 1.6f, _throttle), dt);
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
            transform.rotation = Quaternion.Euler(Mathf.Sin(Time.time * 9f) * 50f, _homeYaw, Mathf.Cos(Time.time * 7f) * 40f);
            Spin(0.4f, dt);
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
            Spin(0.05f, dt);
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
            Spin(1.4f, dt);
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

        void Spin(float load, float dt)
        {
            if (props == null) return;
            float deg = propRpm * load * 6f * dt;
            foreach (var p in props) if (p) p.Rotate(Vector3.up, deg, Space.Self);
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
