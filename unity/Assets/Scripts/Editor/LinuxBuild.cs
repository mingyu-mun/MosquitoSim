using System.IO;
using System.Text;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEngine;

namespace MosquitoSim.EditorTools
{
    /// <summary>
    /// 12/01: Linux 64-bit player build for the lab server, from the menu, from the auto-test watcher
    /// (request.txt with build_player=linux) or from the command line:
    ///   Unity.exe -batchmode -quit -projectPath unity -executeMethod MosquitoSim.EditorTools.LinuxBuild.BuildFromCommandLine
    /// Output: &lt;repo&gt;/builds/Linux/MosquitoSim.x86_64 (+ MosquitoSim_Data, UnityPlayer.so). The build holds third-party
    /// assets: never commit it or upload it to a cloud; carry it to the server directly.
    /// A report goes to AutoTest/build_report.txt.
    /// </summary>
    public static class LinuxBuild
    {
        const string ScenePath = "Assets/Scenes/Main.unity";

        static string OutDir => Path.GetFullPath(Path.Combine(Application.dataPath, "..", "..", "builds", "Linux"));
        static string ReportPath => Path.GetFullPath(Path.Combine(Application.dataPath, "..", "AutoTest", "build_report.txt"));

        [MenuItem("Tools/Build Linux Player (server)")]
        public static void BuildFromMenu() => Build();

        public static void BuildFromCommandLine()
        {
            bool ok = Build();
            EditorApplication.Exit(ok ? 0 : 1);
        }

        /// <summary>Returns true when the build succeeded. Never throws.</summary>
        public static bool Build()
        {
            var sb = new StringBuilder();
            sb.AppendLine($"time={System.DateTime.Now:yyyy-MM-dd HH:mm:ss}");
            bool ok = false;
            try
            {
                if (!BuildPipeline.IsBuildTargetSupported(BuildTargetGroup.Standalone, BuildTarget.StandaloneLinux64))
                {
                    sb.AppendLine("result=failed");
                    sb.AppendLine("reason=Linux Build Support is not installed for this Editor (Unity Hub > Installs > Add modules)");
                    return false;
                }
                if (!File.Exists(Path.GetFullPath(Path.Combine(Application.dataPath, "..", ScenePath))))
                {
                    sb.AppendLine("result=failed");
                    sb.AppendLine("reason=scene missing: " + ScenePath);
                    return false;
                }
                Directory.CreateDirectory(OutDir);
                var options = new BuildPlayerOptions
                {
                    scenes = new[] { ScenePath },
                    locationPathName = Path.Combine(OutDir, "MosquitoSim.x86_64"),
                    target = BuildTarget.StandaloneLinux64,
                    targetGroup = BuildTargetGroup.Standalone,
                    options = BuildOptions.None,
                };
                BuildReport report = BuildPipeline.BuildPlayer(options);
                var s = report.summary;
                ok = s.result == BuildResult.Succeeded;
                sb.AppendLine("result=" + (ok ? "succeeded" : "failed"));
                sb.AppendLine("output=" + options.locationPathName);
                sb.AppendLine($"size_mb={s.totalSize / (1024f * 1024f):F0}");
                sb.AppendLine($"seconds={s.totalTime.TotalSeconds:F0}");
                sb.AppendLine($"errors={s.totalErrors} warnings={s.totalWarnings}");
                foreach (var step in report.steps)
                    foreach (var m in step.messages)
                        if (m.type == LogType.Error || m.type == LogType.Exception)
                            sb.AppendLine("error: " + m.content.Split('\n')[0]);
                return ok;
            }
            catch (System.Exception e)
            {
                sb.AppendLine("result=failed");
                sb.AppendLine("exception=" + e.Message);
                return false;
            }
            finally
            {
                try
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(ReportPath));
                    File.WriteAllText(ReportPath, sb.ToString(), new UTF8Encoding(false));
                }
                catch { }
                Debug.Log("[LinuxBuild]\n" + sb);
            }
        }
    }
}
