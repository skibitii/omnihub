// The Windows program around an app made in OmniHub: its own window, its files inside the .exe, and no web server.
// build.py turns it into omnihub/template.exe once. For every app, OmniHub (PC or phone) copies that file, puts in the icon and name, and adds the
// app as a zip at the end: zip bytes, their length (4 bytes, little endian) and "OMNIHUB1". The zip holds omnihub.json and app/...
using System; using System.Collections.Generic; using System.Diagnostics; using System.Drawing; using System.IO; using System.IO.Compression; using System.Linq;
using System.Reflection; using System.Runtime.CompilerServices; using System.Runtime.InteropServices; using System.Text; using System.Threading; using System.Threading.Tasks;
using System.Web.Script.Serialization; using System.Windows.Forms; using Microsoft.Web.WebView2.Core; using Microsoft.Web.WebView2.WinForms; using Microsoft.Win32;
[assembly: AssemblyTitle(App.Slot)] [assembly: AssemblyProduct(App.Slot)] [assembly: AssemblyVersion("1.0.0.0")]

static class App {
  public const string Slot = "OMNIHUB_APP_NAME________________________________________________", Home = "https://app.example/"; // 64 letters
  public static string Name = "App", Id, Data; public static bool Pc; public static int Width = 1100, Height = 780;
  public static readonly Dictionary<string, byte[]> Files = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);

  public static byte[] Part(string name) {
    using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name)) { if (s == null) return null; using (var m = new MemoryStream()) { s.CopyTo(m); return m.ToArray(); } }
  }
  /** Reads the app that was added to the end of this file. */
  static bool Open() {
    using (var f = File.OpenRead(Assembly.GetExecutingAssembly().Location)) {
      var end = new byte[12]; f.Seek(-12, SeekOrigin.End); f.Read(end, 0, 12);
      if (Encoding.ASCII.GetString(end, 4, 8) != "OMNIHUB1") return false;
      var zip = new byte[BitConverter.ToInt32(end, 0)]; f.Seek(-12 - zip.Length, SeekOrigin.End); for (var n = 0; n < zip.Length; ) n += f.Read(zip, n, zip.Length - n);
      using (var z = new ZipArchive(new MemoryStream(zip))) foreach (var e in z.Entries) using (var s = e.Open()) using (var m = new MemoryStream()) { s.CopyTo(m);
        if (e.FullName.StartsWith("app/")) Files[e.FullName.Substring(4)] = m.ToArray();
        else if (e.FullName == "omnihub.json") { var c = (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(Encoding.UTF8.GetString(m.ToArray()));
          Name = (string)c["name"]; Id = "OmniHubApp-" + c["id"]; Pc = (bool)c["pc"]; Width = (int)c["width"]; Height = (int)c["height"];
          Data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "OmniHub Apps", (string)c["id"]); } }
    }
    return Id != null;
  }
  [STAThread] static int Main(string[] args) {
    if (!Open()) { MessageBox.Show("This file is not complete. Get it again.", Name, MessageBoxButtons.OK, MessageBoxIcon.Error); return 1; }
    if (args.Contains("--uninstall")) return Uninstall();
    AppDomain.CurrentDomain.AssemblyResolve += (o, e) => { var b = Part(new AssemblyName(e.Name).Name + ".dll"); return b == null ? null : Assembly.Load(b); };
    Application.EnableVisualStyles();
    var at = Array.IndexOf(args, "--check"); // OmniHub opens every finished program once, out of sight, to see that it works
    var check = at >= 0 && at + 1 < args.Length ? args[at + 1] : null;
    if (check != null) return Run(check, null);
    bool first;
    using (var one = new Mutex(true, Id, out first)) using (var show = new EventWaitHandle(false, EventResetMode.AutoReset, Id + "-show")) {
      if (!first) { show.Set(); return 0; } // already open: bring that window to the front
      return Run(null, show);
    }
  }
  [MethodImpl(MethodImplOptions.NoInlining)] static int Run(string check, EventWaitHandle show) {
    var w = new Window(check);
    if (show != null) ThreadPool.RegisterWaitForSingleObject(show, (o, t) => { try { w.BeginInvoke((Action)w.ToFront); } catch (InvalidOperationException) { } }, null, -1, false);
    Application.Run(w);
    return w.Failed ? 1 : 0;
  }
  static int Uninstall() {
    if (MessageBox.Show("Remove this app and what you saved in it?", Name, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return 0;
    var self = Assembly.GetExecutingAssembly().Location; var home = Path.GetDirectoryName(self); var name = Path.GetFileNameWithoutExtension(self);
    foreach (var d in new[] { Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.Programs }) File.Delete(Path.Combine(Environment.GetFolderPath(d), name + ".lnk"));
    Registry.CurrentUser.DeleteSubKeyTree(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + Id, false);
    try { if (Directory.Exists(Data)) Directory.Delete(Data, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
    if (Path.GetFileName(Path.GetDirectoryName(home)) == "OmniHub Apps") // a running program cannot delete itself, so Windows does it a moment later
      Process.Start(new ProcessStartInfo("cmd.exe", "/d /c ping -n 3 127.0.0.1 >nul & del /q \"" + self + "\" & rmdir \"" + home + "\"") { CreateNoWindow = true, UseShellExecute = false, WorkingDirectory = Path.GetTempPath() });
    return 0;
  }
}

class Window : Form {
  static readonly Dictionary<string, string> Types = new Dictionary<string, string> { {".html","text/html; charset=utf-8"},{".htm","text/html; charset=utf-8"},{".js","text/javascript; charset=utf-8"},{".mjs","text/javascript; charset=utf-8"},
    {".css","text/css; charset=utf-8"},{".json","application/json"},{".txt","text/plain; charset=utf-8"},{".svg","image/svg+xml"},{".png","image/png"},{".jpg","image/jpeg"},{".jpeg","image/jpeg"},{".gif","image/gif"},{".webp","image/webp"},{".avif","image/avif"},
    {".ico","image/x-icon"},{".woff2","font/woff2"},{".woff","font/woff"},{".ttf","font/ttf"},{".mp3","audio/mpeg"},{".wav","audio/wav"},{".ogg","audio/ogg"},{".mp4","video/mp4"},{".webm","video/webm"},{".wasm","application/wasm"} };
  readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
  readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
  readonly string check; Rectangle before; FormWindowState state;
  public bool Failed;
  [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int what, ref int value, int size);

  public Window(string check) {
    this.check = check; Text = App.Name; BackColor = Color.FromArgb(24, 25, 28); MinimumSize = new Size(320, 320); AutoScaleMode = AutoScaleMode.None;
    try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch (ArgumentException) { }
    float k; using (var g = CreateGraphics()) k = g.DpiX / 96f;
    var area = Screen.PrimaryScreen.WorkingArea;
    ClientSize = new Size(Math.Min((int)(App.Width * k), area.Width - 40), Math.Min((int)(App.Height * k), area.Height - 60));
    StartPosition = FormStartPosition.CenterScreen;
    if (check != null) { StartPosition = FormStartPosition.Manual; Location = new Point(-20000, 0); ShowInTaskbar = false; }
    else try { // where the window was last time
      var p = File.ReadAllText(Path.Combine(App.Data, "window.txt")).Split(',').Select(int.Parse).ToArray(); var r = new Rectangle(p[0], p[1], p[2], p[3]);
      if (Screen.AllScreens.Any(s => s.WorkingArea.Contains(new Point(r.X + r.Width / 2, r.Y + 20)))) { StartPosition = FormStartPosition.Manual; Bounds = r; if (p[4] == 1) WindowState = FormWindowState.Maximized; }
    } catch (Exception) { }
    Controls.Add(view); Title(true);
    Load += async (o, e) => { try { await Start(); } catch (Exception x) { Broken(x); } };
    FormClosing += (o, e) => { if (check != null) return; var r = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
      try { File.WriteAllText(Path.Combine(App.Data, "window.txt"), string.Join(",", new[] { r.X, r.Y, r.Width, r.Height, WindowState == FormWindowState.Maximized ? 1 : 0 })); } catch (IOException) { } };
  }
  protected override bool ShowWithoutActivation { get { return check != null; } }
  void Title(bool dark) { var v = dark ? 1 : 0; if (DwmSetWindowAttribute(Handle, 20, ref v, 4) != 0) DwmSetWindowAttribute(Handle, 19, ref v, 4); }
  public void ToFront() { if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal; Show(); Activate(); }

  void Broken(Exception x) {
    Failed = true;
    if (check != null) File.WriteAllText(Path.Combine(check, "report.json"), json.Serialize(new { failed = x.Message }));
    else if (x is WebView2RuntimeNotFoundException) {
      if (MessageBox.Show("Windows is missing a part that this app needs, called WebView2. It is free and comes from Microsoft. Get it now?", App.Name, MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes) Outside("https://go.microsoft.com/fwlink/p/?LinkId=2124703");
    } else MessageBox.Show("The app could not start.\n\n" + x.Message, App.Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
    Close();
  }

  async Task Start() {
    var folder = check == null ? App.Data : Path.Combine(check, "data");
    var lib = Path.Combine(folder, "lib"); Directory.CreateDirectory(lib);
    var loader = Path.Combine(lib, "WebView2Loader.dll"); var part = App.Part("WebView2Loader.dll");
    if (!File.Exists(loader) || new FileInfo(loader).Length != part.Length) File.WriteAllBytes(loader, part);
    CoreWebView2Environment.SetLoaderDllFolderPath(lib);
    var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(folder, "window"));
    await view.EnsureCoreWebView2Async(env);
    var web = view.CoreWebView2; var s = web.Settings;
    s.AreDevToolsEnabled = false; s.IsStatusBarEnabled = false; s.AreBrowserAcceleratorKeysEnabled = false; s.AreDefaultScriptDialogsEnabled = false; s.IsSwipeNavigationEnabled = false;
    web.AddWebResourceRequestedFilter(App.Home + "*", CoreWebView2WebResourceContext.All, CoreWebView2WebResourceRequestSourceKinds.All);
    web.WebResourceRequested += (o, e) => e.Response = Serve(env, e.Request);
    web.NavigationStarting += (o, e) => { if (!Ours(e.Uri)) { e.Cancel = true; Outside(e.Uri); } };
    web.NewWindowRequested += (o, e) => { if (Ours(e.Uri) || e.Uri.StartsWith("blob:") || e.Uri == "about:blank") return; e.Handled = true; Outside(e.Uri); };
    web.ScriptDialogOpening += Dialog;
    web.ContextMenuRequested += (o, e) => { var keep = new[] { "undo", "redo", "cut", "copy", "paste", "selectAll" };
      for (var i = e.MenuItems.Count - 1; i >= 0; i--) if (!keep.Contains(e.MenuItems[i].Name)) e.MenuItems.RemoveAt(i);
      if (e.MenuItems.Count == 0) e.Handled = true; };
    web.PermissionRequested += (o, e) => { var what = new Dictionary<CoreWebView2PermissionKind, string> { { CoreWebView2PermissionKind.Camera, "your camera" }, { CoreWebView2PermissionKind.Microphone, "your microphone" }, { CoreWebView2PermissionKind.Geolocation, "your location" } }; string t;
      if (!Ours(e.Uri)) e.State = CoreWebView2PermissionState.Deny;
      else if (!what.TryGetValue(e.PermissionKind, out t)) e.State = CoreWebView2PermissionState.Allow;
      else e.State = check == null && MessageBox.Show(this, "Let " + App.Name + " use " + t + "?", App.Name, MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes ? CoreWebView2PermissionState.Allow : CoreWebView2PermissionState.Deny; };
    web.ContainsFullScreenElementChanged += (o, e) => Full(web.ContainsFullScreenElement);
    web.WindowCloseRequested += (o, e) => Close();
    if (App.Pc) { web.WebMessageReceived += Message; await web.AddScriptToExecuteOnDocumentCreatedAsync(Bridge); }
    if (check != null) await web.AddScriptToExecuteOnDocumentCreatedAsync(Watch);
    var done = new TaskCompletionSource<bool>();
    web.NavigationCompleted += (o, e) => done.TrySetResult(e.IsSuccess);
    web.Navigate(App.Home + "index.html");
    var ok = await Task.WhenAny(done.Task, Task.Delay(20000)) == done.Task && done.Task.Result;
    var light = await web.ExecuteScriptAsync("(()=>{for(const e of[document.body,document.documentElement]){const c=(getComputedStyle(e).backgroundColor.match(/[\\d.]+/g)||[]).map(Number);if(c.length>=3&&c[3]!==0)return(c[0]*3+c[1]*6+c[2])/10>140}return true})()");
    Title(light != "true");
    if (check != null) await Report(web, ok);
  }
  static bool Ours(string uri) { return uri.StartsWith(App.Home, StringComparison.OrdinalIgnoreCase); }
  void Outside(string uri) {
    Uri u; if (check != null || !Uri.TryCreate(uri, UriKind.Absolute, out u) || !new[] { "http", "https", "mailto", "tel" }.Contains(u.Scheme)) return;
    try { Process.Start(new ProcessStartInfo(u.AbsoluteUri) { UseShellExecute = true }); } catch (System.ComponentModel.Win32Exception) { }
  }
  void Full(bool on) {
    if (on) { state = WindowState; before = Bounds; WindowState = FormWindowState.Normal; FormBorderStyle = FormBorderStyle.None; Bounds = Screen.FromControl(this).Bounds; }
    else { FormBorderStyle = FormBorderStyle.Sizable; Bounds = before; WindowState = state; }
  }
  void Dialog(object o, CoreWebView2ScriptDialogOpeningEventArgs e) {
    if (check != null) { e.Accept(); return; }
    if (e.Kind == CoreWebView2ScriptDialogKind.Alert) MessageBox.Show(this, e.Message, App.Name);
    else if (e.Kind == CoreWebView2ScriptDialogKind.Prompt) { var t = Microsoft.VisualBasic.Interaction.InputBox(e.Message, App.Name, e.DefaultText); if (t != "") { e.ResultText = t; e.Accept(); } }
    else if (e.Kind == CoreWebView2ScriptDialogKind.Beforeunload) e.Accept();
    else if (MessageBox.Show(this, e.Message, App.Name, MessageBoxButtons.OKCancel) == DialogResult.OK) e.Accept();
  }
  static CoreWebView2WebResourceResponse Serve(CoreWebView2Environment env, CoreWebView2WebResourceRequest q) {
    var path = Uri.UnescapeDataString(new Uri(q.Uri).AbsolutePath).TrimStart('/'); if (path == "" || path.EndsWith("/")) path += "index.html";
    byte[] body; string type;
    if (!App.Files.TryGetValue(path, out body)) return env.CreateWebResourceResponse(new MemoryStream(), 404, "Not Found", "Content-Length: 0");
    if (!Types.TryGetValue(Path.GetExtension(path).ToLowerInvariant(), out type)) type = "application/octet-stream";
    var head = "Content-Type: " + type + "\r\nCache-Control: no-cache\r\nAccept-Ranges: bytes";
    if (q.Headers.Contains("Range")) { // sound and video ask for pieces
      var m = System.Text.RegularExpressions.Regex.Match(q.Headers.GetHeader("Range"), @"^bytes=(\d+)-(\d*)$"); long from, to;
      if (m.Success && long.TryParse(m.Groups[1].Value, out from) && from < body.Length) {
        if (!long.TryParse(m.Groups[2].Value, out to) || to >= body.Length) to = body.Length - 1;
        if (to >= from) return env.CreateWebResourceResponse(new MemoryStream(body, (int)from, (int)(to - from + 1)), 206, "Partial Content", head + "\r\nContent-Range: bytes " + from + "-" + to + "/" + body.Length);
      }
    }
    return env.CreateWebResourceResponse(new MemoryStream(body), 200, "OK", head);
  }

  // What an app that was given access to the PC can do -------------------------------------------------
  const string Bridge = @"(()=>{if(self!==top||window.pc)return;const w=chrome.webview,wait=new Map;let n=0;
w.addEventListener('message',e=>{const p=wait.get(e.data.id);if(!p)return;wait.delete(e.data.id);e.data.error==null?p[0](e.data.value):p[1](new Error(e.data.error))});
const go=(op,a)=>new Promise((y,x)=>{wait.set(++n,[y,x]);w.postMessage({id:n,op,a:a||{}})});
window.pc=Object.freeze({run:(command,o)=>go('run',{command,...o}),readText:path=>go('readText',{path}),writeText:(path,text)=>go('writeText',{path,text}),readData:path=>go('readData',{path}),
list:path=>go('list',{path}),exists:path=>go('exists',{path}),folders:()=>go('folders'),chooseFile:o=>go('chooseFile',o),chooseFolder:()=>go('chooseFolder'),open:path=>go('open',{path})})})()";

  async void Message(object o, CoreWebView2WebMessageReceivedEventArgs e) {
    if (!Ours(e.Source)) return;
    object id = null; var answer = new Dictionary<string, object>();
    try {
      var m = (Dictionary<string, object>)json.DeserializeObject(e.WebMessageAsJson); id = m["id"]; var op = (string)m["op"]; var a = (Dictionary<string, object>)m["a"];
      Func<string, string> text = k => a.ContainsKey(k) && a[k] != null ? Convert.ToString(a[k]) : "";
      if (op == "chooseFile") answer["value"] = Choose(text("save") == "True", text("name"), text("filter"));
      else if (op == "chooseFolder") using (var d = new FolderBrowserDialog()) answer["value"] = check == null && d.ShowDialog(this) == DialogResult.OK ? d.SelectedPath : null;
      else answer["value"] = await Task.Run(() => Do(op, text));
    } catch (Exception x) { answer["error"] = x.Message; }
    answer["id"] = id;
    try { if (!IsDisposed) view.CoreWebView2.PostWebMessageAsJson(json.Serialize(answer)); } catch (InvalidOperationException) { } catch (NullReferenceException) { }
  }
  string Choose(bool save, string name, string filter) {
    if (check != null) return null;
    using (FileDialog d = save ? (FileDialog)new SaveFileDialog() : new OpenFileDialog()) {
      d.FileName = name; if (filter != "") d.Filter = filter + "|" + filter + "|All files|*.*"; // for example *.png;*.jpg
      return d.ShowDialog(this) == DialogResult.OK ? d.FileName : null;
    }
  }
  static object Do(string op, Func<string, string> a) {
    var path = Environment.ExpandEnvironmentVariables(a("path"));
    switch (op) {
      case "readText": return File.ReadAllText(path);
      case "readData": return Convert.ToBase64String(File.ReadAllBytes(path));
      case "writeText": var up = Path.GetDirectoryName(Path.GetFullPath(path)); Directory.CreateDirectory(up); File.WriteAllText(path, a("text")); return true;
      case "exists": return File.Exists(path) || Directory.Exists(path);
      case "list": return new DirectoryInfo(path).GetFileSystemInfos().Select(f => new { name = f.Name, path = f.FullName, folder = f is DirectoryInfo, size = f is FileInfo ? ((FileInfo)f).Length : 0, changed = f.LastWriteTimeUtc.ToString("o") }).ToArray();
      case "folders": var sf = new Func<Environment.SpecialFolder, string>(Environment.GetFolderPath); var me = sf(Environment.SpecialFolder.UserProfile);
        return new { home = me, desktop = sf(Environment.SpecialFolder.DesktopDirectory), documents = sf(Environment.SpecialFolder.MyDocuments), pictures = sf(Environment.SpecialFolder.MyPictures), music = sf(Environment.SpecialFolder.MyMusic), videos = sf(Environment.SpecialFolder.MyVideos), downloads = Path.Combine(me, "Downloads"), app = App.Data };
      case "open": Process.Start(new ProcessStartInfo(path) { UseShellExecute = true }); return true;
      case "run": int seconds; return Shell(a("command"), int.TryParse(a("seconds"), out seconds) && seconds > 0 ? seconds : 60);
    }
    throw new ArgumentException("There is no pc." + op + ".");
  }
  static object Shell(string command, int seconds) {
    var file = Path.Combine(Path.GetTempPath(), "omnihub-" + Guid.NewGuid().ToString("N") + ".ps1");
    File.WriteAllText(file, command, new UTF8Encoding(true));
    try {
      var start = new ProcessStartInfo("powershell.exe", "-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command \"[Console]::OutputEncoding=[Text.Encoding]::UTF8; & '" + file.Replace("'", "''") + "'\"") {
        UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8, WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile) };
      using (var p = Process.Start(start)) {
        p.StandardInput.Close(); var o = p.StandardOutput.ReadToEndAsync(); var x = p.StandardError.ReadToEndAsync();
        if (!p.WaitForExit(seconds * 1000)) { p.Kill(); throw new TimeoutException("The command took longer than " + seconds + " seconds."); }
        return new { code = p.ExitCode, output = o.Result, errors = x.Result };
      }
    } finally { File.Delete(file); }
  }

  // The check after building ---------------------------------------------------------------------------
  const string Watch = @"(()=>{if(self!==top)return;const log=window.__log=[],add=(k,t)=>log.length<60&&log.push(k+': '+String(t).slice(0,600));
addEventListener('error',e=>add('error',e.message?e.message+' ('+(e.filename||'').split('/').pop()+':'+e.lineno+')':'could not load '+(e.target&&(e.target.src||e.target.href))),true);
addEventListener('unhandledrejection',e=>add('error',e.reason&&(e.reason.stack||e.reason)));
for(const k of['error','warn','log']){const f=console[k];console[k]=(...a)=>{add('console.'+k,a.map(x=>typeof x=='object'?JSON.stringify(x):x).join(' '));f.apply(console,a)}}})()";
  async Task Report(CoreWebView2 web, bool ok) {
    await Task.Delay(1500);
    var script = Path.Combine(check, "script.js");
    if (ok) {
      await web.ExecuteScriptAsync("(async()=>{let r;try{r=await(async()=>{" + (File.Exists(script) ? File.ReadAllText(script) : "") + "\n})()}catch(e){__log.push('error: your script: '+(e.stack||e))}" +
        "await new Promise(r=>setTimeout(r,300));window.__out=JSON.stringify({log:__log,result:r===undefined?null:r,title:document.title,text:document.body.innerText.slice(0,4000)})})()");
      var text = "null"; for (var i = 0; i < 100 && text == "null"; i++) { await Task.Delay(200); text = await web.ExecuteScriptAsync("window.__out||null"); }
      if (text != "null") File.WriteAllText(Path.Combine(check, "report.json"), json.Deserialize<string>(text));
      using (var f = File.Create(Path.Combine(check, "shot.png"))) await web.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, f);
    } else { Failed = true; File.WriteAllText(Path.Combine(check, "report.json"), json.Serialize(new { failed = "The first screen did not load." })); }
    Close();
  }
}
