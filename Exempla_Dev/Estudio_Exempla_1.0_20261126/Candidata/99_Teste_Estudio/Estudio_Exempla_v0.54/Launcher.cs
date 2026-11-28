using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
[assembly: AssemblyTitle("Estúdio Exempla")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

// Own the complete server/cores/supervisor/native-worker process tree. Closing
// this job also handles unexpected launcher termination without orphaning CUDA.
sealed class ProcessJob : IDisposable {
    [StructLayout(LayoutKind.Sequential)] struct Basic {
        public long ProcessTime, JobTime;
        public uint Flags;
        public UIntPtr MinWorking, MaxWorking;
        public uint ActiveProcesses;
        public UIntPtr Affinity;
        public uint Priority, Scheduling;
    }
    [StructLayout(LayoutKind.Sequential)] struct Counters {
        public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes;
    }
    [StructLayout(LayoutKind.Sequential)] struct Extended {
        public Basic BasicInfo;
        public Counters IO;
        public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob;
    }
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateJobObject(IntPtr attributes, string name);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool SetInformationJobObject(IntPtr job, int kind, ref Extended value, uint size);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    IntPtr handle;
    public ProcessJob() {
        handle = CreateJobObject(IntPtr.Zero, null);
        if (handle == IntPtr.Zero) throw new Win32Exception();
        var info = new Extended();
        info.BasicInfo.Flags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (!SetInformationJobObject(handle, 9, ref info, (uint)Marshal.SizeOf(typeof(Extended)))) {
            int code = Marshal.GetLastWin32Error(); Dispose(); throw new Win32Exception(code);
        }
    }
    public void Assign(Process process) {
        if (!AssignProcessToJobObject(handle, process.Handle)) throw new Win32Exception();
    }
    public void Dispose() {
        IntPtr old = Interlocked.Exchange(ref handle, IntPtr.Zero);
        if (old != IntPtr.Zero) CloseHandle(old);
    }
}

static class Launcher {
    static string Python { get { return PerfilEstudio.Python(); } }
    static string Quote(string value) {
        var text = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in value) {
            if (c == '\\') { slashes++; continue; }
            if (c == '"') { text.Append('\\', slashes * 2 + 1); text.Append(c); slashes = 0; continue; }
            text.Append('\\', slashes); slashes = 0; text.Append(c);
        }
        text.Append('\\', slashes * 2); return text.Append('"').ToString();
    }
    static Thread Pump(Stream source, Stream destination, bool closeDestination) {
        var thread = new Thread(delegate() {
            byte[] buffer = new byte[4096];
            try {
                int count;
                while ((count = source.Read(buffer, 0, buffer.Length)) > 0) {
                    destination.Write(buffer, 0, count);
                    destination.Flush();
                }
            }
            catch (IOException) { }
            catch (ObjectDisposedException) { }
            finally {
                if (closeDestination) {
                    try { destination.Close(); }
                    catch (IOException) { }
                    catch (ObjectDisposedException) { }
                }
            }
        });
        thread.IsBackground = true; thread.Start(); return thread;
    }
    public static int Main(string[] args) {
        try {
            string directory = AppDomain.CurrentDomain.BaseDirectory;
            if (args.Length == 0 && !Console.IsInputRedirected) {
                Process.Start(Path.Combine(directory, "Estudio_Exempla_Painel.exe"));
                return 0;
            }
            if (!File.Exists(Python)) throw new FileNotFoundException("Python 3.10 aprovado não encontrado", Python);
            string arguments = "-B -u " + Quote(Path.Combine(directory, "estudio_v054.py"));
            foreach (string arg in args) arguments += " " + Quote(arg);
            var start = new ProcessStartInfo(Python, arguments);
            start.WorkingDirectory = directory; start.UseShellExecute = false; start.CreateNoWindow = true;
            start.RedirectStandardInput = true; start.RedirectStandardOutput = true; start.RedirectStandardError = true;
            start.EnvironmentVariables["PYTHONUTF8"] = "1";
            start.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
            using (var job = new ProcessJob()) using (var child = new Process()) {
                child.StartInfo = start; child.Start();
                try { job.Assign(child); } catch { child.Kill(); child.WaitForExit(); throw; }
                Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; job.Dispose(); };
                Thread output = Pump(child.StandardOutput.BaseStream, Console.OpenStandardOutput(), false);
                Thread error = Pump(child.StandardError.BaseStream, Console.OpenStandardError(), false);
                Pump(Console.OpenStandardInput(), child.StandardInput.BaseStream, true);
                child.WaitForExit(); output.Join(); error.Join(); return child.ExitCode;
            }
        } catch (Exception error) { Console.Error.WriteLine(error.ToString()); return 1; }
    }
}
