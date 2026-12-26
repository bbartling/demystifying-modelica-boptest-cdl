"""Lesson 5 drone audio, without Unity.

The OpenStudio csharp_probe is a net10 win-x64 console program and is not
invoked by CI, so it cannot host this check. These tests lock the VCA21
waveforms, the runtime AudioListener, and the WebGL gesture path by executing
the sample math and reading the scripts the viewer compiles.
"""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

SCRIPTS = LABS / "tutorial05" / "UnityViewer" / "Assets" / "Scripts"
SCENE = LABS / "tutorial05" / "UnityViewer" / "Assets" / "Scenes" / "Viewer.unity"
README = LABS / "tutorial05" / "README.md"
JSLIB = (
    ROOT
    / "labs"
    / "tutorial05"
    / "UnityViewer"
    / "Assets"
    / "Plugins"
    / "WebGL"
    / "EPViewerAudioUnlock.jslib"
)

# UnityEngine.AudioListener YAML class id. The committed scene must not gain one.
AUDIO_LISTENER_CLASS = "!u!81"


def _text(path):
    return path.read_text(encoding="utf-8")


def _method(src, start, end):
    i = src.index(start)
    j = src.index(end, i + len(start))
    return src[i:j]


def load_from_throttle(throttle):
    t = min(1.0, max(0.0, throttle))
    return 0.85 + (1.4 - 0.85) * t


def motor_pitch(throttle):
    """DroneController flying pitch: 0.9 + 0.45 * (load - 0.85)."""
    return 0.9 + 0.45 * (load_from_throttle(throttle) - 0.85)


def motor_gain(throttle):
    """DroneController flying gain, motorVolume 0.45."""
    return 0.45 * (0.75 + 0.35 * (load_from_throttle(throttle) - 0.85))


def hum_sample(i, perlin, sample_rate=44100):
    t = i / float(sample_rate)
    s = (
        0.55 * math.sin(2.0 * math.pi * 110.0 * t)
        + 0.35 * math.sin(2.0 * math.pi * 220.0 * t)
        + 0.20 * math.sin(2.0 * math.pi * 330.0 * t)
        + 0.08 * math.sin(2.0 * math.pi * 55.0 * t)
    )
    s += (perlin(t * 40.0, 0.3) - 0.5) * 0.15
    return max(-1.0, min(1.0, s * 0.55))


def crash_sample(i, signed_noise, sample_rate=44100):
    t = i / float(sample_rate)
    env = math.exp(-t * 4.5)
    s = (
        0.9 * math.sin(2.0 * math.pi * 55.0 * t) * env
        + 0.7 * math.sin(2.0 * math.pi * 90.0 * t) * env
        + 0.5 * math.sin(2.0 * math.pi * 140.0 * t) * env
        + signed_noise * 0.55 * env
        + 0.35 * math.sin(2.0 * math.pi * (30.0 + t * 80.0) * t) * env
    )
    return max(-1.0, min(1.0, s))


