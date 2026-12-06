using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using FocusTimeDraft;
using Forms = System.Windows.Forms;

namespace FocusTime.WinUI;

// A dedicated WinForms STA preserves the legacy modal loop, native edit control
// and message filter. XAML can open and close independently of this thread.
internal sealed class NativeDesktop : Forms.Form
{
    private sealed record HotkeyState(string Hotkey, bool HotkeyRegistered, string Error)
    {
        public bool Available => true;
        public bool HotkeyConfigurable => true;
    }

    private readonly Core core;
    private readonly KeyIndicator indicator;
    private readonly Forms.NotifyIcon tray;
    private readonly Forms.ContextMenuStrip menu;
    private readonly Icon icon;
    private readonly List<PinnedScreenshot> pins = new();
    private volatile HotkeyState hotkey = new(Options.DefaultHotkey, false, null);
    private KeyIndicatorSettings indicatorSettings;
    private SelectionOverlay selection;
    private ClipboardConfirmation confirmation;
    private Task save = Task.CompletedTask;
    private bool pending;
    private volatile bool stopping;
    private int hotkeyId;
    private readonly IntPtr owner;

    private NativeDesktop(Core core, Options options, string iconPath, Action show, Action exit)
    {
        this.core = core;
        Text = "Focus Time WinUI 3 后台";
        ShowInTaskbar = false;
        owner = Handle;
        indicator = new KeyIndicator(() => pending);
        var settings = core.Get("/api/desktop/configuration");
        indicatorSettings = ReadIndicator(settings.Field("indicator"));
        indicator.Configure(indicatorSettings);
        string requested = options.Hotkey ?? settings.Text("hotkey") ?? Options.DefaultHotkey;
        try { ChangeHotkey(requested, false); }
        catch (Exception error) { hotkey = new(requested, false, error.Message); }

        icon = new Icon(iconPath);
        menu = new Forms.ContextMenuStrip();
        menu.Items.Add("打开 Focus Time WinUI 3", null, (_, _) => show());
        menu.Items.Add("截图", null, (_, _) => BeginInvoke(() => CaptureDesktop()));
        menu.Items.Add(new Forms.ToolStripSeparator());
        menu.Items.Add("退出 Focus Time WinUI 3", null, (_, _) => exit());
        tray = new Forms.NotifyIcon { Icon = icon, Text = Options.Product, ContextMenuStrip = menu, Visible = true };
        tray.MouseClick += (_, e) => { if (e.Button == Forms.MouseButtons.Left) show(); };
    }

    public static Task<NativeDesktop> StartAsync(Core core, Options options, string iconPath, Action show, Action exit)
    {
        var ready = new TaskCompletionSource<NativeDesktop>(TaskCreationOptions.RunContinuationsAsynchronously);
        var thread = new Thread(() =>
        {
            try
            {
                // .NET 10 can apply its own WinForms DPI initialization. The
                // application manifest establishes the legacy PerMonitorV2 mode.
                using var desktop = new NativeDesktop(core, options, iconPath, show, exit);
                ready.SetResult(desktop);
                Forms.Application.Run();
            }
            catch (Exception error)
            {
                if (!ready.TrySetException(error))
                    throw;
            }
        }) { IsBackground = true, Name = "Focus Time 原生截图与托盘" };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        return ready.Task;
    }

    public object Request(Core.Request request)
    {
        if (stopping)
            throw new InvalidOperationException("Windows 桌面组件已退出");
        if (request.Url == "/api/draft/hotkey" && request.Method == "GET")
            return hotkey;
        if (request is { Method: "COPY", Url: "/api/desktop/clipboard" })
        {
            Publish(JsonSerializer.Deserialize<DraftBlock[]>(request.Body, Core.Json));
            return new { copied = true };
        }
        return Invoke(() =>
        {
            if (request.Url == "/api/draft/hotkey")
            {
                var payload = JsonSerializer.Deserialize<JsonElement>(request.Body);
                return ChangeHotkey(payload.Text("hotkey"), true);
            }
            if (request.Url == "/api/draft/key-indicator")
            {
                if (request.Method == "POST")
                {
                    var payload = JsonSerializer.Deserialize<JsonElement>(request.Body);
                    if (payload.Flag("preview"))
                    {
                        indicator.Preview();
                        return (object)new { shown = true };
                    }
                    var next = ReadIndicator(payload);
                    core.Post("/api/desktop/indicator-preference", payload);
                    indicator.Configure(next);
                    indicatorSettings = next;
                }
                return new { available = true, settings = indicatorSettings };
            }
            throw new InvalidOperationException("未找到");
        });
    }

