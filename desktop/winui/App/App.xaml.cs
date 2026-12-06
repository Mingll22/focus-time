using System;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.Win32;
using Forms = System.Windows.Forms;

namespace FocusTime.WinUI;

internal sealed class Options
{
    public const string DefaultHotkey = "Ctrl+Alt+Shift+F9";
    public const string Product = "Focus Time WinUI 3";
    public const string Id = "com.mingll.focus-time.winui";
    public static string DefaultRoot =>
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), Id);

    public string Root { get; private set; } = DefaultRoot;
    public string Import { get; private set; }
    public string Hotkey { get; private set; }
    public ushort Port { get; private set; } = 18766;
    public bool Background { get; private set; }
    public bool Isolated { get; private set; }
    public bool NoCollection { get; private set; }

    public static Options Read(string[] args)
    {
        var options = new Options();
        for (int i = 0; i < args.Length; i++)
        {
            var option = args[i];
            string Next() => ++i < args.Length ? args[i] : throw new ArgumentException(option + " 缺少值");
            switch (option)
            {
                case "--data-dir": options.Root = Path.GetFullPath(Next()); options.Isolated = true; break;
                case "--import-legacy": options.Import = Path.GetFullPath(Next()); break;
                case "--hotkey": options.Hotkey = Next(); break;
                case "--port":
                    if (!ushort.TryParse(Next(), out var port) || port == 0)
                        throw new ArgumentException("端口须在 1–65535 范围内");
                    options.Port = port;
                    break;
                case "--background": options.Background = true; break;
                case "--no-focus-collector": options.NoCollection = true; break;
                default: throw new ArgumentException("无法识别的启动参数：" + option);
            }
        }
        return options;
    }
}

public sealed partial class App : Application
{
    internal static App Instance { get; private set; }
    private static readonly string IconPath = Path.Combine(AppContext.BaseDirectory, "Assets", "FocusTime.ico");
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";

    private Options options;
    private Core core;
    private volatile NativeDesktop desktop;
    private DispatcherQueue dispatcher;
    private MainWindow window;
    private Mutex ownership;
    private EventWaitHandle activate;
    private RegisteredWaitHandle activationWait;
    private bool closing;
    private JsonElement appearance;

    public App()
    {
        Instance = this;
        InitializeComponent();
        DispatcherShutdownMode = DispatcherShutdownMode.OnExplicitShutdown;
    }

    protected override async void OnLaunched(LaunchActivatedEventArgs e)
    {
        dispatcher = DispatcherQueue.GetForCurrentThread();
        try
        {
            var args = Environment.GetCommandLineArgs().Skip(1).ToArray();
            if (args.FirstOrDefault() is "--backup" or "--export-events" or "--replay")
            {
                await Task.Run(() => Core.Manage(args));
                Exit();
                return;
            }
            options = Options.Read(args);
            SetCurrentProcessExplicitAppUserModelID(Options.Id);

            var key = "Local\\FocusTimeWinUI." + Convert.ToHexString(
                SHA256.HashData(Encoding.UTF8.GetBytes(Path.TrimEndingDirectorySeparator(options.Root).ToUpperInvariant())));
            activate = new EventWaitHandle(false, EventResetMode.AutoReset, key + ".Activate");
            ownership = new Mutex(true, key, out bool owner);
            if (!owner)
            {
                if (!options.Background)
                    activate.Set();
                ownership.Dispose();
                activate.Dispose();
                Exit();
                return;
            }

            core = await Task.Run(() => new Core(options));
            appearance = await core.GetAsync("/api/desktop/appearance");
            desktop = await NativeDesktop.StartAsync(core, options, IconPath,
                () => dispatcher.TryEnqueue(ShowWindow),
                () => dispatcher.TryEnqueue(Shutdown));
            activationWait = ThreadPool.RegisterWaitForSingleObject(activate,
                (_, _) => dispatcher.TryEnqueue(ShowWindow), null, Timeout.Infinite, false);

            if (!options.Isolated && RegisterApplicationRestart("--background", 0xC) < 0)
                Log("Windows 应用恢复注册失败");
            if (!options.Background)
                ShowWindow();
            if (core.NetworkError is not null)
                desktop.Warn(core.NetworkError);
        }
        catch (Exception error)
        {
            Log(error.ToString());
            Forms.MessageBox.Show(error.Message, Options.Product);
            Shutdown();
        }
    }

    private void ShowWindow()
    {
        if (closing || desktop is null)
            return;
        if (window is null)
        {
            window = new MainWindow(core, desktop, appearance, SaveAppearanceAsync);
            window.AppWindow.SetIcon(IconPath);
            window.Closed += (_, _) => window = null;
        }
        if (window.AppWindow.Presenter is OverlappedPresenter { State: OverlappedPresenterState.Minimized } presenter)
            presenter.Restore();
        window.Activate();
    }

    private async Task SaveAppearanceAsync(object value) =>
        appearance = await core.PostAsync("/api/desktop/appearance", value);

    internal object DesktopRequest(Core.Request request)
    {
        if (request.Method == "POST" && request.Url == "/api/stop")
        {
            dispatcher.TryEnqueue(Shutdown);
            return new { stopped = true };
        }
        if (desktop is null)
            throw new InvalidOperationException("Windows 桌面组件尚未就绪");
        return desktop.Request(request);
    }

    private async void Shutdown()
    {
        if (closing)
            return;
        closing = true;
        activationWait?.Unregister(null);
        try
        {
            if (window is not null)
                await window.FlushAsync();
            window?.Close();
            if (desktop is not null)
                await desktop.StopAsync();
        }
        catch (Exception error) { Log(error.ToString()); }
        finally
        {
            desktop = null;
            if (core is not null)
                await Task.Run(core.Dispose);
            ownership?.Dispose();
            activate?.Dispose();
            Exit();
        }
    }

    internal static bool Startup(bool? enabled = null)
    {
        using var key = Registry.CurrentUser.OpenSubKey(RunKey, enabled.HasValue);
        if (key is null)
            throw new InvalidOperationException("无法读取 Windows 登录自启设置");
        if (enabled == true)
            key.SetValue(Options.Id, $"\"{Environment.ProcessPath}\" --background");
        else if (enabled == false)
            key.DeleteValue(Options.Id, false);
        return key.GetValue(Options.Id) is not null;
    }

    private void Log(string message)
    {
        if (core is not null)
            File.AppendAllText(Path.Combine(core.Root, "desktop.log"), $"[{DateTimeOffset.Now:O}] {message}\n");
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern int RegisterApplicationRestart(string arguments, int flags);
}
