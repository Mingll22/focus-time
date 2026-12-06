using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;
using Windows.System;

namespace FocusTime.WinUI;

public sealed partial class MainWindow
{
    private int settingsGeneration;

    private async void SettingsSelection(object sender, SelectionChangedEventArgs args)
    {
        if (ready && page == "settings") await Guard(ShowSettingsAsync);
    }

    private async Task ShowSettingsAsync()
    {
        if (SettingsNav.SelectedIndex < 0)
            SettingsNav.SelectedIndex = 0;
        string section = (SettingsNav.SelectedItem as ListViewItem)?.Tag as string ?? "focus";
        int request = ++settingsGeneration;
        SettingsRows.Children.Clear();
        SettingsRows.Children.Add(new TextBlock
        {
            Text = (SettingsNav.SelectedItem as ListViewItem)?.Content?.ToString() ?? "专注",
            Style = (Style)Application.Current.Resources["PanelHeading"],
            Margin = new Thickness(0, 6, 0, 8)
        });
        switch (section)
        {
            case "focus":
                var status = await core.GetAsync("/api/status");
                if (SettingsCurrent(request)) BuildFocus(status.Field("settings"));
                break;
            case "appearance":
                BuildAppearance();
                break;
            case "keyboard":
                var shortcut = core.GetAsync("/api/draft/hotkey");
                var indicator = core.GetAsync("/api/draft/key-indicator");
                await Task.WhenAll(shortcut, indicator);
                if (SettingsCurrent(request)) BuildKeyboard(shortcut.Result, indicator.Result.Field("settings"));
                break;
            case "desktop":
                var browser = core.GetAsync("/api/desktop/browser");
                var config = core.GetAsync("/api/desktop/configuration");
                await Task.WhenAll(browser, config);
                if (SettingsCurrent(request)) BuildDesktop(browser.Result, config.Result.Flag("isolated"));
                break;
            case "mcp":
                var mcp = await core.GetAsync("/api/draft/mcp");
                if (SettingsCurrent(request)) BuildMcp(mcp);
                break;
            case "data":
                BuildData();
                break;
        }
    }

    private bool SettingsCurrent(int request) => !closed && page == "settings" && settingsGeneration == request;

    private void Row(string label, FrameworkElement control, string description = null)
    {
        var content = new Grid { ColumnSpacing = 18, Padding = new Thickness(0, 6, 0, 12),
            BorderBrush = ResourceBrush("LineBrush"), BorderThickness = new Thickness(0, 0, 0, 1) };
        content.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        content.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var titles = new StackPanel { Spacing = 5, VerticalAlignment = VerticalAlignment.Center };
        titles.Children.Add(new TextBlock { Text = label, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, TextWrapping = TextWrapping.Wrap });
        if (description is not null)
            titles.Children.Add(new TextBlock { Text = description, FontSize = 12, Foreground = ResourceBrush("MutedBrush"), TextWrapping = TextWrapping.Wrap });
        content.Children.Add(titles);
        control.VerticalAlignment = VerticalAlignment.Center;
        if (string.IsNullOrEmpty(AutomationProperties.GetName(control))) AutomationProperties.SetName(control, label);
        Grid.SetColumn(control, 1);
        content.Children.Add(control);
        SettingsRows.Children.Add(content);
    }

    private static ComboBox Choice(string label, params (string Label, string Value)[] values)
    {
        var choice = new ComboBox { MinWidth = 145 };
        AutomationProperties.SetName(choice, label);
        foreach (var item in values)
            choice.Items.Add(new ComboBoxItem { Content = item.Label, Tag = item.Value });
        choice.SelectedIndex = values.Length > 0 ? 0 : -1;
        return choice;
    }

    private static void SelectChoice(ComboBox control, string value)
    {
        if (control.Items.OfType<ComboBoxItem>().FirstOrDefault(item => (string)item.Tag == value) is { } choice)
            control.SelectedItem = choice;
    }

    private static Button ActionButton(string name, RoutedEventHandler click)
    {
        var button = new Button { Content = name };
        button.Click += click;
        return button;
    }