    private static KeyIndicatorSettings ReadIndicator(JsonElement value)
    {
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined)
            return new KeyIndicatorSettings { style = "dark", position = "top-left", size = "medium" };
        var style = value.Text("style");
        var position = value.Text("position");
        var size = value.Text("size");
        if (style is not ("dark" or "light" or "green") ||
            position is not ("top-left" or "top-center" or "top-right" or "bottom-left" or "bottom-center" or "bottom-right") ||
            size is not ("small" or "medium" or "large"))
            throw new ArgumentException("锁定键提示设置无效");
        return new KeyIndicatorSettings { enabled = value.Flag("enabled"), style = style, position = position, size = size };
    }

    private HotkeyState ChangeHotkey(string text, bool persist)
    {
        var parts = (text ?? "").Split('+', StringSplitOptions.TrimEntries).Select(x => x.ToUpperInvariant()).ToArray();
        var modifiers = parts.Take(parts.Length - 1).ToHashSet();
        if (modifiers.Count != parts.Length - 1 || !modifiers.All(x => x is "CTRL" or "ALT" or "SHIFT") ||
            !(modifiers.Contains("CTRL") || modifiers.Contains("ALT")))
            throw new ArgumentException("请使用 Ctrl 或 Alt，可搭配 Shift");
        var key = parts[^1];
        uint code;
        if (key.Length == 1 && char.IsAsciiLetterOrDigit(key[0]))
            code = key[0];
        else if (key.StartsWith('F') && uint.TryParse(key.AsSpan(1), out var function) &&
            function is >= 1 and <= 24 and not 12 && key == $"F{function}")
            code = 0x6F + function;
        else
            throw new ArgumentException("主键须为 A–Z、0–9 或 F1–F24（F12 为系统保留键）");

        var titles = new[] { "Ctrl", "Alt", "Shift" }.Where(x => modifiers.Contains(x.ToUpperInvariant()));
        var canonical = string.Join("+", titles.Append(key));
        if (hotkey.Hotkey == canonical && hotkey.HotkeyRegistered)
            return hotkey;

        uint flags = 0x4000u |
            (modifiers.Contains("ALT") ? 1u : 0) | (modifiers.Contains("CTRL") ? 2u : 0) |
            (modifiers.Contains("SHIFT") ? 4u : 0);
        int next = hotkeyId == 1 ? 2 : 1;
        if (!RegisterHotKey(owner, next, flags, code))
        {
            int error = Marshal.GetLastWin32Error();
            var message = error == 1409 ? "组合键已被占用" : new Win32Exception(error).Message;
            throw new Win32Exception(error, $"截图快捷键 {canonical} 无法注册。{message}");
        }
        try
        {
            if (persist)
                core.Post("/api/desktop/hotkey-preference", canonical);
        }
        catch
        {
            UnregisterHotKey(owner, next);
            throw;
        }
        if (hotkeyId != 0)
            UnregisterHotKey(owner, hotkeyId);
        hotkeyId = next;
        return hotkey = new(canonical, true, null);
    }

    protected override void WndProc(ref Forms.Message message)
    {
        if (message.Msg == 0x0312 && hotkeyId != 0 && message.WParam.ToInt32() == hotkeyId)
            CaptureDesktop();
        base.WndProc(ref message);
    }

    private async void CaptureDesktop()
    {
        if (pending || stopping)
            return;
        pending = true;
        string failure = "截图失败。";
        try
        {
            indicator.Dismiss();
            confirmation?.Close();
            Point position;
            Rectangle workingArea;
            Task<JsonElement> result;
            var bounds = Forms.SystemInformation.VirtualScreen;
            var windows = DesktopImage.CaptureWindowBounds();
            using (var bitmap = DesktopImage.Capture(bounds))
            using (var overlay = new SelectionOverlay(bounds, bitmap, windows, CreateTag))
            {
                selection = overlay;
                _ = LoadTagsAsync(overlay);
                try
                {
                    if (overlay.ShowDialog() != Forms.DialogResult.OK)
                        return;
                }
                finally { selection = null; }

                var area = overlay.Selection;
                area.Offset(bounds.Location);
                position = area.Location;
                workingArea = Forms.Screen.FromRectangle(area).WorkingArea;
                if (overlay.Pin)
                {
                    ShowPin(overlay.RenderSelection(), position, workingArea);
                    return;
                }

                var marks = overlay.ExportAnnotations();
                var note = overlay.Note;
                var tag = overlay.TagId;
                Bitmap display = overlay.RenderSelection();
                Bitmap source = marks.Length > 0 ? overlay.RenderBaseImage() : null;
                failure = "截图保存失败。";
                result = Task.Run(() =>
                {
                    using (display)
                    using (source)
                    {
                        return core.SaveImage(new { note, tag_id = tag, marks },
                            DesktopImage.PngBytes(display), source is null ? null : DesktopImage.PngBytes(source));
                    }
                });
            }
            save = CompleteCaptureAsync(result, workingArea);
            await save;
        }
        catch (Exception error) { Warn(failure + error.Message); }
        finally { pending = false; }
    }

    private async Task CompleteCaptureAsync(Task<JsonElement> result, Rectangle workingArea)
    {
        var node = await result;
        try
        {
            await Task.Run(() =>
            {
                var blocks = new List<DraftBlock> { new()
                {
                    Image = new DraftImage { Path = node.Text("path"), WindowsPath = node.Text("windows_path") }
                } };
                if (!string.IsNullOrWhiteSpace(node.Text("note")))
                    blocks.Add(new DraftBlock { Text = node.Text("note") });
                Publish(blocks.ToArray());
            });
        }
        catch (Exception error)
        {
            Warn("截图已保存，复制到 Windows 剪贴板失败。" + error.Message);
            return;
        }
        if (!stopping)
        {
            confirmation = new ClipboardConfirmation(workingArea);
            confirmation.FormClosed += (_, _) => confirmation = null;
            confirmation.Show();
        }
    }

    private void Publish(DraftBlock[] blocks) =>
        NativeClipboard.Copy(owner, blocks, DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() + 6500);

    private async Task LoadTagsAsync(SelectionOverlay target)
    {
        try
        {
            var tags = (await core.GetAsync("/api/draft/tags")).Field("items").As<CaptureTag[]>().Reverse().ToArray();
            if (selection == target)
                target.SetTags(tags, null);
        }
        catch (Exception error)
        {
            if (selection == target)
                target.SetTags(null, error.Message);
        }
    }

    private async void CreateTag(string name)
    {
        var target = selection;
        try
        {
            var tag = (await core.PostAsync("/api/desktop/capture-tag", name)).As<CaptureTag>();
            if (selection == target)
                target?.CompleteTagCreation(tag, null);
        }
        catch (Exception error)
        {
            if (selection == target)
                target?.CompleteTagCreation(null, error.Message);
        }
    }

    private void ShowPin(Bitmap bitmap, Point position, Rectangle area)
    {
        PinnedScreenshot pin = null;
        try
        {
            pin = new PinnedScreenshot(bitmap, position);
            int right = Math.Max(area.Left, area.Right - pin.Width);
            int bottom = Math.Max(area.Top, area.Bottom - pin.Height);
            int dx = right - pin.Left >= pin.Left - area.Left ? 24 : -24;
            int dy = bottom - pin.Top >= pin.Top - area.Top ? 24 : -24;
            while (pins.Exists(other => other.Location == pin.Location))
            {
                var next = new Point(Math.Clamp(pin.Left + dx, area.Left, right),
                    Math.Clamp(pin.Top + dy, area.Top, bottom));
                if (next == pin.Location)
                    break;
                pin.Location = next;
            }
            pin.FormClosed += (_, _) => pins.Remove(pin);
            pins.Add(pin);
            pin.Show();
        }
        catch
        {
            if (pin is null) bitmap.Dispose();
            else { pins.Remove(pin); pin.Dispose(); }
            throw;
        }
    }

    public Task<JsonElement?> EditAsync(string id, string version, byte[] data, JsonElement marks) =>
        RunAsync<JsonElement?>(async () =>
        {
            if (pending || stopping)
                throw new InvalidOperationException("请先完成当前截图");
            pending = true;
            try
            {
                using var stream = new MemoryStream(data);
                using var original = new Bitmap(stream);
                var screen = Forms.Screen.FromPoint(Forms.Cursor.Position).WorkingArea;
                using var preview = SelectionOverlay.EditorPreview(original, screen, out var area);
                using var overlay = new SelectionOverlay(screen, preview, new List<Rectangle>());
                overlay.OpenEditor(area, marks, original.Size);
                selection = overlay;
                try
                {
                    if (overlay.ShowDialog() != Forms.DialogResult.OK)
                        return null;
                }
                finally { selection = null; }
                var output = overlay.ExportEditedAnnotations(original.Size);
                using var rendered = overlay.RenderEditedImage(original, output);
                var result = Task.Run(() => core.SaveImage(new { id, version, marks = output, note = "" },
                    DesktopImage.PngBytes(rendered), null));
                save = result;
                return await result;
            }
            finally { pending = false; }
        });

    private Task<T> RunAsync<T>(Func<Task<T>> work)
    {
        var completion = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
        BeginInvoke(async () =>
        {
            try { completion.SetResult(await work()); }
            catch (Exception failure) { completion.SetException(failure); }
        });
        return completion.Task;
    }

    public void StartCapture() => BeginInvoke(() => CaptureDesktop());

    public void Warn(string message)
    {
        if (!stopping)
            BeginInvoke(() => MessageBox(owner, message, "Focus Time", 0x00050030));
    }

    public async Task StopAsync()
    {
        stopping = true;
        await RunAsync(async () =>
        {
            selection?.Close();
            try { await save; }
            finally { Forms.Application.ExitThread(); }
            return true;
        });
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            if (hotkeyId != 0)
                UnregisterHotKey(owner, hotkeyId);
            tray?.Dispose();
            menu?.Dispose();
            icon?.Dispose();
            indicator?.Dispose();
            confirmation?.Close();
            foreach (var pin in pins.ToArray())
                pin.Close();
        }
        base.Dispose(disposing);
    }

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);

    [DllImport("user32.dll")]
    private static extern bool UnregisterHotKey(IntPtr window, int id);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBox(IntPtr window, string text, string caption, uint flags);
}
