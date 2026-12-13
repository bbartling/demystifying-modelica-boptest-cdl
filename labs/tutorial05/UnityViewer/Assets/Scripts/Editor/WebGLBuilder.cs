using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEngine;

namespace EPViewer.EditorTools
{
    /// <summary>
    /// Tools > EnergyPlus > Build WebGL, plus the headless entry point build_webgl.py calls:
    ///   Unity.exe -batchmode -quit -projectPath UnityViewer -buildTarget WebGL
    ///             -executeMethod EPViewer.EditorTools.WebGLBuilder.BuildWebGL -outDir ..\webgl -logFile ...
    /// Rebuilds the Viewer scene, sets the web player options (Gzip, no decompression fallback, data caching),
    /// and writes index.html + Build/ + TemplateData/ + StreamingAssets/ into -outDir for flask_app.py to serve.
    /// </summary>
    public static class WebGLBuilder
    {
        static string DefaultOut() => Path.GetFullPath(Path.Combine(Application.dataPath, "..", "..", "webgl"));

        static string Arg(string name, string fallback)
        {
            var a = Environment.GetCommandLineArgs();
            for (int i = 0; i < a.Length - 1; i++) if (a[i] == name) return a[i + 1];
            return fallback;
        }

        [MenuItem("Tools/EnergyPlus/Build WebGL (labs/tutorial05/webgl)")]
        public static void BuildMenu() => Build(DefaultOut());

        /// <summary>Batch entry point. Exits with code 1 on any failure so scripts can tell.</summary>
        public static void BuildWebGL()
        {
            try { Build(Path.GetFullPath(Arg("-outDir", DefaultOut()))); }
            catch (Exception e) { Debug.LogException(e); EditorApplication.Exit(1); }
        }

        public static void Configure()
        {
            PlayerSettings.WebGL.compressionFormat = WebGLCompressionFormat.Gzip;  // Build/*.gz, served with Content-Encoding: gzip
            PlayerSettings.WebGL.decompressionFallback = false;                     // the server sends the header, no JS decompressor
            PlayerSettings.WebGL.dataCaching = true;
            PlayerSettings.WebGL.exceptionSupport = WebGLExceptionSupport.ExplicitlyThrownExceptionsOnly;
            PlayerSettings.runInBackground = true;
        }

        public static void Build(string outDir)
        {
            var t0 = DateTime.Now;
            foreach (var f in new[] { "geometry.json", "results_meta.json" })
                if (!File.Exists(Path.Combine(Application.streamingAssetsPath, f)))
                    throw new FileNotFoundException("StreamingAssets/" + f + " is missing; run labs/tutorial05/run_all.py first");

            ViewerSceneBuilder.BuildScene();
            Configure();
            if (EditorUserBuildSettings.activeBuildTarget != BuildTarget.WebGL)
                EditorUserBuildSettings.SwitchActiveBuildTarget(BuildTargetGroup.WebGL, BuildTarget.WebGL);
            AssetDatabase.SaveAssets();

            // clear only what a WebGL build writes, never anything else in the folder
            Directory.CreateDirectory(outDir);
            foreach (var d in new[] { "Build", "TemplateData", "StreamingAssets" })
                if (Directory.Exists(Path.Combine(outDir, d))) Directory.Delete(Path.Combine(outDir, d), true);
            if (File.Exists(Path.Combine(outDir, "index.html"))) File.Delete(Path.Combine(outDir, "index.html"));

            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = new[] { ViewerSceneBuilder.ScenePath },
                locationPathName = outDir,
                target = BuildTarget.WebGL,
                targetGroup = BuildTargetGroup.WebGL,
                options = BuildOptions.None
            });
            var s = report.summary;
            if (s.result != BuildResult.Succeeded)
                throw new Exception($"WebGL build {s.result}: {s.totalErrors} errors, see the log above");

            var build = Path.Combine(outDir, "Build");
            var wasm = Directory.Exists(build) ? Directory.GetFiles(build, "*.wasm*") : new string[0];
            if (!File.Exists(Path.Combine(outDir, "index.html")) || wasm.Length == 0)
                throw new FileNotFoundException("WebGL build finished but index.html or Build/*.wasm* is missing in " + outDir);
            long bytes = Directory.GetFiles(outDir, "*", SearchOption.AllDirectories).Sum(f => new FileInfo(f).Length);
            Debug.Log($"[EPViewer] WebGL build OK: {outDir}  {bytes / 1048576f:0.0} MiB, {s.totalWarnings} warnings, " +
                      $"{(DateTime.Now - t0).TotalSeconds:0} s, Unity {Application.unityVersion}, compression {PlayerSettings.WebGL.compressionFormat}, wasm {Path.GetFileName(wasm[0])}");
        }
    }
}