    private void BuildFocus(JsonElement value)
    {
        var idle = new NumberBox { Value = value.Number("idle_minutes"), Minimum = 1, Maximum = 60,
            SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Compact, Width = 110 };
        var goal = new NumberBox { Value = value.Number("daily_goal_minutes"), Minimum = 1, Maximum = 1440,
            SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Compact, Width = 110 };
        Row("离开判定（分钟）", idle, "低于阈值的短暂停顿计入同一段专注。");
        Row("每日目标（分钟）", goal);
        var save = ActionButton("应用", async (_, _) => await Guard(async () =>
        {
            if (double.IsNaN(idle.Value) || double.IsNaN(goal.Value) || idle.Value % 1 != 0 || goal.Value % 1 != 0)
                throw new ArgumentException("请输入完整的分钟数");
            var settings = await core.PostAsync("/api/settings", new { idle_minutes = (int)idle.Value, daily_goal_minutes = (int)goal.Value });
            goalMinutes = settings.Number("daily_goal_minutes");
            Notify("已应用到后续采集");
        }));
        save.HorizontalAlignment = HorizontalAlignment.Right;
        SettingsRows.Children.Add(save);
    }

    private void BuildAppearance()
    {
        var appearance = Choice("主题", ("跟随系统", "system"), ("浅色", "light"), ("深色", "dark"));
        SelectChoice(appearance, theme);
        Row("主题", appearance);
        appearance.SelectionChanged += async (_, _) => await Guard(async () =>
        {
            theme = SelectedTag(appearance, "system");
            ApplyAppearance();
            await PersistAppearanceAsync();
        });
        var style = Choice("配色", ("柔和", "soft"), ("清亮", "clear"));
        SelectChoice(style, palette);
        Row("配色", style);
        style.SelectionChanged += async (_, _) => await Guard(async () =>
        {
            palette = SelectedTag(style, "soft");
            ApplyAppearance();
            await PersistAppearanceAsync();
        });
        var clock = Switch(twelveHour);
        Row("12 小时制", clock);
        clock.Toggled += async (_, _) => await Guard(async () =>
        {
            twelveHour = clock.IsOn;
            await PersistAppearanceAsync();
        });
        var motion = Switch(reduceMotion);
        Row("减少动效", motion);
        motion.Toggled += async (_, _) => await Guard(async () =>
        {
            reduceMotion = motion.IsOn;
            await PersistAppearanceAsync();
        });
        var translucency = Switch(solidPanels);
        Row("减少透明度", translucency);
        translucency.Toggled += async (_, _) => await Guard(async () =>
        {
            solidPanels = translucency.IsOn;
            ApplyAppearance();
            await PersistAppearanceAsync();
        });
    }

    private static ToggleSwitch Switch(bool value) => new()
    {
        IsOn = value, OnContent = "开", OffContent = "关", MinWidth = 78
    };

    private Task PersistAppearanceAsync() => saveAppearance(new
    {
        theme, palette, twelve_hour = twelveHour, reduce_motion = reduceMotion,
        solid_panels = solidPanels, trend_style = trendStyle, hours_style = hoursStyle
    });

