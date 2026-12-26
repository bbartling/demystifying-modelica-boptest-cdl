using System;
using System.IO;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEngine;

namespace EPViewer.EditorTools
{
    /// <summary>
    /// Tools > EnergyPlus > Build Windows player, plus a batch entry point:
    ///   Unity.exe -batchmode -quit -projectPath UnityViewer -buildTarget Win64
    ///             -executeMethod EPViewer.EditorTools.DesktopBuilder.BuildWindows -outDir Build\Windows -logFile ...
    /// Builds the committed Viewer scene as it is (no scene or material rebuild), so a compile
    /// check and a screenshot run leave the tracked assets alone. Build*/ is git-ignored.
    /// </summary>
    public static class DesktopBuilder
    {
        static string DefaultOut() => Path.GetFullPath(Path.Combine(Application.dataPath, "..", "Build", "Windows"));

        static string Arg(string name, string fallback)
        {
            var a = Environment.GetCommandLineArgs();
            for (int i = 0; i < a.Length - 1; i++) if (a[i] == name) return a[i + 1];
            return fallback;
        }

        [MenuItem("Tools/EnergyPlus/Build Windows player (UnityViewer/Build/Windows)")]
        public static void BuildMenu() => Build(DefaultOut());

        public static void BuildWindows()
        {
            try { Build(Path.GetFullPath(Arg("-outDir", DefaultOut()))); }
            catch (Exception e) { Debug.LogException(e); EditorApplication.Exit(1); }
        }

        public static void Build(string outDir)
        {
            Directory.CreateDirectory(outDir);
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = new[] { ViewerSceneBuilder.ScenePath },
                locationPathName = Path.Combine(outDir, "EPViewer.exe"),
                target = BuildTarget.StandaloneWindows64,
                targetGroup = BuildTargetGroup.Standalone,
                options = BuildOptions.None
            });
            var s = report.summary;
            if (s.result != BuildResult.Succeeded)
                throw new Exception($"Windows build {s.result}: {s.totalErrors} errors, see the log above");
            Debug.Log($"[EPViewer] Windows build OK: {outDir}  {s.totalSize / 1048576f:0.0} MiB, {s.totalWarnings} warnings, Unity {Application.unityVersion}");
        }
    }
}
