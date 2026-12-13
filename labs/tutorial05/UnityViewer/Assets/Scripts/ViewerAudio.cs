using System.Runtime.InteropServices;
using UnityEngine;
using UnityEngine.InputSystem;

namespace EPViewer
{
    /// <summary>
    /// Viewer.unity's Main Camera has a Camera and a CameraRig and no AudioListener, so every
    /// AudioSource.Play is silent. The G drone chase moves that same camera. This adds one
    /// listener on the active camera at play. WebGL suspends audio until a user gesture.
    /// The unlock blip is a prefilled SetData clip (stream false, no reader callback), and
    /// a browser plugin resumes the AudioContext on pointerdown and keydown.
    /// ScreenshotDirector is the only code that sets AudioListener.volume to 0, and only when
    /// the player was started with -epShots. A normal play clears a volume left at 0.
    /// </summary>
    [DefaultExecutionOrder(-10000)]
    public class ViewerAudio : MonoBehaviour
    {
        public static bool GestureHeard { get; private set; }
        static bool _kickPlayed;
        AudioSource _kick;

        public static bool CanOutput
        {
            get
            {
#if UNITY_WEBGL && !UNITY_EDITOR
                return GestureHeard;
#else
                return true;
#endif
            }
        }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            EnsureListener();
            if (!CommandLineHas("-epShots"))
            {
                AudioListener.pause = false;
                if (AudioListener.volume <= 0f)
                    AudioListener.volume = 1f;
            }
#if UNITY_WEBGL && !UNITY_EDITOR
            EPViewer_RegisterAudioUnlock();
#endif
            if (UnityEngine.Object.FindAnyObjectByType<ViewerAudio>() == null)
            {
                var go = new GameObject("ViewerAudio");
                go.hideFlags = HideFlags.DontSave;
                go.AddComponent<ViewerAudio>();
            }
        }

        /// <summary>Put a listener on the active camera (orbit and drone chase are that camera).</summary>
        public static void EnsureListener()
        {
            var cam = Camera.main != null ? Camera.main : UnityEngine.Object.FindAnyObjectByType<Camera>();
            if (cam != null)
            {
                if (cam.GetComponent<AudioListener>() == null && UnityEngine.Object.FindAnyObjectByType<AudioListener>() == null)
                {
                    var listener = cam.gameObject.AddComponent<AudioListener>();
                    listener.hideFlags = HideFlags.DontSaveInEditor;
                }
                return;
            }
            if (UnityEngine.Object.FindAnyObjectByType<AudioListener>() == null)
            {
                var go = new GameObject("ViewerAudioListener");
                go.hideFlags = HideFlags.DontSave;
                go.AddComponent<AudioListener>();
            }
        }

        public static void NotifyGesture()
        {
            if (GestureHeard) return;
            GestureHeard = true;
#if UNITY_WEBGL && !UNITY_EDITOR
            var host = UnityEngine.Object.FindAnyObjectByType<ViewerAudio>();
            if (host != null) host.Kick();
#endif
        }

        void Update()
        {
            if (GestureHeard || !Pressed()) return;
            NotifyGesture();
        }

        static bool Pressed()
        {
            var mouse = Mouse.current;
            if (mouse != null && (mouse.leftButton.wasPressedThisFrame
                || mouse.rightButton.wasPressedThisFrame
                || mouse.middleButton.wasPressedThisFrame))
                return true;
            var keyboard = Keyboard.current;
            if (keyboard != null && keyboard.anyKey.wasPressedThisFrame)
                return true;
            var touch = Touchscreen.current;
            return touch != null && touch.primaryTouch.press.wasPressedThisFrame;
        }

        void Kick()
        {
            if (_kickPlayed) return;
            _kickPlayed = true;
            if (_kick == null) _kick = gameObject.AddComponent<AudioSource>();
            _kick.playOnAwake = false;
            _kick.spatialBlend = 0f;
            _kick.mute = false;
            _kick.loop = false;
            _kick.volume = 1f;
            var data = new float[256];
            var clip = AudioClip.Create("WebAudioUnlock", data.Length, 1, DroneAudioSynth.SampleRate, false);
            if (clip != null && clip.SetData(data, 0))
            {
                _kick.clip = clip;
                _kick.Play();
            }
        }

        static bool CommandLineHas(string arg)
        {
            var args = System.Environment.GetCommandLineArgs();
            for (int i = 0; i < args.Length; i++)
                if (args[i] == arg) return true;
            return false;
        }

#if UNITY_WEBGL && !UNITY_EDITOR
        [DllImport("__Internal")]
        static extern void EPViewer_RegisterAudioUnlock();
#endif
    }
}
