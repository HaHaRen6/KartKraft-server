using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class KartKraftServer {
    [STAThread]
    private static void Main() {
        Application.EnableVisualStyles();
        try {
            string root = Path.GetDirectoryName(Application.ExecutablePath);
            string python = Path.Combine(root, "runtime", "pythonw.exe");
            string script = Path.Combine(root, "work", "server_launcher.py");
            if (!File.Exists(python) || !File.Exists(script))
                throw new FileNotFoundException("请保持整个独服文件夹完整，包含 runtime 和 work 目录。");
            Process.Start(new ProcessStartInfo {
                FileName = python,
                Arguments = "\"" + script + "\"",
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true
            });
        } catch (Exception error) {
            MessageBox.Show(error.Message, "KartKraft 独立服务器", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