    private void BuildKeyboard(JsonElement hotkey, JsonElement indicator)
    {
        string shown = hotkey.Flag("hotkey_registered") ? hotkey.Text("hotkey") : "无";
        var button = new Button { Content = shown, MinWidth = 166 };
        bool record = false;
        button.Click += (_, _) => { record = true; button.Content = "请按组合键"; button.Focus(FocusState.Programmatic); };
        button.LostFocus += (_, _) => { record = false; button.Content = shown; };
        button.KeyDown += async (_, args) =>
        {
            if (!record || args.Key is VirtualKey.Control or VirtualKey.Shift or VirtualKey.Menu) return;
            args.Handled = true;
            record = false;
            button.Content = shown;
            if (args.Key == VirtualKey.Escape) return;
            string controls = Modifier(VirtualKey.Control) ? "Ctrl+" : "";
            controls += Modifier(VirtualKey.Menu) ? "Alt+" : "";
            controls += Modifier(VirtualKey.Shift) ? "Shift+" : "";
            int code = (int)args.Key;
            string key = code is >= 48 and <= 57 ? ((char)code).ToString() : args.Key.ToString();
            await Guard(async () =>
            {
                var status = await core.PostAsync("/api/draft/hotkey", new { hotkey = controls + key });
                shown = status.Text("hotkey");
                button.Content = shown;
                Notify("截图快捷键已注册");
            });
        };
        Row("截图快捷键", button, hotkey.Text("error") ?? "点击后按下组合键，立即注册。");

        var toggle = Switch(indicator.Flag("enabled"));
        var style = Choice("样式", ("深色", "dark"), ("浅色", "light"), ("绿色", "green"));
        var position = Choice("位置", ("左上", "top-left"), ("上方居中", "top-center"), ("右上", "top-right"),
            ("左下", "bottom-left"), ("下方居中", "bottom-center"), ("右下", "bottom-right"));
        var size = Choice("大小", ("小", "small"), ("中", "medium"), ("大", "large"));
        SelectChoice(style, indicator.Text("style") ?? "dark");
        SelectChoice(position, indicator.Text("position") ?? "top-left");
        SelectChoice(size, indicator.Text("size") ?? "medium");
        async Task Apply() => await core.PostAsync("/api/draft/key-indicator", new
        {
            enabled = toggle.IsOn, style = SelectedTag(style, "dark"), position = SelectedTag(position, "top-left"),
            size = SelectedTag(size, "medium")
        });
        toggle.Toggled += async (_, _) => await Guard(Apply);
        style.SelectionChanged += async (_, _) => await Guard(Apply);
        position.SelectionChanged += async (_, _) => await Guard(Apply);
        size.SelectionChanged += async (_, _) => await Guard(Apply);
        Row("锁定键提示", toggle, "切换 Caps Lock、Num Lock 或 Scroll Lock 时显示当前状态。");
        Row("样式", style);
        Row("位置", position);
        Row("大小", size);
        Row("当前样式", ActionButton("预览提示", async (_, _) =>
            await Guard(async () => await core.PostAsync("/api/draft/key-indicator", new { preview = true }))));
    }

    private static bool Modifier(VirtualKey key) =>
        (InputKeyboardSource.GetKeyStateForCurrentThread(key) & Windows.UI.Core.CoreVirtualKeyStates.Down) != 0;

    private void BuildDesktop(JsonElement browser, bool isolated)
    {
        var startup = Switch(!isolated && App.Startup());
        startup.IsEnabled = !isolated;
        Row("登录时启动", startup, isolated ? "独立数据目录的验收实例" : "登录后在托盘运行 Focus Time WinUI 3。");
        startup.Toggled += (_, _) =>
        {
            try { App.Startup(startup.IsOn); }
            catch (Exception error) { Notify(error.Message, InfoBarSeverity.Error); }
        };
        var web = Switch(browser.Flag("enabled"));
        Row("外部浏览器访问", web, browser.Text("url"));
        web.Toggled += async (_, _) => await Guard(async () =>
        {
            try { await core.PostAsync("/api/desktop/browser", new { enabled = web.IsOn }); }
            finally { if (!closed && page == "settings") await ShowSettingsAsync(); }
        });
        if (browser.Flag("enabled"))
            Row("浏览器入口", ActionButton("打开", (_, _) => OpenUri(browser.Text("url"))));
        Row("本机数据", ActionButton("打开目录", (_, _) => OpenUri(core.Root)));
        Row("后台进程", ActionButton("退出 Focus Time", (_, _) => core.Post("/api/stop", new { })));
    }

