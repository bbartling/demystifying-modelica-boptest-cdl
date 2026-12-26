using System;

namespace EPViewer
{
    /// <summary>
    /// Sample math from vibe code app 21 <c>DroneController</c> (DroneHumLoud, DroneBonk,
    /// DroneCrashSilly) and the flying pitch/gain rule in that file. MachineAudioHub.PlayVol
    /// is the pause-below-0.02 rule applied by <see cref="ProceduralDrone"/>. No UnityEngine
    /// types: the same formulas can be checked without the editor. Playback fills the clips
    /// with <c>Mathf.PerlinNoise</c> and <c>Random.value</c>, then <c>AudioClip.SetData</c>.
    /// </summary>
    public static class DroneAudioSynth
    {
        public const int SampleRate = 44100;
        public const float MotorVolume = 0.45f;
        public const float IdleLoad = 0.85f;
        public const float MovingLoad = 1.4f;
        public const float RecoverPitch = 1.2f;
        const float Pi = 3.14159274f;

        public static float Clamp(float v, float lo, float hi) => v < lo ? lo : (v > hi ? hi : v);
        public static float Lerp(float a, float b, float t) => a + (b - a) * t;
        static float Clamp01(float v) => Clamp(v, 0f, 1f);
        static float Sin(float x) => (float)Math.Sin(x);

        public static float LoadFromThrottle(float throttle) =>
            Lerp(IdleLoad, MovingLoad, Clamp01(throttle));

        public static float MotorPitch(float throttle)
        {
            float load = LoadFromThrottle(throttle);
            return 0.9f + 0.45f * (load - IdleLoad);
        }

        public static float MotorGain(float throttle)
        {
            float load = LoadFromThrottle(throttle);
            return MotorVolume * (0.75f + 0.35f * (load - IdleLoad));
        }

        /// <summary>DroneController.TickLanding: lerp toward 0.55 / 15% volume by 0.08 each frame.</summary>
        public static float WindDownPitch(float pitch) => Lerp(pitch, 0.55f, 0.08f);

        public static float WindDownGain(float gain) => Lerp(gain, MotorVolume * 0.15f, 0.08f);

        public static float[] FillHum(Func<float, float, float> perlin)
        {
            var data = new float[SampleRate];
            for (int i = 0; i < data.Length; i++)
                data[i] = HumSample(i, perlin);
            return data;
        }

        public static float[] FillBonk(Func<float> signedNoise)
        {
            var data = new float[SampleRate / 4];
            for (int i = 0; i < data.Length; i++)
                data[i] = BonkSample(i, signedNoise());
            return data;
        }

        public static float[] FillCrash(Func<float> signedNoise)
        {
            var data = new float[SampleRate];
            for (int i = 0; i < data.Length; i++)
                data[i] = CrashSample(i, signedNoise());
            return data;
        }

        public static float HumSample(int i, Func<float, float, float> perlin)
        {
            float t = i / (float)SampleRate;
            float s =
                0.55f * Sin(2f * Pi * 110f * t) +
                0.35f * Sin(2f * Pi * 220f * t) +
                0.20f * Sin(2f * Pi * 330f * t) +
                0.08f * Sin(2f * Pi * 55f * t);
            s += (perlin(t * 40f, 0.3f) - 0.5f) * 0.15f;
            return Clamp(s * 0.55f, -1f, 1f);
        }

        public static float BonkSample(int i, float signedNoise)
        {
            float t = i / (float)SampleRate;
            float env = (float)Math.Exp(-t * 18.0);
            float s =
                0.7f * Sin(2f * Pi * 90f * t) * env +
                0.5f * Sin(2f * Pi * 180f * t) * env +
                0.35f * Sin(2f * Pi * 45f * t) * env +
                signedNoise * 0.25f * env;
            return Clamp(s, -1f, 1f);
        }

        public static float CrashSample(int i, float signedNoise)
        {
            float t = i / (float)SampleRate;
            float env = (float)Math.Exp(-t * 4.5);
            float s =
                0.9f * Sin(2f * Pi * 55f * t) * env +
                0.7f * Sin(2f * Pi * 90f * t) * env +
                0.5f * Sin(2f * Pi * 140f * t) * env +
                signedNoise * 0.55f * env +
                0.35f * Sin(2f * Pi * (30f + t * 80f) * t) * env;
            return Clamp(s, -1f, 1f);
        }
    }
}
