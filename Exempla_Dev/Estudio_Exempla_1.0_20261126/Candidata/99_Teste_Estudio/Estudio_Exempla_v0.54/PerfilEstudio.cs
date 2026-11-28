using System;
using System.Collections.Generic;
using System.IO;
using System.Web.Script.Serialization;

static class PerfilEstudio
{
    public static string Python()
    {
        string app = AppDomain.CurrentDomain.BaseDirectory;
        string root = Path.GetFullPath(Path.Combine(app, @"..\.."));
        if (File.Exists(Path.Combine(root, @".instalacao\\pendente.json"))) throw new IOException("Recupere a instalação interrompida com instalacao.py recuperar --raiz.");
        string configured = Environment.GetEnvironmentVariable("ESTUDIO_EXEMPLA_PYTHON");
        string profile = Path.Combine(root, "perfil_estudio.json");
        if (String.IsNullOrEmpty(configured) && File.Exists(profile)) {
            var fields = new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(profile));
            object value;
            if (fields.TryGetValue("python", out value)) configured = Convert.ToString(value);
        }
        if (!String.IsNullOrWhiteSpace(configured)) {
            string exe = Path.GetFullPath(Path.Combine(root, configured));
            if (File.Exists(exe)) return exe;
            throw new FileNotFoundException("Interpretador do perfil indisponível", exe);
        }
        foreach (string exe in new [] {
            Path.Combine(root, @"runtime\python.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                         @"Python\pythoncore-3.10-64\python.exe")
        }) if (File.Exists(exe)) return exe;
        foreach (string dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator)) {
            if (!Path.IsPathRooted(dir) || dir.EndsWith(@"\Microsoft\WindowsApps", StringComparison.OrdinalIgnoreCase)) continue;
            string exe = Path.Combine(dir, "python.exe");
            if (File.Exists(exe)) return exe;
        }
        throw new FileNotFoundException("Configure python no perfil_estudio.json ou em ESTUDIO_EXEMPLA_PYTHON.");
    }
}
