// BanVeHienVat.exe: starts the local server with Blender's Python and shows it in its own window.
// Build: C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /target:winexe /win32icon:icon.ico /r:System.Windows.Forms.dll /r:System.Drawing.dll /out:..\BanVeHienVat.exe launcher.cs
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

static class Program
{
    const string Title = "Bản vẽ hiện vật";
    static string Conf { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "BanVeHienVat"); } }

    [STAThread]
    static int Main(string[] a)
    {
        Application.EnableVisualStyles();
        if (a.Length >= 3 && a[0] == "--pick") return Pick(a[1], a[2], a.Length > 3 ? a[3] : "");
        try { return Start(a.Length > 0 && a[0] == "--url"); }
        catch (Exception e) { MessageBox.Show("Không mở được app.\n\n" + e.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error); return 1; }
    }

    static int Start(bool urlOnly)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory, server = Path.Combine(dir, "app", "server.py");
        if (!File.Exists(server)) throw new Exception("Thiếu thư mục app. Hãy giải nén đầy đủ file zip rồi mở lại.");
        string py = Python();
        if (py == null) return 1;
        var p = new Process();
        p.StartInfo = new ProcessStartInfo(py, "-X utf8 -B \"" + server + "\"") { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = Path.GetTempPath(), StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
        var err = new StringBuilder(); string url = null; var done = new ManualResetEvent(false);
        p.OutputDataReceived += (s, e) => { if (e.Data == null) done.Set(); else if (e.Data.StartsWith("READY ")) { url = e.Data.Substring(6).Trim(); done.Set(); } };
        p.ErrorDataReceived += (s, e) => { if (e.Data != null) err.AppendLine(e.Data); };
        p.Start(); p.BeginOutputReadLine(); p.BeginErrorReadLine();
        if (!done.WaitOne(90000) || url == null) { Thread.Sleep(300); throw new Exception("Phần chạy ngầm không khởi động được.\n" + err); }
        if (urlOnly) { Out(url); return 0; }
        string edge = First(new[] { Env("ProgramFiles(x86)") + @"\Microsoft\Edge\Application\msedge.exe", Env("ProgramFiles") + @"\Microsoft\Edge\Application\msedge.exe", Env("ProgramFiles") + @"\Google\Chrome\Application\chrome.exe", Env("LocalAppData") + @"\Google\Chrome\Application\chrome.exe" });
        if (edge == null) { Process.Start(url); return 0; }
        // The window may only reach this machine: everything else goes to a dead proxy address, so the browser cannot call home either.
        string prof = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BanVeHienVat", "window");
        Process.Start(new ProcessStartInfo(edge, "--app=\"" + url + "\" --user-data-dir=\"" + prof + "\" --window-size=1440,900 --no-first-run --no-default-browser-check --disable-sync --disable-background-networking --disable-component-update --disable-extensions --no-pings --proxy-server=127.0.0.1:9 --proxy-bypass-list=127.0.0.1") { UseShellExecute = false });
        return 0;
    }

    static string Env(string n) { return Environment.GetEnvironmentVariable(n) ?? ""; }
    static string First(IEnumerable<string> l) { foreach (var f in l) if (File.Exists(f)) return f; return null; }

    static string Python()
    {
        var blenders = new List<string>(); string cfg = Path.Combine(Conf, "config.json");
        if (Env("HV_BLENDER") != "") blenders.Add(Env("HV_BLENDER"));
        if (File.Exists(cfg)) { var m = Regex.Match(File.ReadAllText(cfg), "\"blender\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\""); if (m.Success) blenders.Add(Regex.Unescape(m.Groups[1].Value)); }
        blenders.Add(@"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe");
        if (Directory.Exists(@"C:\Program Files\Blender Foundation")) { var d = Directory.GetDirectories(@"C:\Program Files\Blender Foundation", "Blender *"); Array.Sort(d); Array.Reverse(d); foreach (var x in d) blenders.Add(Path.Combine(x, "blender.exe")); }
        foreach (var b in blenders) { var r = PythonOf(b); if (r != null) return r; }
        if (MessageBox.Show("Không tìm thấy Blender trên máy này. App cần Blender 5.3 để chạy.\n\nNếu đã cài ở chỗ khác, bấm OK rồi chọn file blender.exe.", Title, MessageBoxButtons.OKCancel, MessageBoxIcon.Information) != DialogResult.OK) return null;
        using (var f = new OpenFileDialog { Title = "Chọn file blender.exe", Filter = "blender.exe|blender.exe" })
        {
            if (f.ShowDialog() != DialogResult.OK) return null;
            var r = PythonOf(f.FileName); if (r == null) throw new Exception("Bản Blender này không dùng được, hãy cài Blender 5.3.");
            Directory.CreateDirectory(Conf); if (!File.Exists(cfg)) File.WriteAllText(cfg, "{\"blender\": \"" + f.FileName.Replace("\\", "\\\\") + "\"}", new UTF8Encoding(false));
            Environment.SetEnvironmentVariable("HV_BLENDER", f.FileName); return r;
        }
    }

    static string PythonOf(string blender)
    {
        if (!File.Exists(blender)) return null;
        foreach (var d in Directory.GetDirectories(Path.GetDirectoryName(blender))) { var p = Path.Combine(d, @"python\bin\python.exe"); if (File.Exists(p)) return p; }
        return null;
    }

    static void Out(string s) { var b = new UTF8Encoding(false).GetBytes(s); using (var o = Console.OpenStandardOutput()) o.Write(b, 0, b.Length); }

    // ---- file and folder pickers for the server ----
    static int Pick(string kind, string title, string start)
    {
        using (var owner = new Form { ShowInTaskbar = false, FormBorderStyle = FormBorderStyle.None, Size = new Size(1, 1), StartPosition = FormStartPosition.CenterScreen, TopMost = true, Opacity = 0 })
        {
            owner.Show(); SetForegroundWindow(owner.Handle); owner.Activate(); string r = null;
            if (kind == "folder") r = Folder(owner.Handle, title, start);
            else using (var f = new OpenFileDialog { Title = title, InitialDirectory = start, Filter = kind == "catalog" ? "File thống kê (Word, Excel)|*.docx;*.xlsx" : kind == "blender" ? "blender.exe|blender.exe" : "accoreconsole.exe|accoreconsole.exe" }) if (f.ShowDialog(owner) == DialogResult.OK) r = f.FileName;
            if (r != null) Out(r); return r == null ? 2 : 0;
        }
    }

    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)] static extern void SHCreateItemFromParsingName(string path, IntPtr ctx, [MarshalAs(UnmanagedType.LPStruct)] Guid iid, out IShellItem item);

    static string Folder(IntPtr owner, string title, string start)
    {
        var d = (IFileOpenDialog)new FileOpenDialogCom(); uint o; d.GetOptions(out o); d.SetOptions(o | 0x20 | 0x40); d.SetTitle(title);      // pick folders, file system only
        if (start != "" && Directory.Exists(start)) { IShellItem s; SHCreateItemFromParsingName(start, IntPtr.Zero, typeof(IShellItem).GUID, out s); d.SetFolder(s); }
        if (d.Show(owner) != 0) return null;
        IShellItem r; d.GetResult(out r); string p; r.GetDisplayName(0x80058000, out p); return p;
    }

    [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")] class FileOpenDialogCom { }

    [ComImport, Guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellItem { void BindToHandler(IntPtr a, ref Guid b, ref Guid c, out IntPtr d); void GetParent(out IShellItem p); void GetDisplayName(uint n, [MarshalAs(UnmanagedType.LPWStr)] out string s); void GetAttributes(uint m, out uint a); void Compare(IShellItem i, uint h, out int o); }

    [ComImport, Guid("42f85136-db7e-439c-85f1-e4075d135fc8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileOpenDialog
    {
        [PreserveSig] int Show(IntPtr owner); void SetFileTypes(uint n, IntPtr t); void SetFileTypeIndex(uint i); void GetFileTypeIndex(out uint i); void Advise(IntPtr e, out uint c); void Unadvise(uint c);
        void SetOptions(uint o); void GetOptions(out uint o); void SetDefaultFolder(IShellItem i); void SetFolder(IShellItem i); void GetFolder(out IShellItem i); void GetCurrentSelection(out IShellItem i);
        void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string n); void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string n); void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string t);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string t); void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string t); void GetResult(out IShellItem i);
    }
}
