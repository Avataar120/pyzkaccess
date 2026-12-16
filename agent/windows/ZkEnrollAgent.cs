// zkenroll-agent: lets the pyzkaccess panel (Home Assistant) enroll a fingerprint on a ZKTeco
// USB reader plugged into this PC (SLK20R, ZK9500, ZK6500, ZK8500R, Live20R...).
//
// - One file. Started from anywhere, it offers to install itself for the current Windows user
//   (no administrator rights): %LOCALAPPDATA%\Programs\zkenroll-agent, the zkenroll:// link that
//   lets the page start it, a Start menu shortcut and an entry in Windows "Apps" to uninstall it.
// - Runs as an icon next to the clock. Started by the page when needed, it quits after 10 minutes
//   without use (unless "Start with Windows" is ticked in its menu).
// - Listens on 127.0.0.1 only. A page may use the reader only once the user allowed its address
//   in a dialog of the agent itself (zkenroll://pair), so no web page can allow itself.
// - Uses the ZKFinger SDK installed with the ZKTeco driver (libzkfpcsharp.dll + libzkfp.dll in
//   System32), loaded when the agent runs: nothing from ZKTeco is needed to build or ship it.
// - One enrollment = 3 presses of the same finger merged into one ZKFinger 10 template, kept in
//   memory only and wiped once the page has it (or after 2 minutes).
//
// C# 5, .NET Framework 4.x: builds with the compiler shipped with Windows (see build.cmd).

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ZkEnroll
{
    static class Program
    {
        public const string Version = "0.3.0";

        [DllImport("kernel32.dll")]
        static extern bool FreeConsole();
        public const string Scheme = "zkenroll";
        public const string DriverUrl = "https://www.zkteco.com/en/ZKFingerSDKforWindows/ZKFinger-SDK-for-Windows";
        public static int Port = 47120;
        public static TrayApp Tray;
        public static DateTime LastActivity = DateTime.Now;
        static Mutex single;

        [STAThread]
        static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            // Built as a console program by mistake (/target:exe): drop the black window.
            FreeConsole();
            Settings.Load();
            string uri = null;
            bool uninstall = false, portable = false;
            foreach (string a in args)
            {
                if (a.StartsWith(Scheme + ":", StringComparison.OrdinalIgnoreCase)) uri = a;
                else if (a == "--uninstall") uninstall = true;
                else if (a == "--portable") portable = true;
            }
            if (uninstall) { Installer.Uninstall(); return 0; }
            if (!portable && !Installer.IsInstalledCopy()) return Installer.Install(uri);

            bool first;
            single = new Mutex(true, "Local\\zkenroll-agent", out first);
            if (!first)
            {
                // Already running: hand the link (pair...) over to it.
                if (uri != null) Local.Send("uri", uri);
                return 0;
            }
            if (!Http.Start())
            {
                Ui.Error(T.Get("port_busy", Port));
                return 1;
            }
            Tray = new TrayApp(uri);
            Application.Run(Tray);
            GC.KeepAlive(single);
            return 0;
        }

        public static void Log(string text)
        {
            Trace.WriteLine(DateTime.Now.ToString("HH:mm:ss") + "  " + text);
        }
    }

    // ------------------------------------------------------------------ texts (en / fr)
    static class T
    {
        static readonly bool Fr = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "fr";

        static readonly Dictionary<string, string[]> Texts = new Dictionary<string, string[]>
        {
            { "title", new[] { "zkenroll-agent: USB fingerprint reader", "zkenroll-agent : lecteur d'empreintes USB" } },
            { "install_ask", new[] {
                "Install zkenroll-agent on this PC?\n\n" +
                "It lets your Home Assistant page use the USB fingerprint reader plugged into this PC, to enroll fingerprints.\n\n" +
                "- Installed for your Windows account only ({0}), no administrator rights needed.\n" +
                "- It only runs when the Home Assistant page needs it, as an icon next to the clock.\n" +
                "- It never sends anything to the Internet; nothing is stored on the disk.\n\n" +
                "You can remove it at any time: Windows Settings > Apps > zkenroll-agent.",
                "Installer zkenroll-agent sur ce PC ?\n\n" +
                "Il permet à votre page Home Assistant d'utiliser le lecteur d'empreintes USB branché sur ce PC, pour enregistrer des empreintes.\n\n" +
                "- Installé pour votre compte Windows uniquement ({0}), sans droits administrateur.\n" +
                "- Il ne tourne que quand la page Home Assistant en a besoin, sous forme d'icône près de l'horloge.\n" +
                "- Il n'envoie rien sur Internet et n'enregistre aucune empreinte sur le disque.\n\n" +
                "Vous pourrez le retirer à tout moment : Paramètres Windows > Applications > zkenroll-agent." } },
            { "install_old_running", new[] { "Closing the zkenroll-agent already running...", "Fermeture du zkenroll-agent déjà lancé..." } },
            { "install_failed", new[] { "The installation failed:\n\n{0}", "L'installation a échoué :\n\n{0}" } },
            { "driver_missing", new[] {
                "One more step: the ZKTeco fingerprint driver is not installed on this PC.\n\n" +
                "Without it the reader cannot be used. To install it:\n" +
                "1. Download \"ZKFinger SDK for Windows\" from the ZKTeco page that opens now (a free ZKTeco account may be asked).\n" +
                "2. Open the .rar archive (Windows 11 opens it, otherwise use 7-Zip) and run its setup program.\n" +
                "3. Windows asks \"Do you want to allow this app to make changes?\": answer Yes.\n" +
                "4. Unplug the reader and plug it in again.\n\n" +
                "If ZKAccess is installed on this PC, the driver is usually already there: then just plug the reader in.\n\n" +
                "Open the ZKTeco download page now?",
                "Encore une étape : le pilote d'empreintes ZKTeco n'est pas installé sur ce PC.\n\n" +
                "Sans lui, le lecteur ne peut pas être utilisé. Pour l'installer :\n" +
                "1. Téléchargez « ZKFinger SDK for Windows » sur la page ZKTeco qui va s'ouvrir (un compte ZKTeco gratuit peut être demandé).\n" +
                "2. Ouvrez l'archive .rar (Windows 11 sait l'ouvrir, sinon utilisez 7-Zip) et lancez son programme d'installation.\n" +
                "3. Windows demande « Voulez-vous autoriser cette application à apporter des modifications ? » : répondez Oui.\n" +
                "4. Débranchez le lecteur puis rebranchez-le.\n\n" +
                "Si ZKAccess est installé sur ce PC, le pilote est en général déjà là : il suffit de brancher le lecteur.\n\n" +
                "Ouvrir la page de téléchargement ZKTeco maintenant ?" } },
            { "installed", new[] {
                "zkenroll-agent is installed and running (fingerprint icon next to the clock).\n\n" +
                "Go back to the Home Assistant page: it finds the agent by itself within a few seconds.",
                "zkenroll-agent est installé et lancé (icône d'empreinte près de l'horloge).\n\n" +
                "Retournez sur la page Home Assistant : elle trouve l'agent toute seule en quelques secondes." } },
            { "pair_ask", new[] {
                "A Home Assistant page asks to use your fingerprint reader:\n\n{0}\n\n" +
                "Allow it only if this is the address of YOUR Home Assistant, the page you have just opened " +
                "(compare with the address bar of your browser).\n\n" +
                "This page will then be able to enroll fingerprints with the reader of this PC.",
                "Une page Home Assistant demande à utiliser votre lecteur d'empreintes :\n\n{0}\n\n" +
                "Autorisez-la seulement si c'est l'adresse de VOTRE Home Assistant, la page que vous venez d'ouvrir " +
                "(comparez avec la barre d'adresse de votre navigateur).\n\n" +
                "Cette page pourra alors enregistrer des empreintes avec le lecteur de ce PC." } },
            { "pair_bad", new[] { "This link does not contain a valid page address:\n\n{0}", "Ce lien ne contient pas une adresse de page valide :\n\n{0}" } },
            { "paired", new[] { "{0} may now use the reader. Go back to the page.", "{0} peut maintenant utiliser le lecteur. Retournez sur la page." } },
            { "already_paired", new[] { "{0} is already allowed.", "{0} est déjà autorisée." } },
            { "port_busy", new[] { "zkenroll-agent cannot start: port {0} of this PC is used by another program.", "zkenroll-agent ne peut pas démarrer : le port {0} de ce PC est utilisé par un autre programme." } },
            { "menu_reader_ok", new[] { "Reader: {0} connected", "Lecteur : {0} branché(s)" } },
            { "menu_reader_none", new[] { "Reader: none plugged in", "Lecteur : aucun branché" } },
            { "menu_reader_busy", new[] { "Reader: enrolling a finger...", "Lecteur : enregistrement en cours..." } },
            { "menu_driver_missing", new[] { "ZKTeco driver missing: install it...", "Pilote ZKTeco absent : l'installer..." } },
            { "menu_pages", new[] { "Allowed pages", "Pages autorisées" } },
            { "menu_no_page", new[] { "(none yet)", "(aucune pour l'instant)" } },
            { "menu_remove", new[] { "Remove {0}", "Retirer {0}" } },
            { "menu_autostart", new[] { "Start with Windows", "Démarrer avec Windows" } },
            { "menu_uninstall", new[] { "Uninstall...", "Désinstaller..." } },
            { "menu_quit", new[] { "Quit", "Quitter" } },
            { "uninstall_ask", new[] {
                "Uninstall zkenroll-agent?\n\nThe Home Assistant page will no longer be able to use the USB reader of this PC. The ZKTeco driver is not removed.",
                "Désinstaller zkenroll-agent ?\n\nLa page Home Assistant ne pourra plus utiliser le lecteur USB de ce PC. Le pilote ZKTeco n'est pas retiré." } },
            { "uninstalled", new[] { "zkenroll-agent has been uninstalled.", "zkenroll-agent a été désinstallé." } },
            { "allow", new[] { "Allow", "Autoriser" } },
            { "deny", new[] { "Deny", "Refuser" } },
            { "install", new[] { "Install", "Installer" } },
            { "cancel", new[] { "Cancel", "Annuler" } },
            { "msg_place", new[] { "Place your finger on the reader", "Posez le doigt sur le lecteur" } },
            { "msg_again", new[] { "Place the same finger again", "Reposez le même doigt" } },
            { "msg_lift", new[] { "Lift your finger", "Levez le doigt" } },
            { "msg_other", new[] { "Not the same finger: lift it, then place the same finger", "Ce n'est pas le même doigt : levez-le, puis reposez le même doigt" } },
        };

        public static string Get(string key, params object[] args)
        {
            string[] v;
            string s = Texts.TryGetValue(key, out v) ? v[Fr ? 1 : 0] : key;
            return args.Length > 0 ? string.Format(s, args) : s;
        }
    }

    // ------------------------------------------------------------------- settings
    static class Settings
    {
        public static readonly List<string> Allowed = new List<string>();
        static readonly object Gate = new object();

        public static string Dir
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "zkenroll-agent"); }
        }

        static string FilePath { get { return Path.Combine(Dir, "settings.ini"); } }

        public static void Load()
        {
            lock (Gate)
            {
                Allowed.Clear();
                // settings.ini (written by the agent), then zkenroll-agent.ini next to the exe (by hand)
                Read(FilePath);
                Read(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "zkenroll-agent.ini"));
            }
        }

        static void Read(string path)
        {
            if (!File.Exists(path)) return;
            foreach (string raw in File.ReadAllLines(path))
            {
                string line = raw.Trim();
                if (line.Length == 0 || line.StartsWith("#") || line.StartsWith(";")) continue;
                int eq = line.IndexOf('=');
                if (eq < 0) continue;
                string key = line.Substring(0, eq).Trim().ToLowerInvariant();
                string value = line.Substring(eq + 1).Trim();
                int port;
                if (key == "port" && int.TryParse(value, out port)) Program.Port = port;
                else if (key == "allow_origin")
                {
                    string o = Origins.Normalize(value);
                    if (o != null && !Allowed.Contains(o)) Allowed.Add(o);
                }
            }
        }

        public static bool IsAllowed(string origin)
        {
            lock (Gate) { return origin != null && Allowed.Contains(origin); }
        }

        public static string[] AllowedList()
        {
            lock (Gate) { return Allowed.ToArray(); }
        }

        public static void Allow(string origin, bool allow)
        {
            lock (Gate)
            {
                Allowed.Remove(origin);
                if (allow) Allowed.Add(origin);
                Directory.CreateDirectory(Dir);
                List<string> lines = new List<string>();
                lines.Add("# zkenroll-agent: pages allowed to use the fingerprint reader of this PC");
                if (Program.Port != 47120) lines.Add("port=" + Program.Port);
                foreach (string o in Allowed) lines.Add("allow_origin=" + o);
                File.WriteAllLines(FilePath, lines.ToArray());
            }
        }
    }

    static class Origins
    {
        // The browser's form of a page address: scheme://host[:port], lower case, no path.
        public static string Normalize(string text)
        {
            Uri u;
            if (text == null || !Uri.TryCreate(text.Trim(), UriKind.Absolute, out u)) return null;
            if (u.Scheme != "http" && u.Scheme != "https") return null;
            if (u.AbsolutePath != "/" || u.Query.Length > 0 || u.Fragment.Length > 0 || u.UserInfo.Length > 0) return null;
            return u.GetLeftPart(UriPartial.Authority).ToLowerInvariant();
        }
    }

    // --------------------------------------------------------- install / uninstall
    static class Installer
    {
        const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\zkenroll-agent";
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        const string ClassKey = @"Software\Classes\" + Program.Scheme;

        public static string InstallDir
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "zkenroll-agent"); }
        }

        public static string ExePath { get { return Path.Combine(InstallDir, "zkenroll-agent.exe"); } }

        static string ShortcutPath
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "zkenroll-agent.lnk"); }
        }

        public static bool IsInstalledCopy()
        {
            return string.Equals(Path.GetFullPath(Application.ExecutablePath), Path.GetFullPath(ExePath), StringComparison.OrdinalIgnoreCase);
        }

        public static int Install(string uri)
        {
            if (!Ui.Ask(T.Get("install_ask", Environment.UserName), T.Get("install"), T.Get("cancel"))) return 0;
            try
            {
                // An older agent may be running from the install folder: ask it to quit first.
                if (Local.Send("quit", "")) Thread.Sleep(1500);
                Directory.CreateDirectory(InstallDir);
                File.Copy(Application.ExecutablePath, ExePath, true);
                using (RegistryKey k = Registry.CurrentUser.CreateSubKey(ClassKey))
                {
                    k.SetValue("", "URL:zkenroll-agent");
                    k.SetValue("URL Protocol", "");
                    using (RegistryKey i = k.CreateSubKey("DefaultIcon")) i.SetValue("", "\"" + ExePath + "\",0");
                    using (RegistryKey c = k.CreateSubKey(@"shell\open\command")) c.SetValue("", "\"" + ExePath + "\" \"%1\"");
                }
                using (RegistryKey k = Registry.CurrentUser.CreateSubKey(UninstallKey))
                {
                    k.SetValue("DisplayName", "zkenroll-agent");
                    k.SetValue("DisplayVersion", Program.Version);
                    k.SetValue("Publisher", "pyzkaccess");
                    k.SetValue("DisplayIcon", ExePath);
                    k.SetValue("InstallLocation", InstallDir);
                    k.SetValue("UninstallString", "\"" + ExePath + "\" --uninstall");
                    k.SetValue("URLInfoAbout", "https://github.com/Avataar120/pyzkaccess");
                    k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                    k.SetValue("EstimatedSize", (int)(new FileInfo(ExePath).Length / 1024) + 1, RegistryValueKind.DWord);
                }
                if (Autostart) Autostart = true;   // refresh the path of an older install
                Shortcut(ShortcutPath, ExePath);
            }
            catch (Exception ex)
            {
                Ui.Error(T.Get("install_failed", ex.Message));
                return 1;
            }
            Process.Start(ExePath, uri != null ? "\"" + uri + "\"" : "");
            if (!Zk.Load())
            {
                if (Ui.Ask(T.Get("driver_missing"), "OK", T.Get("cancel"))) Open(Program.DriverUrl);
            }
            Ui.Info(T.Get("installed"));
            return 0;
        }

        public static void Uninstall()
        {
            if (!Ui.Ask(T.Get("uninstall_ask"), T.Get("menu_uninstall").TrimEnd('.'), T.Get("cancel"))) return;
            if (!IsInstalledCopy() || Program.Tray == null) Local.Send("quit", "");
            try { Registry.CurrentUser.DeleteSubKeyTree(ClassKey, false); } catch (Exception) { }
            try { Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false); } catch (Exception) { }
            Autostart = false;
            try { File.Delete(ShortcutPath); } catch (Exception) { }
            try { Directory.Delete(Settings.Dir, true); } catch (Exception) { }
            Ui.Info(T.Get("uninstalled"));
            // The running exe cannot delete itself: a hidden command removes the folder once it has quit.
            ProcessStartInfo p = new ProcessStartInfo("cmd.exe",
                "/c ping 127.0.0.1 -n 4 > nul & rmdir /s /q \"" + InstallDir + "\"");
            p.CreateNoWindow = true;
            p.WindowStyle = ProcessWindowStyle.Hidden;
            p.UseShellExecute = false;
            Process.Start(p);
            if (Program.Tray != null) Program.Tray.Quit();
        }

        public static bool Autostart
        {
            get
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RunKey))
                    return k != null && k.GetValue("zkenroll-agent") != null;
            }
            set
            {
                using (RegistryKey k = Registry.CurrentUser.CreateSubKey(RunKey))
                {
                    if (value) k.SetValue("zkenroll-agent", "\"" + ExePath + "\"");
                    else k.DeleteValue("zkenroll-agent", false);
                }
            }
        }

        static void Shortcut(string link, string target)
        {
            // WScript.Shell, late bound: no COM reference needed at build time.
            try
            {
                Type t = Type.GetTypeFromProgID("WScript.Shell");
                object shell = Activator.CreateInstance(t);
                object sc = t.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { link });
                Type st = sc.GetType();
                st.InvokeMember("TargetPath", BindingFlags.SetProperty, null, sc, new object[] { target });
                st.InvokeMember("Description", BindingFlags.SetProperty, null, sc, new object[] { T.Get("title") });
                st.InvokeMember("Save", BindingFlags.InvokeMethod, null, sc, null);
            }
            catch (Exception) { }   // a missing shortcut does not prevent anything
        }

        public static void Open(string url)
        {
            try { Process.Start(url); } catch (Exception) { }
        }
    }

    // ----------------------------------------------- talking to the running agent
    static class Local
    {
        // Requests from another zkenroll-agent process (no Origin header: never a browser).
        public static bool Send(string command, string arg)
        {
            try
            {
                using (WebClient c = new WebClient())
                {
                    c.Encoding = Encoding.UTF8;
                    c.Proxy = null;
                    c.UploadString("http://127.0.0.1:" + Program.Port + "/local/" + command, arg);
                }
                return true;
            }
            catch (Exception) { return false; }
        }
    }

    // ------------------------------------------------------------------- dialogs
    static class Ui
    {
        // Dialogs open in front of the browser (TopMost owner), never behind it.
        static DialogResult Show(string text, MessageBoxButtons buttons, MessageBoxIcon icon)
        {
            using (Form owner = new Form())
            {
                owner.TopMost = true;
                owner.ShowInTaskbar = false;
                owner.StartPosition = FormStartPosition.CenterScreen;
                owner.Size = new Size(1, 1);
                owner.Opacity = 0;
                owner.Show();
                owner.Activate();
                return MessageBox.Show(owner, text, T.Get("title"), buttons, icon);
            }
        }

        public static bool Ask(string text, string yes, string no)
        {
            return Show(text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes;
        }

        public static void Info(string text) { Show(text, MessageBoxButtons.OK, MessageBoxIcon.Information); }

        public static void Error(string text) { Show(text, MessageBoxButtons.OK, MessageBoxIcon.Warning); }
    }

    // ---------------------------------------------------------------- tray icon
    sealed class TrayApp : ApplicationContext
    {
        const int IdleMinutes = 10;
        readonly NotifyIcon icon;
        readonly Control ui;
        readonly System.Windows.Forms.Timer idle;

        public TrayApp(string uri)
        {
            ui = new Control();
            ui.CreateControl();
            icon = new NotifyIcon();
            icon.Icon = MakeIcon();
            icon.Text = "zkenroll-agent " + Program.Version;
            icon.ContextMenuStrip = new ContextMenuStrip();
            icon.ContextMenuStrip.Opening += delegate { BuildMenu(); };
            icon.Visible = true;
            idle = new System.Windows.Forms.Timer();
            idle.Interval = 30000;
            idle.Tick += delegate
            {
                if (!Installer.Autostart && !Scanner.Busy && (DateTime.Now - Program.LastActivity).TotalMinutes > IdleMinutes) Quit();
            };
            idle.Start();
            if (uri != null) RunOnUi(delegate { HandleUri(uri); });
        }

        public void RunOnUi(MethodInvoker action)
        {
            ui.BeginInvoke(action);
        }

        public void HandleUri(string uri)
        {
            // zkenroll://pair?origin=https%3A%2F%2Fha.example.org  |  zkenroll://start
            string rest = uri.Substring(uri.IndexOf(':') + 1).TrimStart('/');
            int q = rest.IndexOf('?');
            string action = (q >= 0 ? rest.Substring(0, q) : rest).TrimEnd('/').ToLowerInvariant();
            string query = q >= 0 ? rest.Substring(q + 1) : "";
            Program.LastActivity = DateTime.Now;
            if (action != "pair") return;           // start: being running is enough
            string raw = null;
            foreach (string part in query.Split('&'))
            {
                if (part.StartsWith("origin=")) raw = Uri.UnescapeDataString(part.Substring(7).Replace('+', ' '));
            }
            string origin = Origins.Normalize(raw);
            if (origin == null) { Ui.Error(T.Get("pair_bad", raw ?? uri)); return; }
            if (Settings.IsAllowed(origin)) { Balloon(T.Get("already_paired", origin)); return; }
            if (Ui.Ask(T.Get("pair_ask", origin), T.Get("allow"), T.Get("deny")))
            {
                Settings.Allow(origin, true);
                Program.Log("Page allowed: " + origin);
                Balloon(T.Get("paired", origin));
            }
        }

        void Balloon(string text)
        {
            icon.ShowBalloonTip(5000, "zkenroll-agent", text, ToolTipIcon.Info);
        }

        void BuildMenu()
        {
            ToolStripItemCollection items = icon.ContextMenuStrip.Items;
            items.Clear();
            ToolStripMenuItem head = new ToolStripMenuItem("zkenroll-agent " + Program.Version);
            head.Enabled = false;
            items.Add(head);
            int readers = Scanner.Busy ? -2 : Scanner.Readers();
            if (readers == -1)
            {
                items.Add(T.Get("menu_driver_missing"), null, delegate { Installer.Open(Program.DriverUrl); });
            }
            else
            {
                ToolStripMenuItem r = new ToolStripMenuItem(readers == -2 ? T.Get("menu_reader_busy")
                    : readers > 0 ? T.Get("menu_reader_ok", readers) : T.Get("menu_reader_none"));
                r.Enabled = false;
                items.Add(r);
            }
            items.Add(new ToolStripSeparator());
            ToolStripMenuItem pages = new ToolStripMenuItem(T.Get("menu_pages"));
            string[] allowed = Settings.AllowedList();
            if (allowed.Length == 0)
            {
                ToolStripMenuItem none = new ToolStripMenuItem(T.Get("menu_no_page"));
                none.Enabled = false;
                pages.DropDownItems.Add(none);
            }
            foreach (string o in allowed)
            {
                string origin = o;
                pages.DropDownItems.Add(T.Get("menu_remove", origin), null, delegate { Settings.Allow(origin, false); });
            }
            items.Add(pages);
            ToolStripMenuItem auto = new ToolStripMenuItem(T.Get("menu_autostart"));
            auto.Checked = Installer.Autostart;
            auto.Click += delegate { Installer.Autostart = !Installer.Autostart; };
            items.Add(auto);
            items.Add(new ToolStripSeparator());
            items.Add(T.Get("menu_uninstall"), null, delegate { Installer.Uninstall(); });
            items.Add(T.Get("menu_quit"), null, delegate { Quit(); });
        }

        public void Quit()
        {
            Scanner.Cancel();
            icon.Visible = false;
            icon.Dispose();
            Http.Stop();
            ExitThread();
        }

        static Icon MakeIcon()
        {
            // A fingerprint drawn at run time: no icon file to ship.
            using (Bitmap b = new Bitmap(32, 32))
            {
                using (Graphics g = Graphics.FromImage(b))
                {
                    g.SmoothingMode = SmoothingMode.AntiAlias;
                    g.Clear(Color.Transparent);
                    using (SolidBrush bg = new SolidBrush(Color.FromArgb(15, 118, 110))) g.FillEllipse(bg, 0, 0, 31, 31);
                    using (Pen p = new Pen(Color.White, 2f))
                    {
                        for (int i = 0; i < 4; i++)
                        {
                            int r = 4 + i * 3;
                            g.DrawArc(p, 16 - r, 17 - r, 2 * r, 2 * r, 200, 140 + i * 20);
                        }
                        g.DrawLine(p, 16, 17, 16, 24);
                    }
                }
                return Icon.FromHandle(b.GetHicon());
            }
        }
    }

    // ------------------------------------------- ZKFinger SDK, loaded at run time
    static class Zk
    {
        static Type type;
        static readonly Dictionary<string, MethodInfo> Methods = new Dictionary<string, MethodInfo>();
        static readonly Type RefInt = typeof(int).MakeByRefType();

        public static string DllPath
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "libzkfpcsharp.dll"); }
        }

        // False when the ZKTeco driver / SDK is not installed.
        public static bool Load()
        {
            if (type != null) return true;
            if (!File.Exists(DllPath)) return false;
            try { type = Assembly.LoadFrom(DllPath).GetType("libzkfpcsharp.zkfp2", true); }
            catch (Exception ex) { Program.Log("ZKFinger SDK not loaded: " + ex.Message); return false; }
            return true;
        }

        static object Call(string name, Type[] types, object[] args)
        {
            MethodInfo m;
            lock (Methods)
            {
                if (!Methods.TryGetValue(name, out m))
                {
                    m = type.GetMethod(name, BindingFlags.Public | BindingFlags.Static, null, types, null);
                    if (m == null) throw new MissingMethodException("libzkfpcsharp.zkfp2", name);
                    Methods[name] = m;
                }
            }
            try { return m.Invoke(null, args); }
            catch (TargetInvocationException ex) { throw ex.InnerException ?? ex; }
        }

        public static int Init() { return (int)Call("Init", Type.EmptyTypes, null); }
        public static int Terminate() { return (int)Call("Terminate", Type.EmptyTypes, null); }
        public static int GetDeviceCount() { return (int)Call("GetDeviceCount", Type.EmptyTypes, null); }
        public static IntPtr OpenDevice(int i) { return (IntPtr)Call("OpenDevice", new[] { typeof(int) }, new object[] { i }); }
        public static int CloseDevice(IntPtr h) { return (int)Call("CloseDevice", new[] { typeof(IntPtr) }, new object[] { h }); }
        public static IntPtr DBInit() { return (IntPtr)Call("DBInit", Type.EmptyTypes, null); }
        public static int DBFree(IntPtr db) { return (int)Call("DBFree", new[] { typeof(IntPtr) }, new object[] { db }); }

        public static int DBMatch(IntPtr db, byte[] a, byte[] b)
        {
            return (int)Call("DBMatch", new[] { typeof(IntPtr), typeof(byte[]), typeof(byte[]) }, new object[] { db, a, b });
        }

        public static int GetParameters(IntPtr h, int code, byte[] value, ref int size)
        {
            object[] a = { h, code, value, size };
            int r = (int)Call("GetParameters", new[] { typeof(IntPtr), typeof(int), typeof(byte[]), RefInt }, a);
            size = (int)a[3];
            return r;
        }

        public static int AcquireFingerprint(IntPtr h, byte[] img, byte[] tpl, ref int size)
        {
            object[] a = { h, img, tpl, size };
            int r = (int)Call("AcquireFingerprint", new[] { typeof(IntPtr), typeof(byte[]), typeof(byte[]), RefInt }, a);
            size = (int)a[3];
            return r;
        }

        public static int DBMerge(IntPtr db, byte[] t1, byte[] t2, byte[] t3, byte[] reg, ref int size)
        {
            object[] a = { db, t1, t2, t3, reg, size };
            int r = (int)Call("DBMerge", new[] { typeof(IntPtr), typeof(byte[]), typeof(byte[]), typeof(byte[]), typeof(byte[]), RefInt }, a);
            size = (int)a[5];
            return r;
        }
    }

    // ------------------------------------------------------------------ enrollment
    sealed class EnrollJob
    {
        public string Id = Guid.NewGuid().ToString("N");
        public string State = "starting";   // starting, place_finger, other_finger, lift_finger, done, collected, error, cancelled, expired
        public int Step;                    // 1..Steps
        public const int Steps = 3;
        public string Code = "";            // error code
        public string Message = "";
        public byte[] Template;
        public DateTime Finished = DateTime.MaxValue;
        public volatile bool CancelRequested;

        public bool Running
        {
            get { return State == "starting" || State == "place_finger" || State == "other_finger" || State == "lift_finger"; }
        }
    }

    static class Scanner
    {
        const int StepTimeoutMs = 30000;
        const int LiftTimeoutMs = 15000;
        const int KeepTemplateSeconds = 120;
        static readonly object SdkLock = new object();
        static readonly object JobLock = new object();
        static EnrollJob current;

        public static bool Busy
        {
            get
            {
                EnrollJob j = Current;
                if (j == null) return false;
                lock (j) return j.Running;
            }
        }

        public static EnrollJob Start()
        {
            lock (JobLock)
            {
                if (current != null)
                {
                    lock (current) { if (current.Running) return null; }
                    Wipe(current);
                }
                EnrollJob job = new EnrollJob();
                current = job;
                Thread t = new Thread(delegate () { RunJob(job); });
                t.IsBackground = true;
                t.Start();
                Program.Log("Enrollment started");
                return job;
            }
        }

        public static void Cancel()
        {
            lock (JobLock) { if (current != null) current.CancelRequested = true; }
        }

        public static EnrollJob Current
        {
            get { lock (JobLock) { return current; } }
        }

        // Readers plugged in, -1 when the ZKTeco driver is missing (the reader is not opened).
        public static int Readers()
        {
            if (!Zk.Load()) return -1;
            if (!Monitor.TryEnter(SdkLock, 2000)) return -2;
            try
            {
                if (Zk.Init() != 0) return 0;
                try { return Zk.GetDeviceCount(); }
                finally { Zk.Terminate(); }
            }
            catch (Exception) { return -1; }
            finally { Monitor.Exit(SdkLock); }
        }

        public static string StatusJson(bool paired)
        {
            StringBuilder sb = new StringBuilder();
            sb.Append("{\"agent\":\"zkenroll-agent\",\"version\":").Append(Json.Str(Program.Version))
              .Append(",\"paired\":").Append(paired ? "true" : "false");
            if (paired)
            {
                bool busy = Busy;
                int readers = busy ? -2 : Readers();
                sb.Append(",\"sdk\":").Append(Json.Str(readers == -1 ? "missing" : "ok"))
                  .Append(",\"readers\":").Append(readers < 0 ? -1 : readers)
                  .Append(",\"busy\":").Append(busy ? "true" : "false");
            }
            return sb.Append("}").ToString();
        }

        public static string JobJson(EnrollJob job)
        {
            lock (job)
            {
                if (job.State == "done" && (DateTime.Now - job.Finished).TotalSeconds > KeepTemplateSeconds)
                {
                    Wipe(job);
                    job.State = "expired";
                    job.Message = "The fingerprint was not collected in time: enroll again";
                }
                StringBuilder sb = new StringBuilder();
                sb.Append("{\"id\":").Append(Json.Str(job.Id))
                  .Append(",\"state\":").Append(Json.Str(job.State))
                  .Append(",\"step\":").Append(job.Step)
                  .Append(",\"steps\":").Append(EnrollJob.Steps)
                  .Append(",\"message\":").Append(Json.Str(job.Message));
                if (job.Code.Length > 0) sb.Append(",\"code\":").Append(Json.Str(job.Code));
                if (job.State == "done" && job.Template != null)
                {
                    sb.Append(",\"template\":").Append(Json.Str(Convert.ToBase64String(job.Template)))
                      .Append(",\"size\":").Append(job.Template.Length)
                      .Append(",\"format\":").Append(Json.Str(Format(job.Template)));
                }
                sb.Append("}");
                return sb.ToString();
            }
        }

        // The page has the template: nothing stays in the agent.
        public static void Collected(EnrollJob job)
        {
            lock (job)
            {
                if (job.State != "done") return;
                Wipe(job);
                job.State = "collected";
                job.Message = "Fingerprint handed over";
            }
            Program.Log("Fingerprint handed over to the page, wiped from memory");
        }

        static string Format(byte[] t)
        {
            // ZKFinger 10 templates: 2 bytes, then a 4-character tag (SR22 from this SDK, SS21 on the readers).
            return t.Length < 6 ? "" : Encoding.ASCII.GetString(t, 2, 4);
        }

        static void Wipe(EnrollJob job)
        {
            lock (job)
            {
                if (job.Template != null) Array.Clear(job.Template, 0, job.Template.Length);
                job.Template = null;
            }
        }

        static void Set(EnrollJob job, string state, int step, string message)
        {
            lock (job) { job.State = state; job.Step = step; job.Message = message; }
            Program.LastActivity = DateTime.Now;
        }

        static void Fail(EnrollJob job, string code, string message)
        {
            lock (job)
            {
                job.State = code == "cancelled" ? "cancelled" : "error";
                job.Code = code;
                job.Message = message;
                job.Finished = DateTime.Now;
            }
            Program.Log("Enrollment ended: " + message);
        }

        static void RunJob(EnrollJob job)
        {
            if (!Zk.Load()) { Fail(job, "sdk", "ZKTeco fingerprint driver not installed"); return; }
            lock (SdkLock)
            {
                try { Enroll(job); }
                catch (Exception ex) { Fail(job, "sdk", "Fingerprint SDK: " + ex.Message); }
            }
        }

        static void Enroll(EnrollJob job)
        {
            IntPtr dev = IntPtr.Zero;
            IntPtr db = IntPtr.Zero;
            bool initialised = false;
            List<byte[]> caps = new List<byte[]>();
            try
            {
                int r = Zk.Init();
                if (r != 0) { Fail(job, "sdk", "Fingerprint SDK could not start (" + r + ")"); return; }
                initialised = true;
                if (Zk.GetDeviceCount() < 1) { Fail(job, "no_reader", "No fingerprint reader connected"); return; }
                // The SDK may need a moment after a Terminate (status check) before the reader
                // opens again: a few tries before blaming another program.
                for (int attempt = 1; attempt <= 5 && dev == IntPtr.Zero; attempt++)
                {
                    dev = Zk.OpenDevice(0);
                    if (dev == IntPtr.Zero) Thread.Sleep(400);
                }
                if (dev == IntPtr.Zero) { Fail(job, "reader_busy", "The reader cannot be opened: close ZKAccess or any other program using it"); return; }
                db = Zk.DBInit();
                if (db == IntPtr.Zero) { Fail(job, "sdk", "Fingerprint SDK: no matching cache"); return; }
                byte[] img = new byte[Param(dev, 1) * Param(dev, 2)];

                for (int step = 1; step <= EnrollJob.Steps; step++)
                {
                    Set(job, "place_finger", step, step == 1 ? T.Get("msg_place") : T.Get("msg_again"));
                    byte[] t = WaitCapture(job, dev, img);
                    if (t == null) return;
                    if (caps.Count > 0 && Zk.DBMatch(db, caps[caps.Count - 1], t) <= 0)
                    {
                        Array.Clear(t, 0, t.Length);
                        Set(job, "other_finger", step, T.Get("msg_other"));
                        if (!WaitLift(job, dev, img)) return;
                        step--;
                        continue;
                    }
                    caps.Add(t);
                    Program.Log("Press " + step + "/" + EnrollJob.Steps + " OK");
                    if (step < EnrollJob.Steps)
                    {
                        Set(job, "lift_finger", step, T.Get("msg_lift"));
                        if (!WaitLift(job, dev, img)) return;
                    }
                }

                byte[] reg = new byte[2048];
                int size = reg.Length;
                int m = Zk.DBMerge(db, caps[0], caps[1], caps[2], reg, ref size);
                if (m != 0 || size <= 0) { Fail(job, "merge", "The 3 presses could not be merged (" + m + "): enroll again"); return; }
                byte[] tpl = new byte[size];
                Buffer.BlockCopy(reg, 0, tpl, 0, size);
                Array.Clear(reg, 0, reg.Length);
                lock (job)
                {
                    job.Template = tpl;
                    job.State = "done";
                    job.Step = EnrollJob.Steps;
                    job.Message = "Fingerprint captured";
                    job.Finished = DateTime.Now;
                }
                Program.Log("Fingerprint captured (" + size + " bytes, " + Format(tpl) + ")");
            }
            finally
            {
                foreach (byte[] c in caps) Array.Clear(c, 0, c.Length);
                if (db != IntPtr.Zero) Zk.DBFree(db);
                if (dev != IntPtr.Zero) Zk.CloseDevice(dev);
                if (initialised) Zk.Terminate();
            }
        }

        static int Param(IntPtr dev, int code)
        {
            byte[] v = new byte[4];
            int size = 4;
            Zk.GetParameters(dev, code, v, ref size);
            return BitConverter.ToInt32(v, 0);
        }

        static byte[] WaitCapture(EnrollJob job, IntPtr dev, byte[] img)
        {
            DateTime until = DateTime.Now.AddMilliseconds(StepTimeoutMs);
            while (DateTime.Now < until)
            {
                if (job.CancelRequested) { Fail(job, "cancelled", "Enrollment cancelled"); return null; }
                byte[] t = new byte[2048];
                int n = t.Length;
                if (Zk.AcquireFingerprint(dev, img, t, ref n) == 0 && n > 0)
                {
                    byte[] exact = new byte[n];
                    Buffer.BlockCopy(t, 0, exact, 0, n);
                    Array.Clear(t, 0, t.Length);
                    return exact;
                }
                Thread.Sleep(150);
            }
            Fail(job, "timeout", "No finger detected");
            return null;
        }

        // The finger has left the sensor: several reads in a row without a fingerprint.
        static bool WaitLift(EnrollJob job, IntPtr dev, byte[] img)
        {
            DateTime until = DateTime.Now.AddMilliseconds(LiftTimeoutMs);
            int misses = 0;
            while (DateTime.Now < until)
            {
                if (job.CancelRequested) { Fail(job, "cancelled", "Enrollment cancelled"); return false; }
                byte[] t = new byte[2048];
                int n = t.Length;
                if (Zk.AcquireFingerprint(dev, img, t, ref n) == 0) misses = 0;
                else misses++;
                Array.Clear(t, 0, t.Length);
                if (misses >= 4) return true;
                Thread.Sleep(150);
            }
            Fail(job, "timeout", "The finger was not lifted");
            return false;
        }
    }

    // ------------------------------------------------------------------------ HTTP
    static class Http
    {
        const int MaxHeader = 16384;
        static TcpListener listener;

        public static bool Start()
        {
            try
            {
                listener = new TcpListener(IPAddress.Loopback, Program.Port);
                listener.Start();
            }
            catch (SocketException) { return false; }
            Thread t = new Thread(Accept);
            t.IsBackground = true;
            t.Start();
            Program.Log("Listening on http://127.0.0.1:" + Program.Port + "/");
            return true;
        }

        public static void Stop()
        {
            try { listener.Stop(); } catch (Exception) { }
        }

        static void Accept()
        {
            while (true)
            {
                TcpClient client;
                try { client = listener.AcceptTcpClient(); }
                catch (Exception) { return; }
                ThreadPool.QueueUserWorkItem(delegate { Handle(client); });
            }
        }

        static void Handle(TcpClient client)
        {
            using (client)
            {
                try
                {
                    client.ReceiveTimeout = 10000;
                    client.SendTimeout = 10000;
                    NetworkStream stream = client.GetStream();
                    string head = ReadHead(stream);
                    if (head == null) return;
                    string[] lines = head.Split(new[] { "\r\n" }, StringSplitOptions.None);
                    string[] first = lines[0].Split(' ');
                    if (first.Length < 2) return;
                    string method = first[0].ToUpperInvariant();
                    string path = first[1];
                    int q = path.IndexOf('?');
                    if (q >= 0) path = path.Substring(0, q);
                    Dictionary<string, string> headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                    for (int i = 1; i < lines.Length; i++)
                    {
                        int c = lines[i].IndexOf(':');
                        if (c > 0) headers[lines[i].Substring(0, c).Trim()] = lines[i].Substring(c + 1).Trim();
                    }
                    string body = ReadBody(stream, headers);
                    Route(stream, method, path, headers, body);
                }
                catch (IOException) { }
                catch (Exception ex) { Program.Log("Request failed: " + ex.Message); }
            }
        }

        static void Route(Stream s, string method, string path, Dictionary<string, string> h, string body)
        {
            // Host check: blocks DNS rebinding (a remote page posing as 127.0.0.1).
            string host;
            h.TryGetValue("Host", out host);
            if (host != "127.0.0.1:" + Program.Port && host != "localhost:" + Program.Port)
            {
                Send(s, 403, "text/plain", "Forbidden host", null, false);
                return;
            }
            string origin;
            h.TryGetValue("Origin", out origin);

            // Another zkenroll-agent process (never a browser: browsers always send an Origin).
            if (origin == null && method == "POST" && path.StartsWith("/local/"))
            {
                Send(s, 200, "text/plain", "ok", null, false);
                TrayApp tray = Program.Tray;
                if (tray == null) return;
                if (path == "/local/quit") tray.RunOnUi(delegate { tray.Quit(); });
                else if (path == "/local/uri") tray.RunOnUi(delegate { tray.HandleUri(body); });
                return;
            }

            bool self = origin == null || origin == "http://127.0.0.1:" + Program.Port || origin == "http://localhost:" + Program.Port;
            bool paired = !self && Settings.IsAllowed(origin);
            string cors = self ? null : origin;

            // Any page may ask whether the agent is there and whether it is allowed (nothing more):
            // the panel uses it to guide the user through installing and pairing.
            if (method == "OPTIONS") { Send(s, 204, null, null, cors, true); return; }
            if (method == "GET" && path == "/status")
            {
                if (paired || self) Program.LastActivity = DateTime.Now;
                Send(s, 200, "application/json", Scanner.StatusJson(paired || self), cors, false);
                return;
            }
            if (!self && !paired)
            {
                Send(s, 403, "application/json", "{\"error\":\"not_paired\"}", cors, false);
                return;
            }
            Program.LastActivity = DateTime.Now;
            if (method == "GET" && path == "/")
            {
                if (!self) { Send(s, 404, "text/plain", "Not found", cors, false); return; }
                Send(s, 200, "text/html; charset=utf-8", TestPage.Html, null, false);
                return;
            }
            if (method == "POST" && path == "/enroll")
            {
                EnrollJob job = Scanner.Start();
                if (job == null) Send(s, 409, "application/json", "{\"error\":\"busy\"}", cors, false);
                else Send(s, 200, "application/json", Scanner.JobJson(job), cors, false);
                return;
            }
            if (method == "GET" && path == "/enroll")
            {
                EnrollJob job = Scanner.Current;
                if (job == null) Send(s, 404, "application/json", "{\"error\":\"no_enrollment\"}", cors, false);
                else Send(s, 200, "application/json", Scanner.JobJson(job), cors, false);
                return;
            }
            if (method == "POST" && path == "/enroll/collected")
            {
                EnrollJob job = Scanner.Current;
                if (job != null) Scanner.Collected(job);
                Send(s, 200, "application/json", "{}", cors, false);
                return;
            }
            if (method == "POST" && path == "/enroll/cancel")
            {
                Scanner.Cancel();
                Send(s, 200, "application/json", "{}", cors, false);
                return;
            }
            Send(s, 404, "application/json", "{\"error\":\"not_found\"}", cors, false);
        }

        static string ReadHead(Stream s)
        {
            MemoryStream buf = new MemoryStream();
            int matched = 0;
            byte[] end = { 13, 10, 13, 10 };
            while (buf.Length < MaxHeader)
            {
                int b = s.ReadByte();
                if (b < 0) return null;
                buf.WriteByte((byte)b);
                matched = b == end[matched] ? matched + 1 : (b == 13 ? 1 : 0);
                if (matched == 4) return Encoding.ASCII.GetString(buf.ToArray(), 0, (int)buf.Length - 4);
            }
            return null;
        }

        static string ReadBody(Stream s, Dictionary<string, string> h)
        {
            string len;
            int n;
            if (!h.TryGetValue("Content-Length", out len) || !int.TryParse(len, out n) || n <= 0) return "";
            n = Math.Min(n, 65536);
            byte[] data = new byte[n];
            int read = 0;
            while (read < n)
            {
                int r = s.Read(data, read, n - read);
                if (r <= 0) break;
                read += r;
            }
            return Encoding.UTF8.GetString(data, 0, read);
        }

        static void Send(Stream s, int code, string type, string body, string corsOrigin, bool preflight)
        {
            byte[] data = body == null ? new byte[0] : Encoding.UTF8.GetBytes(body);
            StringBuilder sb = new StringBuilder();
            sb.Append("HTTP/1.1 ").Append(code).Append(' ').Append(Reason(code)).Append("\r\n");
            if (type != null) sb.Append("Content-Type: ").Append(type).Append("\r\n");
            sb.Append("Content-Length: ").Append(data.Length).Append("\r\n");
            sb.Append("Cache-Control: no-store\r\nConnection: close\r\nX-Content-Type-Options: nosniff\r\n");
            if (corsOrigin != null)
            {
                sb.Append("Access-Control-Allow-Origin: ").Append(corsOrigin).Append("\r\nVary: Origin\r\n");
                if (preflight)
                    sb.Append("Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n")
                      .Append("Access-Control-Allow-Headers: Content-Type\r\n")
                      .Append("Access-Control-Allow-Private-Network: true\r\n")
                      .Append("Access-Control-Max-Age: 600\r\n");
            }
            sb.Append("\r\n");
            byte[] head = Encoding.ASCII.GetBytes(sb.ToString());
            s.Write(head, 0, head.Length);
            s.Write(data, 0, data.Length);
            s.Flush();
        }

        static string Reason(int code)
        {
            switch (code)
            {
                case 200: return "OK";
                case 204: return "No Content";
                case 403: return "Forbidden";
                case 404: return "Not Found";
                case 409: return "Conflict";
                default: return "Error";
            }
        }
    }

    static class Json
    {
        public static string Str(string v)
        {
            if (v == null) return "null";
            StringBuilder sb = new StringBuilder("\"");
            foreach (char c in v)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20 || c == '<' || c == '>') sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            return sb.Append('"').ToString();
        }
    }

    static class TestPage
    {
        // Diagnostics page of the agent itself: http://127.0.0.1:47120/
        public const string Html = @"<!DOCTYPE html>
<html lang=""en""><head><meta charset=""utf-8""><title>zkenroll-agent test</title>
<style>
body{font-family:system-ui,sans-serif;max-width:560px;margin:40px auto;padding:0 16px;color:#1c1c1c}
button{font-size:16px;padding:8px 18px;margin-right:8px}
#msg{font-size:20px;margin:24px 0 8px}
.steps span{display:inline-block;width:28px;height:28px;border-radius:50%;background:#ddd;margin-right:6px}
.steps span.on{background:#2e7d32}
</style></head><body>
<h1>zkenroll-agent</h1>
<p id=""status"">Checking the reader...</p>
<button id=""go"">Test the reader (3 presses)</button><button id=""stop"">Cancel</button>
<div id=""msg""></div>
<div class=""steps""><span></span><span></span><span></span></div>
<p id=""out""></p>
<script>
const $ = id => document.getElementById(id);
let timer = null;
async function status(){
  const s = await (await fetch('/status')).json();
  $('status').textContent = 'Agent ' + s.version + ' - driver: ' + s.sdk + ' - readers: ' + (s.readers < 0 ? '?' : s.readers) + (s.busy ? ' - busy' : '');
}
function show(j){
  $('msg').textContent = j.message || j.state;
  document.querySelectorAll('.steps span').forEach((e,i) => e.classList.toggle('on',
    i < (j.state === 'done' ? 3 : (j.state === 'lift_finger' ? j.step : j.step - 1))));
}
async function poll(){
  const j = await (await fetch('/enroll')).json();
  show(j);
  if (j.state === 'done'){
    $('out').textContent = 'OK: template of ' + j.size + ' bytes (' + j.format + '), not kept.';
    await fetch('/enroll/collected', {method: 'POST'});
  }
  if (!['starting','place_finger','other_finger','lift_finger'].includes(j.state)) { clearInterval(timer); timer = null; status(); }
}
$('go').onclick = async () => {
  $('out').textContent = '';
  const r = await fetch('/enroll', {method: 'POST'});
  if (r.status === 409) { $('msg').textContent = 'An enrollment is already running'; return; }
  show(await r.json());
  if (!timer) timer = setInterval(poll, 300);
};
$('stop').onclick = () => fetch('/enroll/cancel', {method: 'POST'});
status();
</script></body></html>";
    }
}