class DroneWaveformTests(unittest.TestCase):
    def test_vca21_hum_is_audible_and_crash_envelope_decays(self):
        self.assertAlmostEqual(hum_sample(0, lambda x, y: 0.5), 0.0, places=6)
        energy = sum(hum_sample(i, lambda x, y: 0.5) ** 2 for i in range(0, 44100, 50))
        self.assertGreater(energy, 1.0)
        # t = 0.05 s is a peak of the 55 Hz dying partial; t = 1 s has decayed by exp(-4.5).
        early = abs(crash_sample(2205, 0.0))
        late = abs(crash_sample(44099, 0.0))
        self.assertGreater(early, 0.4)
        self.assertGreater(early, late * 20.0)
        self.assertLessEqual(abs(crash_sample(1000, 1.0)), 1.0)

    def test_pitch_matches_vca21_idle_and_full_stick(self):
        self.assertAlmostEqual(motor_pitch(0.0), 0.9)
        self.assertAlmostEqual(motor_pitch(1.0), 0.9 + 0.45 * 0.55)
        self.assertAlmostEqual(motor_gain(0.0), 0.45 * 0.75)
        self.assertAlmostEqual(motor_gain(1.0), 0.45 * (0.75 + 0.35 * 0.55))
        self.assertAlmostEqual(0.45 * 0.15, 0.0675)

    def test_scripts_use_the_vca21_clips_and_playvol_rule(self):
        synth = _text(SCRIPTS / "DroneAudioSynth.cs")
        drone = _text(SCRIPTS / "ProceduralDrone.cs")
        self.assertIn("public const int SampleRate = 44100;", synth)
        self.assertIn("public const float MotorVolume = 0.45f;", synth)
        self.assertIn("public const float IdleLoad = 0.85f;", synth)
        self.assertIn("public const float MovingLoad = 1.4f;", synth)
        self.assertIn("public const float RecoverPitch = 1.2f;", synth)
        self.assertIn("return 0.9f + 0.45f * (load - IdleLoad);", synth)
        self.assertIn("return MotorVolume * (0.75f + 0.35f * (load - IdleLoad));", synth)
        self.assertIn("Lerp(pitch, 0.55f, 0.08f)", synth)
        self.assertIn("Lerp(gain, MotorVolume * 0.15f, 0.08f)", synth)
        for line in (
            "0.55f * Sin(2f * Pi * 110f * t)",
            "0.35f * Sin(2f * Pi * 220f * t)",
            "0.20f * Sin(2f * Pi * 330f * t)",
            "0.08f * Sin(2f * Pi * 55f * t)",
            "perlin(t * 40f, 0.3f)",
            "0.7f * Sin(2f * Pi * 90f * t) * env",
            "0.35f * Sin(2f * Pi * 45f * t) * env",
            "0.9f * Sin(2f * Pi * 55f * t) * env",
            "signedNoise * 0.55f * env",
            "Math.Exp(-t * 4.5)",
            "Math.Exp(-t * 18.0)",
        ):
            self.assertIn(line, synth)
        self.assertNotIn("PCMReaderCallback", drone)
        self.assertNotIn("PCMReaderCallback", synth)
        self.assertIn('AudioClip.Create(name, data.Length, 1, DroneAudioSynth.SampleRate, false)', drone)
        self.assertIn('"DroneHumLoud"', drone)
        self.assertIn('"DroneCrashSilly"', drone)
        self.assertIn('"DroneBonk"', drone)
        self.assertIn("SetData(data, 0)", drone)
        begin = _method(drone, "public void BeginCrash()", "public void BeginRecover()")
        self.assertIn("PlayCrash();", begin)
        crashing = _method(drone, "void TickCrash(", "void TickCrashed(")
        self.assertNotIn("PlayCrash();", crashing)
        self.assertIn("WindDownPitch", crashing)
        self.assertIn("vol < 0.02f", drone)
        self.assertIn("spatialBlend = 0f", drone)
        self.assertIn("playOnAwake = false", drone)
        self.assertIn("mute = false", drone)
        self.assertIn("0.75f + Random.Range(0f, 0.5f)", drone)
        self.assertIn("0.85f + Random.Range(0f, 0.3f)", drone)


class DroneOutputTests(unittest.TestCase):
    def test_committed_scene_has_no_listener_and_play_mode_adds_one(self):
        scene = _text(SCENE)
        self.assertNotIn(AUDIO_LISTENER_CLASS, scene)
        audio = _text(SCRIPTS / "ViewerAudio.cs")
        rig = _text(SCRIPTS / "CameraRig.cs")
        builder = _text(SCRIPTS / "Editor" / "ViewerSceneBuilder.cs")
        self.assertIn("AddComponent<AudioListener>", audio)
        self.assertIn("Camera.main", audio)
        self.assertIn("ViewerAudio.EnsureListener()", rig)
        drone_on = _method(rig, "public void SetDrone(bool on)", "public void CrashDrone()")
        self.assertIn("ViewerAudio.EnsureListener()", drone_on)
        self.assertIn("AddComponent<AudioListener>", builder)

    def test_screenshot_mute_is_only_for_epshots_and_is_restored(self):
        shots = _text(SCRIPTS / "ScreenshotDirector.cs")
        audio = _text(SCRIPTS / "ViewerAudio.cs")
        self.assertIn('args[i] == "-epShots"', shots)
        self.assertIn("AudioListener.volume = 0f", shots)
        self.assertIn("void OnDestroy()", shots)
        self.assertIn("AudioListener.volume = _volumeBefore", shots)
        self.assertIn("AudioListener.pause = false", audio)
        self.assertIn('"-epShots"', audio)

    def test_webgl_unlocks_on_the_first_click_or_key_without_streaming_clips(self):
        audio = _text(SCRIPTS / "ViewerAudio.cs")
        plugin = _text(JSLIB)
        self.assertIn("pointerdown", plugin)
        self.assertIn("keydown", plugin)
        self.assertIn("resume", plugin)
        self.assertNotIn("PCMReaderCallback", audio)
        self.assertIn("AudioClip.Create(", audio)
        self.assertIn(", false)", audio)
        self.assertIn("SetData(", audio)
        self.assertIn("NotifyGesture", audio)
        readme = _text(README)
        self.assertIn("pip install -r labs\\tutorial05\\requirements.txt", readme)
        self.assertIn("labs\\tutorial05\\run_all.py --webgl", readme)
        self.assertIn("labs\\tutorial05\\flask_app.py", readme)
        self.assertIn("http://127.0.0.1:5005/", readme)
        self.assertIn("first click enables sound", readme.lower())


if __name__ == "__main__":
    unittest.main()