    private void BuildMcp(JsonElement info)
    {
        var enable = Switch(info.Flag("enabled"));
        Row("允许 MCP 访问", enable, "Streamable HTTP。关闭后撤销当前授权。");
        enable.Toggled += async (_, _) => await Guard(async () =>
        {
            try { await core.PostAsync("/api/draft/mcp", new { enabled = enable.IsOn }); }
            finally { if (!closed && page == "settings") await ShowSettingsAsync(); }
        });
        var url = info.Text("url");
        var token = info.Text("token");
        string Config(string authorization) => $"[mcp_servers.focus_time_winui]\nurl = \"{url}\"\nhttp_headers = {{ Authorization = \"Bearer {authorization}\" }}";
        var preview = new TextBox
        {
            IsReadOnly = true, Text = Config("••••••••"), FontFamily = new Microsoft.UI.Xaml.Media.FontFamily("Consolas"),
            TextWrapping = TextWrapping.Wrap, AcceptsReturn = true
        };
        var copy = ActionButton("复制配置", (_, _) =>
        {
            try
            {
                var package = new DataPackage();
                package.SetText(Config(token));
                Clipboard.SetContent(package);
                Clipboard.Flush();
                Notify("已复制 MCP 配置");
            }
            catch (Exception error) { Notify(error.Message, InfoBarSeverity.Error); }
        });
        copy.IsEnabled = token is not null;
        Row("Codex 配置", copy);
        SettingsRows.Children.Add(preview);
        foreach (var item in info.Field("tools").EnumerateArray())
        {
            var tool = item.Text("name");
            var toggle = Switch(item.Flag("enabled"));
            toggle.IsEnabled = enable.IsOn;
            Row(item.Text("title") ?? tool, toggle, tool + " — " + item.Text("description"));
            toggle.Toggled += async (_, _) => await Guard(async () =>
                await core.PostAsync("/api/draft/mcp", new { tool, enabled = toggle.IsOn }));
        }
    }

    private void BuildData()
    {
        var first = DateControl(new DateTimeOffset(Data.BeijingNow.Date.AddDays(-6), TimeSpan.Zero));
        var last = DateControl(new DateTimeOffset(Data.BeijingNow.Date, TimeSpan.Zero));
        var range = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
        range.Children.Add(first);
        range.Children.Add(last);
        range.Children.Add(ActionButton("导出 CSV", async (_, _) => await Guard(async () =>
        {
            if (first.Date is not { } a || last.Date is not { } b || a > b)
                throw new ArgumentException("请选择有效的起止日期");
            var output = await SavePickerAsync("Focus Time 专注报表", "CSV", ".csv");
            if (output is null) return;
            var csv = await core.GetTextAsync($"/api/export?start={a.Date.DateKey()}&end={b.Date.DateKey()}");
            await FileIO.WriteTextAsync(output, csv);
            Notify("已导出专注报表");
        })));
        Row("每日汇总", range);
        Row("完整备份", ActionButton("选择目录", async (_, _) => await Guard(async () =>
        {
            var folder = await FolderAsync();
            if (folder is null) return;
            var backup = await core.PostAsync("/api/desktop/data/backup", folder);
            Notify("已备份到 " + backup.Text("path"));
        })), "备份主库、截图、时间轴和设置。");
        Row("原始观测和事件", ActionButton("导出 JSONL", async (_, _) => await Guard(() => ManageDataAsync("--export-events"))));
        Row("历史重算", ActionButton("选择重算输出", async (_, _) => await Guard(() => ManageDataAsync("--replay"))),
            "按保存的观测重算到独立数据库。");
    }

    private async Task ManageDataAsync(string action)
    {
        string output = await FolderAsync();
        if (output is null) return;
        string stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture);
        bool replay = action == "--replay";
        var args = new[] { action, "--source", Path.Combine(core.Root, "focus.sqlite3"), "--output",
            Path.Combine(output, replay ? $"focus-replay-{stamp}.sqlite3" : $"focus-events-{stamp}.jsonl.gz") };
        await Task.Run(() => Core.Manage(args));
        Notify("已写入 " + args[^1]);
    }

    private static void OpenUri(string target)
    {
        Process.Start(new ProcessStartInfo(target) { UseShellExecute = true });
    }
}
