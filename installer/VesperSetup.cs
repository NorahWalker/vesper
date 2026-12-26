using System;
using System.Diagnostics;
using System.IO;

namespace VesperSetup
{
    class Program
    {
        const string RepoUrl = "https://github.com/NorahWalker/vesper.git";

        static int Main(string[] args)
        {
            Console.Title = "Vesper Setup";
            Console.WriteLine("==============================================");
            Console.WriteLine("  Vesper - Windows AI Desktop Co-Pilot Setup  ");
            Console.WriteLine("==============================================");
            Console.WriteLine();

            try
            {
                string targetDir = ResolveTargetDirectory();
                Console.WriteLine("Target directory: " + targetDir);

                if (!File.Exists(Path.Combine(targetDir, "setup_vesper.py")))
                {
                    if (!HasCommand("git", "--version"))
                    {
                        Console.Error.WriteLine("ERROR: Git is required to clone Vesper. Install Git from https://git-scm.com/");
                        Pause();
                        return 1;
                    }
                    Console.WriteLine("Cloning Vesper repository...");
                    int cloneExit = Run("git", "clone \"" + RepoUrl + "\" \"" + targetDir + "\"", Directory.GetCurrentDirectory());
                    if (cloneExit != 0)
                    {
                        Console.Error.WriteLine("ERROR: Failed to clone repository. Ensure you have access to the private repo and are signed in with Git / gh.");
                        Pause();
                        return cloneExit;
                    }
                }

                string pythonCmd = FindPython();
                if (pythonCmd == null)
                {
                    Console.Error.WriteLine("ERROR: Python 3.12+ is required. Install Python from https://www.python.org/downloads/");
                    Pause();
                    return 1;
                }

                Console.WriteLine("Running setup_vesper.py (venv, dependencies, voice & ASR models)...");
                int setupExit = Run(pythonCmd, "\"" + Path.Combine(targetDir, "setup_vesper.py") + "\"", targetDir);
                if (setupExit != 0)
                {
                    Console.Error.WriteLine("Setup exited with code " + setupExit);
                    Pause();
                    return setupExit;
                }

                Console.WriteLine();
                Console.Write("Launch Vesper now? [Y/n]: ");
                string ans = (Console.ReadLine() ?? "").Trim().ToLowerInvariant();
                if (ans == "" || ans == "y" || ans == "yes")
                {
                    string cmdPath = Path.Combine(targetDir, "Start Vesper.cmd");
                    if (File.Exists(cmdPath))
                    {
                        Process.Start(new ProcessStartInfo
                        {
                            FileName = cmdPath,
                            WorkingDirectory = targetDir,
                            UseShellExecute = true
                        });
                    }
                }
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("Unexpected error: " + ex.Message);
                Pause();
                return 1;
            }
        }

        static string ResolveTargetDirectory()
        {
            string cwd = Directory.GetCurrentDirectory();
            if (File.Exists(Path.Combine(cwd, "setup_vesper.py")))
                return cwd;
            string exeDir = AppDomain.CurrentDomain.BaseDirectory;
            if (File.Exists(Path.Combine(exeDir, "setup_vesper.py")))
                return exeDir;
            return Path.Combine(cwd, "Vesper");
        }

        static string FindPython()
        {
            if (HasCommand("py", "-3.12 --version")) return "py -3.12";
            if (HasCommand("python", "--version")) return "python";
            return null;
        }

        static bool HasCommand(string exe, string args)
        {
            try
            {
                var p = Process.Start(new ProcessStartInfo
                {
                    FileName = exe,
                    Arguments = args,
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true
                });
                p.WaitForExit(4000);
                return p.ExitCode == 0;
            }
            catch { return false; }
        }

        static int Run(string command, string args, string workDir)
        {
            string file = command;
            string fullArgs = args;
            if (command.StartsWith("py "))
            {
                file = "py";
                fullArgs = command.Substring(3) + " " + args;
            }
            var p = Process.Start(new ProcessStartInfo
            {
                FileName = file,
                Arguments = fullArgs,
                WorkingDirectory = workDir,
                UseShellExecute = false
            });
            p.WaitForExit();
            return p.ExitCode;
        }

        static void Pause()
        {
            Console.WriteLine("Press Enter to exit...");
            Console.ReadLine();
        }
    }
}
